import base64
import concurrent.futures
import html.parser
import importlib.machinery
import io as py_io
import json
import mimetypes
import os
import py_compile
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .file_reader import (
    IMAGE_EXTENSIONS,
    PREVIEW_IMAGE_EXTENSIONS,
    SUPPORTED_UPLOAD_EXTENSIONS,
    classify_and_read_upload,
    inspect_image_dimensions,
)
from .github_sync import (
    create_user_github_repo,
    ensure_git_identity,
    fetch_user_github_repos,
    friendly_git_error,
    normalize_github_clone_target,
    parse_github_remote,
    run_git_command,
    verify_github_account,
)

WIN_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _pure_python_pagerank(
    G,
    alpha: float = 0.85,
    personalization=None,
    max_iter: int = 100,
    tol: float = 1.0e-6,
    nstart=None,
    weight: str = "weight",
    dangling=None,
):
    """Calcul PageRank 100 % Python pur, sans NumPy ni SciPy (idéal PC Windows 10 léger)."""
    nodes = list(G.nodes)
    n = len(nodes)
    if n == 0:
        return {}
    adj: Dict = {u: {} for u in nodes}
    for u in nodes:
        edges = (
            G.out_edges(u, data=True)
            if hasattr(G, "out_edges")
            else G.edges(u, data=True)
        )
        row = adj[u]
        for _, v, data in edges:
            w = float(data.get(weight, 1.0)) if isinstance(data, dict) else 1.0
            if w > 0.0:
                row[v] = row.get(v, 0.0) + w
    out_sum = {u: sum(adj[u].values()) for u in nodes}
    if personalization is None:
        p = {u: 1.0 / n for u in nodes}
    else:
        s = float(sum(personalization.values()))
        if s == 0.0:
            raise ZeroDivisionError
        p = {u: float(personalization.get(u, 0.0)) / s for u in nodes}
    if dangling is None:
        dw = p
    else:
        ds = float(sum(dangling.values()))
        dw = p if ds == 0.0 else {u: float(dangling.get(u, 0.0)) / ds for u in nodes}
    dangling_nodes = [u for u in nodes if out_sum[u] == 0.0]
    if nstart is None:
        x = {u: 1.0 / n for u in nodes}
    else:
        ns = float(sum(nstart.values()))
        x = (
            {u: 1.0 / n for u in nodes}
            if ns == 0.0
            else {u: float(nstart.get(u, 0.0)) / ns for u in nodes}
        )
    for _ in range(max_iter):
        xlast = x
        danglesum = alpha * sum(xlast[u] for u in dangling_nodes)
        x = {u: danglesum * dw[u] + (1.0 - alpha) * p[u] for u in nodes}
        for u in nodes:
            tot = out_sum[u]
            if tot > 0.0:
                scale = alpha * xlast[u] / tot
                for v, w in adj[u].items():
                    x[v] += scale * w
        if sum(abs(x[u] - xlast[u]) for u in nodes) < n * tol:
            break
    return x


_PATHFINDER_GUARD_INSTALLED = False
_LITELLM_QUIRKS_PATCHED = False

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
os.environ.setdefault("HF_HUB_OFFLINE", "1")


def _install_lightweight_runtime_guards() -> None:
    """Empêche le chargement binaire de NumPy/SciPy sans polluer sys.modules."""
    global _PATHFINDER_GUARD_INSTALLED
    for heavy_mod in ("numpy", "scipy"):
        if heavy_mod in sys.modules and sys.modules[heavy_mod] is None:
            del sys.modules[heavy_mod]

    if not _PATHFINDER_GUARD_INSTALLED:
        orig_find_spec = importlib.machinery.PathFinder.find_spec

        def _filtered_find_spec(fullname, path=None, target=None):
            if fullname.split(".", 1)[0] in ("numpy", "scipy"):
                return None
            return orig_find_spec(fullname, path, target)

        importlib.machinery.PathFinder.find_spec = _filtered_find_spec  # type: ignore[assignment]
        _PATHFINDER_GUARD_INSTALLED = True

    try:
        import networkx as nx

        nx.pagerank = _pure_python_pagerank
        try:
            import networkx.algorithms.link_analysis.pagerank_alg as pr_mod

            pr_mod.pagerank = _pure_python_pagerank
        except Exception:
            pass
    except Exception:
        pass


def _patch_litellm_provider_quirks() -> None:
    """Corrige les bogues internes de litellm 1.82 sur Groq (service_tier) et Gemini 3 (v1beta)."""
    global _LITELLM_QUIRKS_PATCHED
    if _LITELLM_QUIRKS_PATCHED:
        return
    try:
        import litellm.llms.groq.chat.transformation as groq_tr

        def _safe_groq_transform_response(self, model, raw_response, model_response, *a, **kw):
            res = super(groq_tr.GroqChatConfig, self).transform_response(
                model, raw_response, model_response, *a, **kw
            )
            tier = self._map_groq_service_tier(
                original_service_tier=getattr(res, "service_tier", None)
            )
            try:
                setattr(res, "service_tier", tier)
            except Exception:
                pass
            return res

        setattr(groq_tr.GroqChatConfig, "transform_response", _safe_groq_transform_response)
    except Exception:
        pass

    try:
        import litellm.llms.vertex_ai.common_utils as v_common

        orig_get_url = v_common._get_gemini_url

        def _v1beta_gemini_url(*args, **kwargs):
            url, endpoint = orig_get_url(*args, **kwargs)
            return url.replace("/v1alpha/models/", "/v1beta/models/"), endpoint

        v_common._get_gemini_url = _v1beta_gemini_url  # type: ignore[assignment]
        try:
            import litellm.llms.vertex_ai.vertex_llm_base as v_base

            v_base._get_gemini_url = _v1beta_gemini_url  # type: ignore[attr-defined]
        except Exception:
            pass
    except Exception:
        pass

    _LITELLM_QUIRKS_PATCHED = True


_install_lightweight_runtime_guards()


def _encode_image_for_vision(fname: str) -> Optional[Tuple[str, str]]:
    """Prépare une image allégée en mémoire pour les API Vision (sans toucher au fichier disque)."""
    path = Path(fname)
    if not path.is_file():
        return None
    mime_type, _ = mimetypes.guess_type(str(path))
    if not mime_type:
        return None
    raw = path.read_bytes()
    if mime_type.startswith("image/") and mime_type != "image/svg+xml":
        try:
            from PIL import Image

            with Image.open(py_io.BytesIO(raw)) as img:
                w, h = img.size
                needs_resize = max(w, h) > 1024 or len(raw) > 700_000
                if needs_resize:
                    img.thumbnail((1024, 1024))
                    buf = py_io.BytesIO()
                    has_alpha = img.mode in ("RGBA", "LA") or (
                        img.mode == "P" and "transparency" in img.info
                    )
                    if has_alpha:
                        img.save(buf, format="PNG", optimize=True)
                        mime_type = "image/png"
                    else:
                        img.convert("RGB").save(buf, format="JPEG", quality=84)
                        mime_type = "image/jpeg"
                    compressed = buf.getvalue()
                    if len(compressed) < len(raw):
                        raw = compressed
        except Exception:
            pass
    b64 = base64.b64encode(raw).decode("utf-8")
    return mime_type, f"data:{mime_type};base64,{b64}"


PROVIDER_ENV_MAP = {
    "groq": "GROQ_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "modelscope": "MODELSCOPE_API_KEY",
    "cloudflare": "CLOUDFLARE_API_KEY",
    "cloudflare_account_id": "CLOUDFLARE_ACCOUNT_ID",
    "openrouter": "OPENROUTER_API_KEY",
    "nvidia": "NVIDIA_NIM_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "codestral": "CODESTRAL_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
}

NON_SECRET_PROVIDER_FIELDS = {"cloudflare_account_id"}

PROVIDER_LABELS = {
    "groq": "Groq",
    "gemini": "Google Gemini",
    "modelscope": "ModelScope",
    "cloudflare": "Cloudflare Workers AI",
    "openrouter": "OpenRouter",
    "nvidia": "NVIDIA AI",
    "mistral": "Mistral Studio (Plan Experiment)",
    "codestral": "Mistral Codestral",
    "anthropic": "Anthropic (Claude)",
    "openai": "OpenAI (ChatGPT)",
    "deepseek": "DeepSeek",
}

STUDIO_BACKEND_VERSION = "18"

DEPRECATED_MODEL_MIGRATIONS = {
    "groq/llama-3.3-70b-versatile": "groq/openai/gpt-oss-120b",
    "groq/llama-3.1-8b-instant": "groq/openai/gpt-oss-20b",
    "groq/deepseek-r1-distill-llama-70b": "groq/openai/gpt-oss-120b",
    "groq/meta-llama/llama-4-scout-17b-16e-instruct": "groq/qwen/qwen3.8-27b",
    "gemini/gemini-2.5-flash": "gemini/gemini-3-flash-preview",
    "gemini/gemini-2.5-pro": "gemini/gemini-3-flash-preview",
    "openrouter/deepseek/deepseek-r1:free": "openrouter/openrouter/free",
    "openrouter/deepseek/deepseek-chat-v3-0324:free": "openrouter/openrouter/free",
    "openrouter/google/gemini-2.0-flash-exp:free": "openrouter/openrouter/free",
}

DEFAULT_MODELS = [
    # 1. Groq
    {
        "id": "groq/openai/gpt-oss-120b",
        "label": "Groq — GPT-OSS 120B (Gratuit / Ultra-rapide)",
        "provider": "groq",
        "group": "1. Groq",
    },
    {
        "id": "groq/qwen/qwen3.8-27b",
        "label": "Groq — Qwen 3.8 27B Vision (Gratuit / Images + Code)",
        "provider": "groq",
        "group": "1. Groq",
        "vision": True,
    },
    {
        "id": "groq/openai/gpt-oss-20b",
        "label": "Groq — GPT-OSS 20B (Gratuit / Rapide)",
        "provider": "groq",
        "group": "1. Groq",
    },
    # 2. Google Gemini
    {
        "id": "gemini/gemini-3-flash-preview",
        "label": "Google Gemini — 3 Flash (Gratuit / Images + Rapide)",
        "provider": "gemini",
        "group": "2. Google Gemini",
        "vision": True,
    },
    {
        "id": "gemini/gemini-3.1-flash-lite",
        "label": "Google Gemini — 3.1 Flash-Lite (Gratuit / Images)",
        "provider": "gemini",
        "group": "2. Google Gemini",
        "vision": True,
    },
    {
        "id": "gemini/gemini-2.5-flash-lite",
        "label": "Google Gemini — 2.5 Flash-Lite (Gratuit / Images)",
        "provider": "gemini",
        "group": "2. Google Gemini",
        "vision": True,
    },
    # 3. ModelScope
    {
        "id": "modelscope/Qwen/Qwen2.5-Coder-32B-Instruct",
        "label": "ModelScope — Qwen 2.5 Coder 32B",
        "provider": "modelscope",
        "group": "3. ModelScope",
    },
    {
        "id": "modelscope/Qwen/Qwen2.5-VL-72B-Instruct",
        "label": "ModelScope — Qwen 2.5 VL 72B Vision (Images)",
        "provider": "modelscope",
        "group": "3. ModelScope",
        "vision": True,
    },
    {
        "id": "modelscope/deepseek-ai/DeepSeek-R1",
        "label": "ModelScope — DeepSeek R1",
        "provider": "modelscope",
        "group": "3. ModelScope",
    },
    # 4. Cloudflare Workers AI
    {
        "id": "cloudflare/@cf/qwen/qwen2.5-coder-32b-instruct",
        "label": "Cloudflare Workers AI — Qwen 2.5 Coder 32B",
        "provider": "cloudflare",
        "group": "4. Cloudflare Workers AI",
    },
    {
        "id": "cloudflare/@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        "label": "Cloudflare Workers AI — Llama 3.3 70B",
        "provider": "cloudflare",
        "group": "4. Cloudflare Workers AI",
    },
    # 5. OpenRouter
    {
        "id": "openrouter/openrouter/free",
        "label": "OpenRouter — Sélection Gratuite Auto (Texte + Images)",
        "provider": "openrouter",
        "group": "5. OpenRouter",
        "vision": True,
    },
    {
        "id": "openrouter/qwen/qwen3-coder:free",
        "label": "OpenRouter — Qwen 3 Coder (Gratuit)",
        "provider": "openrouter",
        "group": "5. OpenRouter",
    },
    {
        "id": "openrouter/google/gemma-4-31b-it:free",
        "label": "OpenRouter — Gemma 4 31B Vision (Gratuit / Images)",
        "provider": "openrouter",
        "group": "5. OpenRouter",
        "vision": True,
    },
    {
        "id": "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free",
        "label": "OpenRouter — Nemotron 3 Ultra (Gratuit)",
        "provider": "openrouter",
        "group": "5. OpenRouter",
    },
    # 6. NVIDIA AI
    {
        "id": "nvidia_nim/meta/llama-3.3-70b-instruct",
        "label": "NVIDIA AI — Llama 3.3 70B (Gratuit)",
        "provider": "nvidia",
        "group": "6. NVIDIA AI",
    },
    {
        "id": "nvidia_nim/qwen/qwen2.5-coder-32b-instruct",
        "label": "NVIDIA AI — Qwen 2.5 Coder 32B",
        "provider": "nvidia",
        "group": "6. NVIDIA AI",
    },
    {
        "id": "nvidia_nim/meta/llama-3.2-90b-vision-instruct",
        "label": "NVIDIA AI — Llama 3.2 90B Vision (Images)",
        "provider": "nvidia",
        "group": "6. NVIDIA AI",
        "vision": True,
    },
    {
        "id": "nvidia_nim/deepseek-ai/deepseek-r1",
        "label": "NVIDIA AI — DeepSeek R1",
        "provider": "nvidia",
        "group": "6. NVIDIA AI",
    },
    # 7. Mistral AI (Plan Experiment & Codestral / Devstral)
    {
        "id": "mistral/devstral-latest",
        "label": "Mistral Studio — Devstral (Gratuit Experiment)",
        "provider": "mistral",
        "group": "7. Mistral AI (Experiment, Codestral & Devstral)",
    },
    {
        "id": "mistral/pixtral-12b-2409",
        "label": "Mistral Studio — Pixtral 12B Vision (Gratuit / Images)",
        "provider": "mistral",
        "group": "7. Mistral AI (Experiment, Codestral & Devstral)",
        "vision": True,
    },
    {
        "id": "mistral/codestral-latest",
        "label": "Mistral Studio — Codestral (Gratuit Experiment)",
        "provider": "mistral",
        "group": "7. Mistral AI (Experiment, Codestral & Devstral)",
    },
    {
        "id": "mistral/devstral-small-latest",
        "label": "Mistral Studio — Devstral Small (Rapide / Gratuit)",
        "provider": "mistral",
        "group": "7. Mistral AI (Experiment, Codestral & Devstral)",
    },
    {
        "id": "mistral/open-mistral-nemo",
        "label": "Mistral Studio — Mistral Nemo (Français / Gratuit)",
        "provider": "mistral",
        "group": "7. Mistral AI (Experiment, Codestral & Devstral)",
    },
    {
        "id": "codestral/codestral-latest",
        "label": "Mistral Codestral — Clé dédiée Codestral (Gratuit)",
        "provider": "codestral",
        "group": "7. Mistral AI (Experiment, Codestral & Devstral)",
    },
    # Autres services compatibles
    {
        "id": "sonnet",
        "label": "Claude Sonnet (Images + Code)",
        "provider": "anthropic",
        "group": "Autres (Claude, ChatGPT, DeepSeek)",
        "vision": True,
    },
    {
        "id": "gpt-4o",
        "label": "ChatGPT (GPT-4o / Images)",
        "provider": "openai",
        "group": "Autres (Claude, ChatGPT, DeepSeek)",
        "vision": True,
    },
    {
        "id": "deepseek/deepseek-chat",
        "label": "DeepSeek V3",
        "provider": "deepseek",
        "group": "Autres (Claude, ChatGPT, DeepSeek)",
    },
]

APP_INSTALL_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_APP_GITHUB_URL = "https://github.com/Boitier13/aider.git"


def _is_boitier_code_folder(folder: Path) -> bool:
    try:
        resolved = folder.resolve()
    except Exception:
        resolved = folder
    if resolved == APP_INSTALL_ROOT:
        return True
    return (resolved / "studio.py").is_file() and (
        resolved / "aider" / "studio" / "bridge.py"
    ).is_file()


IGNORED_DIRS = {
    ".git",
    ".boitier-code",
    ".aider.tags.cache.v3",
    ".aider.tags.cache.v4",
    ".aider.studio",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    ".pytest_cache",
    ".mypy_cache",
}


class _SimpleHTMLTextExtractor(html.parser.HTMLParser):
    """Extrait le texte lisible d'une page HTML sans dépendance externe."""

    def __init__(self):
        super().__init__()
        self._skip_depth = 0
        self._chunks: List[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self._skip_depth += 1
        elif tag in ("p", "br", "div", "li", "h1", "h2", "h3", "h4", "tr"):
            self._chunks.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._skip_depth == 0:
            cleaned = data.strip()
            if cleaned:
                self._chunks.append(cleaned + " ")

    def get_text(self) -> str:
        raw = "".join(self._chunks)
        lines = [ln.strip() for ln in raw.splitlines()]
        compact = "\n".join(ln for ln in lines if ln)
        return compact[:12000]


def translate_relative_date_fr(date_str: str) -> str:
    """Traduit les dates relatives Git courantes en français lisible."""
    if not date_str:
        return ""
    replacements = [
        (r"(\d+)\s+seconds?\s+ago", r"il y a \1 s"),
        (r"(\d+)\s+minutes?\s+ago", r"il y a \1 min"),
        (r"(\d+)\s+hours?\s+ago", r"il y a \1 h"),
        (r"(\d+)\s+days?\s+ago", r"il y a \1 j"),
        (r"(\d+)\s+weeks?\s+ago", r"il y a \1 sem."),
        (r"(\d+)\s+months?\s+ago", r"il y a \1 mois"),
        (r"(\d+)\s+years?\s+ago", r"il y a \1 an(s)"),
    ]
    out = date_str
    for pattern, repl in replacements:
        out = re.sub(pattern, repl, out, flags=re.IGNORECASE)
    return out


def parse_unified_diff(diff_text: str, max_files: int = 15, max_lines: int = 120) -> List[Dict]:
    """Transforme un diff Git unifié en cartes Avant/Après faciles à lire."""
    if not diff_text or not diff_text.strip():
        return []

    files: List[Dict] = []
    current: Optional[Dict] = None

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            if len(files) >= max_files:
                break
            parts = line.split(" b/", 1)
            fname = parts[1].strip() if len(parts) == 2 else line[11:].strip()
            current = {
                "file": fname,
                "added": 0,
                "removed": 0,
                "lines": [],
                "truncated": False,
            }
            files.append(current)
            continue

        if current is None:
            continue

        if line.startswith(("index ", "--- ", "+++ ", "new file mode", "deleted file mode")):
            continue

        if line.startswith("@@"):
            if len(current["lines"]) < max_lines:
                current["lines"].append({"type": "sep", "text": "⋯"})
            continue

        if len(current["lines"]) >= max_lines:
            current["truncated"] = True
            continue

        if line.startswith("+"):
            current["added"] += 1
            current["lines"].append({"type": "add", "text": line})
        elif line.startswith("-"):
            current["removed"] += 1
            current["lines"].append({"type": "del", "text": line})
        else:
            current["lines"].append({"type": "ctx", "text": line})

    return [f for f in files if f["lines"] or f["added"] or f["removed"]]


def mask_key(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 6:
        return "••••••••"
    return "••••••••" + value[-4:]


class AiderStudioBridge:
    """Pont applicatif de l'espace de travail BOITIER-CODE."""

    def __init__(
        self,
        root: Optional[str] = None,
        settings_path: Optional[Path] = None,
    ):
        self.lock = threading.Lock()
        self.git_available = shutil.which("git") is not None
        self.root = self._detect_root(root)
        self.settings_path = (
            Path(settings_path)
            if settings_path is not None
            else Path.home() / ".boitier-code" / "settings.json"
        )
        self.settings = self._load_settings()
        self._apply_env_keys()
        self._ensure_app_install_git_link()

        raw_mode = self.settings.get("mode", "code")
        self.mode = "ask" if raw_mode == "ask" else "code"
        raw_model = str(self.settings.get("model", "groq/openai/gpt-oss-120b")).strip()
        self.model_name = DEPRECATED_MODEL_MIGRATIONS.get(raw_model, raw_model)
        self.theme = self.settings.get("theme", "vscode-dark")
        self.font = self.settings.get("font", "vscode")
        self.chat_language = self.settings.get("chat_language", "fr")
        self.auto_fallback = bool(self.settings.get("auto_fallback", True))
        self.deep_planning = self.settings.get("deep_planning", "auto")

        self.editable_files: set[str] = set()
        self.readonly_files: set[str] = set()
        self.session_commits: set[str] = set()
        self.web_snippets: List[Dict[str, str]] = []
        self.pending_uploads: List[Dict] = []
        self.session_uploads: List[Dict] = []
        self.total_cost: float = 0.0
        self.last_message_cost: float = 0.0

        self._coder = None
        self._coder_edit_format: Optional[str] = None
        self._saved_done_messages: List[Dict] = []
        self._coder_io = None
        self._engine_error: Optional[str] = None
        self._github_account_cache: Optional[Dict] = None
        self._state_seq: int = 0
        self._boot_id: str = uuid.uuid4().hex[:10]
        self._state_snapshot_cache: Optional[Dict] = None
        migrated_model = self.model_name != raw_model
        if migrated_model:
            self.settings["model"] = self.model_name
        if self._sanitize_stored_api_keys() or migrated_model:
            self._save_settings()
        self._apply_env_keys()
        self._record_recent_project(self.root)

        self.messages: List[Dict] = [self._welcome_message()]

    def _detect_root(self, explicit_root: Optional[str]) -> Path:
        base = Path(explicit_root).resolve() if explicit_root else Path.cwd().resolve()
        if _is_boitier_code_folder(base):
            return base
        if self.git_available:
            try:
                out = subprocess.check_output(
                    ["git", "rev-parse", "--show-toplevel"],
                    cwd=str(base),
                    stderr=subprocess.DEVNULL,
                    text=True,
                    creationflags=WIN_NO_WINDOW,
                ).strip()
                if out:
                    return Path(out).resolve()
            except Exception:
                pass
        return base

    def _display_project_name(self, folder: Optional[Path] = None) -> str:
        target = (folder or self.root).resolve()
        if _is_boitier_code_folder(target):
            return "BOITIER-CODE"
        return target.name

    def _has_git_head(self, folder: Optional[Path] = None) -> bool:
        target = (folder or self.root).resolve()
        if not self.git_available:
            return False
        ok, _, _ = run_git_command(["rev-parse", "--verify", "HEAD"], cwd=target, timeout=4)
        return ok

    def _hydrate_install_repo_from_origin(self, target_root: Path) -> None:
        with self.lock:
            if self._has_git_head(target_root):
                return
            token = self._get_github_token()
            ok_f, _, _ = run_git_command(
                ["fetch", "origin", "+refs/heads/main:refs/remotes/origin/main"],
                cwd=target_root,
                github_token=token,
                timeout=25,
            )
            if not ok_f:
                return
            if not self._has_git_head(target_root):
                run_git_command(["reset", "--hard", "origin/main"], cwd=target_root, timeout=10)
                run_git_command(
                    ["branch", "--set-upstream-to=origin/main", "main"],
                    cwd=target_root,
                    timeout=5,
                )

    def _ensure_app_install_git_link(
        self,
        remote_url: Optional[str] = None,
        allow_bg_fetch: bool = True,
    ) -> None:
        """Relie automatiquement un dossier BOITIER-CODE décompressé d'un .zip à son GitHub."""
        if not self.git_available or not _is_boitier_code_folder(self.root):
            return
        target_url = remote_url or DEFAULT_APP_GITHUB_URL
        if not self.is_git_repo():
            ok_init, _, _ = run_git_command(["init", "-b", "main"], cwd=self.root, timeout=8)
            if not ok_init:
                run_git_command(["init"], cwd=self.root, timeout=8)

        ok_rem, out_rem, _ = run_git_command(
            ["remote", "get-url", "origin"], cwd=self.root, timeout=4
        )
        if not ok_rem or not out_rem.strip():
            run_git_command(["remote", "add", "origin", target_url], cwd=self.root, timeout=5)

        if allow_bg_fetch and not self._has_git_head(self.root):
            threading.Thread(
                target=self._hydrate_install_repo_from_origin,
                args=(self.root,),
                daemon=True,
            ).start()

    def _welcome_message(self) -> Dict:
        files_count = len(self.list_project_files())
        proj = self._display_project_name()
        return {
            "role": "assistant",
            "content": (
                f"Bienvenue sur BOITIER-CODE. Votre projet « {proj} » est prêt "
                f"({files_count} fichiers détectés).\n"
                "Sélectionnez à gauche les fichiers concernés, puis décrivez simplement "
                "en français ce que vous souhaitez créer ou modifier."
            ),
        }

    def _load_settings(self) -> Dict:
        if self.settings_path.exists():
            try:
                return json.loads(self.settings_path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_settings(self) -> None:
        try:
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "mode": self.mode,
                "model": self.model_name,
                "theme": self.theme,
                "font": self.font,
                "chat_language": self.chat_language,
                "auto_fallback": self.auto_fallback,
                "deep_planning": self.deep_planning,
                "api_keys": self.settings.get("api_keys", {}),
                "github_token": self.settings.get("github_token", ""),
                "recent_projects": self.settings.get("recent_projects", []),
            }
            self.settings_path.write_text(
                json.dumps(data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            if os.name != "nt":
                os.chmod(self.settings_path, 0o600)
        except Exception:
            pass

    def _get_github_token(self) -> str:
        return str(
            os.environ.get("BOITIER_GITHUB_TOKEN") or self.settings.get("github_token", "")
        ).strip()

    def _record_recent_project(self, folder: Path) -> None:
        raw_list = self.settings.get("recent_projects", [])
        existing = [str(p) for p in raw_list if isinstance(p, str)]
        cur = str(folder.resolve())
        updated = [cur] + [p for p in existing if p != cur]
        self.settings["recent_projects"] = updated[:10]
        self._save_settings()

    EXPECTED_KEY_PREFIXES = {
        "groq": "gsk_",
        "gemini": "AIza",
        "openrouter": "sk-or-",
        "nvidia": "nvapi-",
        "anthropic": "sk-ant-",
    }

    def _clean_single_key(self, raw_val: str) -> str:
        val = (raw_val or "").strip().strip('"').strip("'").strip()
        if val.lower().startswith("bearer "):
            val = val[7:].strip()
        return val

    def _sanitize_stored_api_keys(self) -> List[str]:
        """Nettoie les clés polluées par le gestionnaire de mots de passe du navigateur."""
        stored = self.settings.get("api_keys")
        if not isinstance(stored, dict):
            return []
        cleaned_provs: List[str] = []
        for prov in list(stored.keys()):
            stored[prov] = self._clean_single_key(str(stored.get(prov, "")))
            if not stored[prov]:
                stored.pop(prov, None)

        gh_tok = str(self.settings.get("github_token", "")).strip()
        cf_acc = stored.get("cloudflare_account_id", "")

        # 1. Retire tout jeton GitHub (ghp_ / github_pat_) ou Account ID copié par erreur
        for prov, env_var in PROVIDER_ENV_MAP.items():
            if prov in NON_SECRET_PROVIDER_FIELDS:
                continue
            cur = stored.get(prov, "")
            if not cur:
                continue
            is_gh = (gh_tok and cur == gh_tok) or cur.startswith(("ghp_", "github_pat_", "gho_"))
            is_cf_acc = bool(cf_acc and cur == cf_acc)
            if is_gh or is_cf_acc:
                stored.pop(prov, None)
                os.environ.pop(env_var, None)
                cleaned_provs.append(prov)

        # 2. Détecte une même valeur recopiée par Edge dans plusieurs services incompatibles
        by_val: Dict[str, List[str]] = {}
        for prov in PROVIDER_ENV_MAP:
            if prov in NON_SECRET_PROVIDER_FIELDS:
                continue
            v = stored.get(prov, "")
            if v:
                by_val.setdefault(v, []).append(prov)

        for val, provs in by_val.items():
            # Mistral et Codestral peuvent légitimement partager une clé chez certains comptes
            distinct_families = {
                ("mistral_family" if p in ("mistral", "codestral") else p) for p in provs
            }
            if len(distinct_families) < 2:
                continue

            # Identifie l'unique propriétaire légitime éventuel grâce au préfixe connu
            keep_prov: Optional[str] = None
            for p_cand in provs:
                pref = self.EXPECTED_KEY_PREFIXES.get(p_cand)
                if pref and val.startswith(pref):
                    keep_prov = p_cand
                    break
            if keep_prov is None and "cloudflare" in provs:
                keep_prov = "cloudflare"

            for p_item in provs:
                if p_item == keep_prov:
                    continue
                if keep_prov is not None or len(distinct_families) >= 3:
                    stored.pop(p_item, None)
                    env_v = PROVIDER_ENV_MAP.get(p_item)
                    if env_v:
                        os.environ.pop(env_v, None)
                    cleaned_provs.append(p_item)

        self.settings["api_keys"] = stored
        return cleaned_provs

    def _key_format_warning(self, prov: str, val: str) -> str:
        if not val or prov in NON_SECRET_PROVIDER_FIELDS:
            return ""
        expected = self.EXPECTED_KEY_PREFIXES.get(prov)
        if expected and not val.startswith(expected):
            label = PROVIDER_LABELS.get(prov, prov)
            return f"Une clé {label} commence habituellement par « {expected} »"
        return ""

    def _apply_env_keys(self) -> None:
        keys = self.settings.get("api_keys", {})
        if isinstance(keys, dict):
            for provider, env_var in PROVIDER_ENV_MAP.items():
                val = self._clean_single_key(str(keys.get(provider, "")))
                if val:
                    os.environ[env_var] = val

    def has_any_api_key(self) -> bool:
        return any(
            bool(os.environ.get(env_var))
            for prov, env_var in PROVIDER_ENV_MAP.items()
            if prov not in NON_SECRET_PROVIDER_FIELDS
        )

    def _provider_for_model(self, model_name: str) -> Optional[str]:
        for item in DEFAULT_MODELS:
            if item["id"] == model_name:
                return item["provider"]
        prefix = model_name.split("/", 1)[0] if "/" in model_name else ""
        prefix_map = {
            "groq": "groq",
            "gemini": "gemini",
            "modelscope": "modelscope",
            "cloudflare": "cloudflare",
            "openrouter": "openrouter",
            "nvidia_nim": "nvidia",
            "mistral": "mistral",
            "codestral": "codestral",
            "deepseek": "deepseek",
            "openai": "openai",
            "anthropic": "anthropic",
        }
        if prefix in prefix_map:
            return prefix_map[prefix]
        if model_name.startswith(("claude", "sonnet", "haiku", "opus")):
            return "anthropic"
        if model_name.startswith(("gpt-", "o1", "o3")):
            return "openai"
        return None

    def _has_key_for_provider(self, provider: Optional[str]) -> bool:
        if not provider:
            return self.has_any_api_key()
        env_var = PROVIDER_ENV_MAP.get(provider)
        if not env_var:
            return True
        stored = (self.settings.get("api_keys") or {}).get(provider, "")
        return bool(os.environ.get(env_var) or str(stored).strip())

    def _is_provider_ready(self, provider: Optional[str]) -> bool:
        if not self._has_key_for_provider(provider):
            return False
        if provider == "cloudflare" and not os.environ.get("CLOUDFLARE_ACCOUNT_ID"):
            return False
        return True

    def _get_fallback_models(
        self, exclude_model: str = "", require_vision: bool = False
    ) -> List[Dict]:
        cur_prov = self._provider_for_model(exclude_model) if exclude_model else None
        seen_providers = {cur_prov} if cur_prov else set()
        candidates: List[Dict] = []
        for item in DEFAULT_MODELS:
            if require_vision and not item.get("vision"):
                continue
            prov = item["provider"]
            if prov in seen_providers or item["id"] == exclude_model:
                continue
            if self._is_provider_ready(prov):
                seen_providers.add(prov)
                candidates.append(item)
        return candidates

    def check_aider_engine_installed(self) -> bool:
        try:
            import litellm  # noqa: F401
            from aider.coders import Coder  # noqa: F401

            return True
        except Exception as exc:
            self._engine_error = str(exc)
            return False

    def resolve_safe_path(self, rel_path: str) -> Optional[Path]:
        if not rel_path or "\x00" in rel_path:
            return None
        candidate = Path(rel_path)
        if candidate.is_absolute():
            return None
        resolved = (self.root / candidate).resolve()
        if not resolved.is_relative_to(self.root):
            return None
        rel_parts = resolved.relative_to(self.root).parts
        if not rel_parts:
            return None
        if rel_parts[0] == ".git" or resolved.name.startswith(".env"):
            return None
        return resolved

    def is_git_repo(self) -> bool:
        if not self.git_available:
            return False
        try:
            subprocess.check_output(
                ["git", "rev-parse", "--is-inside-work-tree"],
                cwd=str(self.root),
                stderr=subprocess.DEVNULL,
                text=True,
                creationflags=WIN_NO_WINDOW,
            )
            return True
        except Exception:
            return False

    def get_current_branch(self) -> str:
        if not self.is_git_repo():
            return ""
        try:
            out = subprocess.check_output(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                cwd=str(self.root),
                stderr=subprocess.DEVNULL,
                text=True,
                creationflags=WIN_NO_WINDOW,
            ).strip()
            if out and out != "HEAD":
                return out
        except Exception:
            pass
        ok_sym, out_sym, _ = run_git_command(
            ["symbolic-ref", "--short", "HEAD"], cwd=self.root, timeout=4
        )
        return out_sym.strip() if ok_sym else ""

    def list_project_files(self, limit: int = 400) -> List[str]:
        files: List[str] = []
        if self.is_git_repo():
            try:
                out = subprocess.check_output(
                    ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                    cwd=str(self.root),
                    stderr=subprocess.DEVNULL,
                    text=True,
                    creationflags=WIN_NO_WINDOW,
                )
                for line in out.splitlines():
                    clean = line.strip()
                    if not clean:
                        continue
                    top = clean.split("/", 1)[0]
                    if top in IGNORED_DIRS or clean.startswith(".env"):
                        continue
                    files.append(clean)
            except Exception:
                files = []

        if not files:
            for dirpath, dirnames, filenames in os.walk(self.root):
                dirnames[:] = [
                    d for d in dirnames if d not in IGNORED_DIRS and not d.startswith(".aider")
                ]
                for fn in filenames:
                    if fn.startswith(".env") or fn.endswith(".pyc"):
                        continue
                    full = Path(dirpath) / fn
                    rel = full.relative_to(self.root).as_posix()
                    files.append(rel)
                    if len(files) >= limit:
                        break
                if len(files) >= limit:
                    break

        unique_sorted = sorted(set(files))
        # Place les fichiers déjà actifs tout en haut pour les retrouver immédiatement
        active_set = self.editable_files | self.readonly_files
        active = [f for f in unique_sorted if f in active_set]
        inactive = [f for f in unique_sorted if f not in active_set]
        return (active + inactive)[:limit]

    def get_diff_summary(self) -> Dict:
        if not self.is_git_repo():
            return {"source": "none", "label": "Aucun dépôt Git détecté", "files": []}

        try:
            working_diff = subprocess.check_output(
                ["git", "diff", "HEAD", "--unified=3"],
                cwd=str(self.root),
                stderr=subprocess.DEVNULL,
                text=True,
                errors="replace",
                creationflags=WIN_NO_WINDOW,
            )
            if working_diff.strip():
                return {
                    "source": "working",
                    "label": "Modifications actuelles non encore sauvegardées",
                    "files": parse_unified_diff(working_diff),
                }

            last_commit_diff = subprocess.check_output(
                ["git", "show", "--format=", "--unified=3", "HEAD"],
                cwd=str(self.root),
                stderr=subprocess.DEVNULL,
                text=True,
                errors="replace",
                creationflags=WIN_NO_WINDOW,
            )
            return {
                "source": "head",
                "label": "Dernière sauvegarde enregistrée dans le projet",
                "files": parse_unified_diff(last_commit_diff),
            }
        except Exception:
            return {"source": "none", "label": "Aucun changement récent", "files": []}

    def get_recent_commits(self, count: int = 12) -> List[Dict]:
        if not self.is_git_repo():
            return []
        try:
            fmt = "%H%x1f%h%x1f%an%x1f%ar%x1f%s"
            out = subprocess.check_output(
                ["git", "log", f"-n{count}", f"--pretty=format:{fmt}"],
                cwd=str(self.root),
                stderr=subprocess.DEVNULL,
                text=True,
                errors="replace",
                creationflags=WIN_NO_WINDOW,
            )
            commits = []
            for idx, line in enumerate(out.splitlines()):
                parts = line.split("\x1f")
                if len(parts) != 5:
                    continue
                full_hash, short_hash, author, rel_date, subject = parts
                clean_author = re.sub(r"\s*\(aider\)\s*", "", author, flags=re.IGNORECASE).strip()
                clean_subject = re.sub(r"^aider:\s*", "", subject, flags=re.IGNORECASE).strip()
                can_undo = idx == 0 and full_hash in self.session_commits
                commits.append(
                    {
                        "hash": full_hash,
                        "short_hash": short_hash,
                        "author": clean_author or "Utilisateur",
                        "date": translate_relative_date_fr(rel_date),
                        "message": clean_subject or "Sauvegarde",
                        "can_undo": can_undo,
                    }
                )
            return commits
        except Exception:
            return []

    def read_file_preview(self, rel_path: str) -> Dict:
        safe = self.resolve_safe_path(rel_path)
        if not safe or not safe.is_file():
            return {"ok": False, "error": "Fichier introuvable ou protégé."}
        try:
            norm_rel = safe.relative_to(self.root).as_posix()
            ext = safe.suffix.lower()
            size = safe.stat().st_size
            if ext in PREVIEW_IMAGE_EXTENSIONS:
                raw = safe.read_bytes() if size <= 8_000_000 else b""
                dims = inspect_image_dimensions(raw, ext) if raw else ""
                return {
                    "ok": True,
                    "path": norm_rel,
                    "is_image": True,
                    "image_url": f"/preview/{urllib.parse.quote(norm_rel)}",
                    "dimensions": dims or ("Vectoriel SVG" if ext == ".svg" else ""),
                    "size_kb": max(1, round(size / 1024)),
                    "content": "",
                    "truncated": False,
                }
            if size > 250_000:
                text = safe.read_text(encoding="utf-8", errors="replace")[:250_000]
                truncated = True
            else:
                text = safe.read_text(encoding="utf-8", errors="replace")
                truncated = False
            return {
                "ok": True,
                "path": norm_rel,
                "is_image": False,
                "content": text,
                "truncated": truncated,
            }
        except Exception as exc:
            return {"ok": False, "error": f"Impossible de lire ce fichier : {exc}"}

    def toggle_file(self, rel_path: str, status: str) -> Dict:
        safe = self.resolve_safe_path(rel_path)
        if not safe or not safe.exists():
            return {"ok": False, "error": "Fichier introuvable."}

        norm_rel = safe.relative_to(self.root).as_posix()
        self.editable_files.discard(norm_rel)
        self.readonly_files.discard(norm_rel)

        if status == "editable":
            self.editable_files.add(norm_rel)
        elif status == "readonly":
            self.readonly_files.add(norm_rel)

        if self._coder is not None:
            self._sync_files_to_coder()

        return {"ok": True, "path": norm_rel, "status": status}

    def _stash_coder_history(self) -> None:
        if self._coder is not None:
            done = getattr(self._coder, "done_messages", None)
            if isinstance(done, list) and done:
                self._saved_done_messages = list(done)
        self._coder = None
        self._coder_edit_format = None

    def set_mode(self, mode: str) -> Dict:
        if mode not in ("code", "ask", "architect"):
            return {"ok": False, "error": "Mode inconnu."}
        normalized = "ask" if mode == "ask" else "code"
        self.mode = normalized
        self.settings["mode"] = normalized
        self._save_settings()
        self._stash_coder_history()
        return {"ok": True, "mode": normalized}

    def set_model(self, model_name: str) -> Dict:
        raw_clean = model_name.strip()
        if not raw_clean:
            return {"ok": False, "error": "Nom de modèle vide."}
        clean = DEPRECATED_MODEL_MIGRATIONS.get(raw_clean, raw_clean)
        self.model_name = clean
        self.settings["model"] = clean
        self._save_settings()
        self._stash_coder_history()
        return {"ok": True, "model": clean}

    def update_preferences(self, payload: Dict) -> Dict:
        if payload.get("theme") in ("dark", "light", "vscode-light", "vscode-dark"):
            self.theme = payload["theme"]
            self.settings["theme"] = self.theme

        if payload.get("font") in ("inter", "vscode", "georgia", "sans", "serif"):
            self.font = payload["font"]
            self.settings["font"] = self.font

        if payload.get("chat_language") in ("fr", "en"):
            self.chat_language = payload["chat_language"]
            self.settings["chat_language"] = self.chat_language

        if "auto_fallback" in payload:
            self.auto_fallback = bool(payload["auto_fallback"])
            self.settings["auto_fallback"] = self.auto_fallback

        if payload.get("deep_planning") in ("auto", "always", "fast"):
            self.deep_planning = payload["deep_planning"]
            self.settings["deep_planning"] = self.deep_planning

        if payload.get("model"):
            self.model_name = str(payload["model"]).strip()
            self.settings["model"] = self.model_name

        api_keys = payload.get("api_keys")
        if isinstance(api_keys, dict):
            stored = dict(self.settings.get("api_keys", {}))
            for provider, env_var in PROVIDER_ENV_MAP.items():
                if provider in api_keys:
                    raw_in = str(api_keys[provider]).strip()
                    if raw_in and not raw_in.startswith("••••"):
                        clean_val = self._clean_single_key(raw_in)
                        stored[provider] = clean_val
                        os.environ[env_var] = clean_val
                    elif raw_in == "":
                        stored.pop(provider, None)
                        os.environ.pop(env_var, None)
            self.settings["api_keys"] = stored
            self._sanitize_stored_api_keys()

        # Si le modèle actuel n'a pas de clé, bascule automatiquement sur le 1er service configuré
        cur_prov = self._provider_for_model(self.model_name)
        if not self._is_provider_ready(cur_prov):
            for item in DEFAULT_MODELS:
                if self._is_provider_ready(item["provider"]):
                    self.model_name = item["id"]
                    self.settings["model"] = self.model_name
                    break

        self._save_settings()
        self._stash_coder_history()
        return {"ok": True}

    def _friendly_ai_error_fr(self, raw_err: str, prov_slug: Optional[str] = None) -> str:
        prov = prov_slug or self._provider_for_model(self.model_name) or ""
        label = PROVIDER_LABELS.get(prov, prov or "l'IA sélectionnée")
        low = (raw_err or "").lower()
        if any(
            k in low
            for k in (
                "401",
                "invalid_api_key",
                "api key not valid",
                "authentication",
                "unauthorized",
                "invalid api key",
                "incorrect api key",
            )
        ):
            prefix = self.EXPECTED_KEY_PREFIXES.get(prov, "")
            hint = f" (elle doit commencer par `{prefix}`)" if prefix else ""
            return (
                f"La clé enregistrée pour **{label}** a été refusée par le service{hint}.\n\n"
                f"Ouvrez **Réglages**, videz le champ **{label}**, collez votre clé **{label}** "
                "puis cliquez sur **Enregistrer**."
            )
        if any(
            k in low
            for k in ("429", "rate_limit", "ratelimit", "quota", "resource_exhausted")
        ):
            return (
                f"Le service **{label}** a atteint sa limite gratuite momentanée.\n\n"
                "Patientez une minute ou sélectionnez un autre service d'IA dans le menu en haut."
            )
        if any(k in low for k in ("404", "not_found", "decommissioned", "does not exist")):
            return (
                f"Ce modèle n'est momentanément pas disponible chez **{label}**.\n\n"
                "Choisissez une autre variante dans le menu des modèles en haut."
            )
        return (
            f"Le service **{label}** n'a pas pu répondre : {raw_err}\n\n"
            "Vérifiez votre clé dans **Réglages** (bouton *Tester mes clés*)."
        )

    def _short_relay_reason_fr(self, raw_err: str, prov_slug: Optional[str]) -> str:
        low = (raw_err or "").lower()
        label = PROVIDER_LABELS.get(prov_slug or "", prov_slug or "le service choisi")
        if any(
            k in low
            for k in (
                "401",
                "invalid_api_key",
                "api key not valid",
                "authentication",
                "unauthorized",
                "invalid api key",
                "incorrect api key",
                "permissiondenied",
            )
        ):
            return (
                f"votre clé **{label}** a été refusée — ouvrez **Réglages** puis cliquez sur "
                f"**Tester mes clés configurées** pour vérifier ou recoller la clé **{label}**"
            )
        if any(
            k in low
            for k in ("429", "rate_limit", "ratelimit", "quota", "resource_exhausted")
        ):
            return f"**{label}** a atteint sa limite gratuite momentanée"
        if any(k in low for k in ("404", "not_found", "decommissioned", "does not exist")):
            return f"le modèle demandé n'est pas actif sur votre compte **{label}**"
        return f"**{label}** était momentanément indisponible"

    def test_configured_providers(self) -> Dict:
        """Vérifie en direct chacune des clés d'IA configurées dans Réglages."""
        try:
            import litellm
        except ImportError:
            return {"ok": False, "error": "Composants internes non installés.", "results": {}}

        _patch_litellm_provider_quirks()

        by_prov: Dict[str, List[str]] = {}
        for item in DEFAULT_MODELS:
            prov = item["provider"]
            if not self._is_provider_ready(prov):
                continue
            by_prov.setdefault(prov, []).append(item["id"])

        if not by_prov:
            return {
                "ok": True,
                "results": {},
                "summary": "Aucune clé d'IA configurée pour le moment.",
            }

        def _probe(pair: Tuple[str, List[str]]) -> Tuple[str, Dict]:
            prov, mod_ids = pair
            label = PROVIDER_LABELS.get(prov, prov)
            last_exc: Optional[Exception] = None
            for mod_id in mod_ids[:3]:
                try:
                    kwargs: Dict = {
                        "messages": [{"role": "user", "content": "Dis OK"}],
                        "max_tokens": 6,
                        "timeout": 12,
                    }
                    if mod_id.startswith("modelscope/"):
                        kwargs["model"] = "openai/" + mod_id[len("modelscope/") :]
                        kwargs["api_base"] = "https://api-inference.modelscope.cn/v1"
                        kwargs["api_key"] = os.environ.get("MODELSCOPE_API_KEY", "")
                    else:
                        kwargs["model"] = mod_id
                    litellm.completion(**kwargs)
                    return prov, {"ok": True, "label": label, "detail": "Opérationnel"}
                except Exception as exc:
                    last_exc = exc
                    low_e = str(exc).lower()
                    if any(k in low_e for k in ("404", "not_found", "decommissioned")):
                        continue
                    break

            # Cas fréquent Mistral : clé créée dans l'onglet Codestral collée dans Mistral Studio
            if prov == "mistral" and os.environ.get("MISTRAL_API_KEY"):
                try:
                    litellm.completion(
                        model="codestral/codestral-latest",
                        api_key=os.environ.get("MISTRAL_API_KEY", ""),
                        messages=[{"role": "user", "content": "Dis OK"}],
                        max_tokens=6,
                        timeout=12,
                    )
                    os.environ["CODESTRAL_API_KEY"] = os.environ["MISTRAL_API_KEY"]
                    return (
                        prov,
                        {
                            "ok": True,
                            "label": label,
                            "detail": "Opérationnel (clé Codestral reconnue)",
                        },
                    )
                except Exception:
                    pass

            low = str(last_exc or "").lower()
            if any(
                k in low
                for k in (
                    "401",
                    "invalid_api_key",
                    "api key not valid",
                    "authentication",
                    "unauthorized",
                )
            ):
                reason = "Clé refusée — videz cette case et recollez votre vraie clé"
            elif any(k in low for k in ("429", "rate_limit", "quota", "resource_exhausted")):
                reason = "Clé reconnue (quota gratuit momentanément plein)"
            else:
                reason = f"Erreur ({str(last_exc)[:70]})"
            return prov, {"ok": False, "label": label, "detail": reason}

        targets = list(by_prov.items())

        results: Dict[str, Dict] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(targets))) as pool:
            for prov, info in pool.map(_probe, targets):
                results[prov] = info

        ok_count = sum(1 for r in results.values() if r["ok"])
        return {
            "ok": True,
            "results": results,
            "summary": f"{ok_count} service(s) opérationnel(s) sur {len(results)} testé(s).",
        }

    def clear_chat(self) -> Dict:
        if self._coder is not None:
            self._coder.done_messages = []
            self._coder.cur_messages = []
        self._saved_done_messages = []
        self.web_snippets = []
        for att in self.pending_uploads + self.session_uploads:
            for rkey in ("rel_path", "text_rel_path"):
                rpath = att.get(rkey)
                if rpath:
                    self.readonly_files.discard(rpath)
        self.pending_uploads = []
        self.session_uploads = []
        if self._coder is not None:
            self._sync_files_to_coder()
        self.messages = [
            {
                "role": "assistant",
                "content": (
                    "Discussion remise à zéro ! Vos fichiers et sauvegardes sont intacts. "
                    "Que souhaitez-vous faire maintenant ?"
                ),
            }
        ]
        return {"ok": True}

    def add_web_page(self, url: str) -> Dict:
        clean_url = (url or "").strip()
        if not clean_url.startswith(("http://", "https://")):
            return {
                "ok": False,
                "error": "Veuillez entrer une adresse commençant par https:// ou http://",
            }

        content = ""
        try:
            from aider.scrape import Scraper, has_playwright

            scraper = Scraper(print_error=lambda _m: None, playwright_available=has_playwright())
            content = scraper.scrape(clean_url) or ""
        except Exception:
            try:
                req = urllib.request.Request(
                    clean_url,
                    headers={"User-Agent": "BOITIER-CODE/1.0"},
                )
                with urllib.request.urlopen(req, timeout=8) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                parser = _SimpleHTMLTextExtractor()
                parser.feed(raw)
                content = parser.get_text()
            except Exception as exc:
                return {"ok": False, "error": f"Impossible de lire cette page web : {exc}"}

        if not content.strip():
            return {"ok": False, "error": "Aucun texte lisible trouvé sur cette page."}

        self.web_snippets.append({"url": clean_url, "content": content[:10000]})
        info_msg = f"Page web importée dans la discussion : {clean_url}"
        self.messages.append({"role": "info", "content": info_msg})
        return {"ok": True, "message": info_msg}

    def add_file_upload(self, filename: str, data_url: str) -> Dict:
        """Importe une image ou un document (.png, .jpg, .svg, .pdf, .docx, .txt, .csv...)."""
        if not filename or not data_url or "," not in data_url:
            return {"ok": False, "error": "Fichier invalide ou illisible."}

        orig_name = Path(filename).name.strip() or "fichier"
        ext = Path(orig_name).suffix.lower()
        if ext not in SUPPORTED_UPLOAD_EXTENSIONS:
            return {
                "ok": False,
                "error": (
                    "Format non pris en charge. Formats acceptés : images (PNG, JPG, WEBP, "
                    "GIF, SVG, ICO), documents (PDF, Word DOCX, TXT, MD, CSV, JSON, HTML...)."
                ),
            }

        try:
            encoded = data_url.split(",", 1)[1]
            binary = base64.b64decode(encoded)
            if len(binary) > 10 * 1024 * 1024:
                return {"ok": False, "error": "Le fichier dépasse la limite de 10 Mo."}

            stem = re.sub(r"[^A-Za-z0-9._-]", "_", Path(orig_name).stem).strip("._") or "piece"
            safe_name = f"{stem[:60]}{ext}"
            upload_dir = self.root / ".boitier-code" / "uploads"
            upload_dir.mkdir(parents=True, exist_ok=True)
            dest = upload_dir / safe_name
            if dest.exists() and dest.read_bytes() != binary:
                short_id = uuid.uuid4().hex[:6]
                safe_name = f"{stem[:52]}_{short_id}{ext}"
                dest = upload_dir / safe_name
            dest.write_bytes(binary)

            rel = dest.relative_to(self.root).as_posix()
            parsed = classify_and_read_upload(orig_name, binary)
            extracted = (parsed.get("extracted_text") or "").strip()
            text_rel = ""

            if parsed["kind"] == "image" and ext in IMAGE_EXTENSIONS:
                self.readonly_files.add(rel)
            elif ext == ".pdf":
                self.readonly_files.add(rel)

            if extracted:
                sidecar = upload_dir / f"{safe_name}.lecture.txt"
                header = f"Contenu extrait du fichier importé « {orig_name} » :\n\n"
                sidecar.write_text(header + extracted, encoding="utf-8")
                text_rel = sidecar.relative_to(self.root).as_posix()
                self.readonly_files.add(text_rel)

            if self._coder is not None:
                self._sync_files_to_coder()

            att = {
                "id": uuid.uuid4().hex[:10],
                "display_name": orig_name,
                "safe_name": safe_name,
                "rel_path": rel,
                "text_rel_path": text_rel,
                "kind": parsed["kind"],
                "ext": ext.lstrip(".").upper() or "FIC",
                "size_kb": parsed["size_kb"],
                "dimensions": parsed.get("dimensions") or "",
                "url": f"/uploads/{urllib.parse.quote(safe_name)}",
                "has_text": bool(extracted),
            }
            self.pending_uploads = [
                u for u in self.pending_uploads if u.get("safe_name") != safe_name
            ]
            self.pending_uploads.append(att)

            label = "Image prête" if parsed["kind"] == "image" else "Document prêt"
            return {
                "ok": True,
                "path": rel,
                "attachment": att,
                "message": f"{label} : {orig_name}",
            }
        except Exception as exc:
            return {"ok": False, "error": f"Erreur lors de la lecture du fichier : {exc}"}

    def add_image_upload(self, filename: str, data_url: str) -> Dict:
        return self.add_file_upload(filename, data_url)

    def remove_pending_upload(self, upload_id: str) -> Dict:
        clean_id = (upload_id or "").strip()
        kept = []
        for att in self.pending_uploads:
            if att.get("id") == clean_id:
                for rkey in ("rel_path", "text_rel_path"):
                    rpath = att.get(rkey)
                    if rpath:
                        self.readonly_files.discard(rpath)
            else:
                kept.append(att)
        self.pending_uploads = kept
        if self._coder is not None:
            self._sync_files_to_coder()
        return {"ok": True}

    def run_verification(self) -> Dict:
        errors: List[str] = []
        checked = 0

        targets = list(self.editable_files) or self.list_project_files(limit=40)
        for rel in targets:
            safe = self.resolve_safe_path(rel)
            if not safe or not safe.is_file():
                continue
            if safe.suffix == ".py":
                checked += 1
                try:
                    py_compile.compile(str(safe), doraise=True)
                except py_compile.PyCompileError as exc:
                    errors.append(f"{rel} : {exc.msg}")

        if errors:
            summary = "Anomalies détectées lors de la vérification :\n" + "\n".join(errors[:8])
            self.messages.append({"role": "info", "content": summary})
            return {"ok": True, "has_errors": True, "report": summary}

        msg = (
            f"Vérification terminée ({checked} fichier(s) Python inspecté(s)) : "
            "aucune erreur de syntaxe détectée."
        )
        self.messages.append({"role": "info", "content": msg})
        return {"ok": True, "has_errors": False, "report": msg}

    def undo_last_commit(self, commit_hash: Optional[str] = None) -> Dict:
        if not self.is_git_repo():
            return {"ok": False, "error": "Aucun dépôt Git actif."}

        commits = self.get_recent_commits(count=2)
        if not commits:
            return {"ok": False, "error": "Aucune sauvegarde à annuler."}

        latest = commits[0]
        target = commit_hash or latest["hash"]

        if target != latest["hash"] and not latest["hash"].startswith(target):
            return {
                "ok": False,
                "error": "Seule la toute dernière modification peut être annulée directement.",
            }

        if latest["hash"] not in self.session_commits:
            return {
                "ok": False,
                "error": (
                    "Par sécurité, seules les modifications créées pendant cette session "
                    "peuvent être annulées en un clic."
                ),
            }

        try:
            if self._coder is not None and getattr(
                self._coder, "last_aider_commit_hash", None
            ) == latest["hash"]:
                self._coder.commands.cmd_undo(None)
            else:
                subprocess.check_call(
                    ["git", "reset", "--hard", "HEAD~1"],
                    cwd=str(self.root),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=WIN_NO_WINDOW,
                )
            self.session_commits.discard(latest["hash"])
            msg = f"La modification « {latest['message']} » a bien été annulée."
            self.messages.append({"role": "info", "content": msg})
            return {"ok": True, "message": msg}
        except Exception as exc:
            return {"ok": False, "error": f"Impossible d'annuler cette étape : {exc}"}

    def _choose_edit_format(self, prompt: str = "") -> Optional[str]:
        if self.mode == "ask":
            return "ask"
        if self.deep_planning == "always":
            return "architect"
        if self.deep_planning == "fast":
            return None
        # Mode automatique : active la planification Architecte sur les chantiers complexes
        low = (prompt or "").lower()
        complex_markers = (
            "architecture",
            "complet",
            "complète",
            "plusieurs pages",
            "réorganise",
            "refonte",
            "construis une application",
            "crée une application",
        )
        if len(prompt) >= 220 or len(self.editable_files) >= 3:
            return "architect"
        if any(marker in low for marker in complex_markers):
            return "architect"
        return None

    def _is_vision_model(self, model_name: Optional[str] = None) -> bool:
        target = (model_name or self.model_name or "").strip()
        for item in DEFAULT_MODELS:
            if item["id"] == target:
                return bool(item.get("vision"))
        low = target.lower()
        return any(
            k in low
            for k in (
                "vision",
                "pixtral",
                "llama-4-scout",
                "qwen3.8-27b",
                "gemma-4",
                "gemini-",
                "gpt-4o",
                "sonnet",
                "claude-3",
                "-vl-",
            )
        )

    def _has_active_image_uploads(self) -> bool:
        all_att = self.pending_uploads + self.session_uploads
        for att in all_att:
            if att.get("kind") == "image" and f".{att.get('ext', '').lower()}" in IMAGE_EXTENSIONS:
                return True
        for rel in self.editable_files | self.readonly_files:
            if Path(rel).suffix.lower() in IMAGE_EXTENSIONS:
                return True
        return False

    def _pick_vision_model_for_turn(self) -> Optional[Dict]:
        """Choisit automatiquement un modèle doté de la vue si le modèle actuel est 100 % texte."""
        if self._is_vision_model(self.model_name):
            return None
        cur_prov = self._provider_for_model(self.model_name)
        # 1. Priorité au modèle Vision du même service d'IA (ex. Groq -> Llama 4 Scout Vision)
        for item in DEFAULT_MODELS:
            if item.get("vision") and item["provider"] == cur_prov:
                if self._has_key_for_provider(item["provider"]):
                    return item
        # 2. Sinon, premier service configuré disposant de la Vision
        for item in DEFAULT_MODELS:
            if item.get("vision") and self._has_key_for_provider(item["provider"]):
                return item
        return None

    def _ensure_coder(self, target_edit_format: Optional[str] = None):
        if (
            self._coder is not None
            and self._coder_edit_format == target_edit_format
            and getattr(self, "_coder_model_id", None) == self.model_name
        ):
            self._sync_files_to_coder()
            return self._coder
        if self._coder is not None:
            self._stash_coder_history()

        from aider import models
        from aider.coders import Coder
        from aider.io import InputOutput
        from aider.repo import GitRepo

        class StudioCaptureIO(InputOutput):
            def __init__(self):
                super().__init__(pretty=False, yes=True, fancy_input=False)
                self.captured_notices: List[str] = []
                self.captured_errors: List[str] = []

            def tool_output(self, *messages, log_only=False, bold=False):
                if not log_only and messages:
                    text = " ".join(str(m) for m in messages if m is not None).strip()
                    if text:
                        self.captured_notices.append(text)

            def tool_warning(self, message="", strip=True):
                if message:
                    self.captured_notices.append(f"Attention : {message}")

            def tool_error(self, message="", strip=True):
                if message:
                    clean_err = str(message).strip()
                    self.captured_errors.append(clean_err)
                    self.captured_notices.append(f"Erreur : {clean_err}")

            def offer_url(self, *args, **kwargs):
                return False

            def confirm_ask(
                self,
                question,
                default="y",
                subject=None,
                explicit_yes_required=False,
                group=None,
                allow_never=False,
            ):
                if explicit_yes_required:
                    return False
                return True

        io = StudioCaptureIO()
        is_modelscope = self.model_name.startswith("modelscope/")
        if is_modelscope:
            actual_name = "openai/" + self.model_name[len("modelscope/") :]
            main_model = models.Model(actual_name, weak_model=actual_name)
            ms_params = {
                "api_base": "https://api-inference.modelscope.cn/v1",
                "api_key": os.environ.get("MODELSCOPE_API_KEY", ""),
            }
            main_model.extra_params = {**(main_model.extra_params or {}), **ms_params}
            if main_model.weak_model and main_model.weak_model is not main_model:
                main_model.weak_model.extra_params = {
                    **(main_model.weak_model.extra_params or {}),
                    **ms_params,
                }
        elif self.model_name.startswith(("nvidia_nim/", "cloudflare/", "mistral/", "codestral/")):
            main_model = models.Model(self.model_name, weak_model=self.model_name)
        else:
            main_model = models.Model(self.model_name, weak_model=self.model_name)

        if self._is_vision_model(self.model_name):
            main_model.info = {**(main_model.info or {}), "supports_vision": True}
            if self.model_name.startswith("gemini/") or self.model_name == "sonnet":
                main_model.info["supports_pdf_input"] = True

        repo = None
        if self.is_git_repo():
            try:
                repo = GitRepo(
                    io,
                    [],
                    str(self.root),
                    models=main_model.commit_message_models(),
                    attribute_author=False,
                    attribute_committer=False,
                    attribute_commit_message_author=False,
                    attribute_commit_message_committer=False,
                    attribute_co_authored_by=False,
                )
            except Exception:
                repo = None

        _install_lightweight_runtime_guards()
        _patch_litellm_provider_quirks()
        fnames = [str(self.root / f) for f in sorted(self.editable_files)]
        ro_fnames = [str(self.root / f) for f in sorted(self.readonly_files)]
        large_unselected = (
            not self.editable_files and len(self.list_project_files(limit=160)) > 120
        )
        chosen_map_tokens = 0 if large_unselected else 512

        coder = Coder.create(
            main_model=main_model,
            edit_format=target_edit_format,
            io=io,
            repo=repo,
            fnames=fnames,
            read_only_fnames=ro_fnames,
            map_tokens=chosen_map_tokens,
            auto_commits=True,
            stream=False,
            suggest_shell_commands=False,
            chat_language=self.chat_language,
            detect_urls=False,
            auto_accept_architect=True,
        )

        orig_get_repo_map = coder.get_repo_map

        def _safe_get_repo_map(*args, **kwargs):
            try:
                return orig_get_repo_map(*args, **kwargs)
            except Exception:
                return None

        coder.get_repo_map = _safe_get_repo_map

        is_native_openai = self.model_name.startswith(("gpt-", "o1", "o3", "openai/"))
        use_detail_high = is_native_openai and not is_modelscope

        def _studio_get_images_message(target_fnames):
            info = coder.main_model.info or {}
            supports_images = bool(info.get("supports_vision"))
            supports_pdfs = bool(info.get("supports_pdf_input") or info.get("max_pdf_size_mb"))
            if not (supports_images or supports_pdfs):
                return None
            image_messages = []
            for fname in target_fnames:
                ext = Path(fname).suffix.lower()
                if ext not in IMAGE_EXTENSIONS and ext != ".pdf":
                    continue
                encoded_pair = _encode_image_for_vision(fname)
                if not encoded_pair:
                    continue
                mime_type, data_url = encoded_pair
                rel_fname = coder.get_rel_fname(fname)
                if mime_type.startswith("image/") and supports_images:
                    img_obj = (
                        {"url": data_url, "detail": "high"}
                        if use_detail_high
                        else {"url": data_url}
                    )
                    image_messages += [
                        {"type": "text", "text": f"Image file: {rel_fname}"},
                        {"type": "image_url", "image_url": img_obj},
                    ]
                elif mime_type == "application/pdf" and supports_pdfs:
                    image_messages += [
                        {"type": "text", "text": f"PDF file: {rel_fname}"},
                        {"type": "image_url", "image_url": data_url},
                    ]
            if not image_messages:
                return None
            return {"role": "user", "content": image_messages}

        coder.get_images_message = _studio_get_images_message

        if self._saved_done_messages:
            coder.done_messages = list(self._saved_done_messages)
        self._coder = coder
        self._coder_edit_format = target_edit_format
        self._coder_model_id = self.model_name
        self._coder_io = io
        return coder

    def _sync_files_to_coder(self) -> None:
        if self._coder is None:
            return
        self._coder.abs_fnames = {
            str((self.root / rel).resolve())
            for rel in self.editable_files
            if (self.root / rel).exists()
        }
        self._coder.abs_read_only_fnames = {
            str((self.root / rel).resolve())
            for rel in self.readonly_files
            if (self.root / rel).exists()
        }

    def _auto_select_mentioned_files(self, prompt: str) -> None:
        """Associe automatiquement les fichiers du projet nommés dans la phrase de l'utilisateur."""
        if not prompt:
            return
        all_files = self.list_project_files(limit=400)
        if not all_files:
            return

        target_set = self.editable_files if self.mode == "code" else self.readonly_files
        by_basename: Dict[str, List[str]] = {}
        for rel in all_files:
            base = rel.rsplit("/", 1)[-1].lower()
            by_basename.setdefault(base, []).append(rel)

        low_prompt = prompt.lower()
        for rel in all_files:
            if len(rel) >= 5 and rel.lower() in low_prompt:
                if self.mode == "code" or rel not in self.editable_files:
                    target_set.add(rel)

        tokens = re.findall(r"[A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,6}", prompt)
        for tok in tokens:
            clean_tok = tok.strip("./").lower()
            matches = by_basename.get(clean_tok, [])
            if len(matches) == 1:
                found = matches[0]
                if self.mode == "code" or found not in self.editable_files:
                    target_set.add(found)

    def _build_boitier_system_context(self) -> str:
        """Construit les consignes d'identité et d'état en direct de BOITIER-CODE."""
        proj_name = self._display_project_name()
        is_self_app = _is_boitier_code_folder(self.root)
        mode_desc = (
            "Discuter / Question (lecture seule : conseille et réponds sans modifier aucun fichier)"
            if self.mode == "ask"
            else "Construire / Modifier (création et modification directe des fichiers cochés)"
        )

        gh = self.get_github_summary()
        rem = gh.get("remote") or {}
        if rem.get("has_remote"):
            shown_slug = rem.get("display_slug") or rem.get("slug") or "GitHub"
            br = gh.get("branch") or "main"
            gh_desc = f"Connecté au dépôt GitHub « {shown_slug} » (branche {br})"
        else:
            gh_desc = "Dossier local sur l'ordinateur (reliage possible via le bouton GitHub)"

        checked = sorted(self.editable_files)
        checked_str = (
            ", ".join(checked[:25])
            if checked
            else "Aucun fichier coché pour l'instant dans l'Explorateur à gauche"
        )

        all_files = self.list_project_files(limit=400)
        sample_files = all_files[:45]
        more_count = max(0, len(all_files) - len(sample_files))
        files_overview = ", ".join(sample_files)
        if more_count > 0:
            files_overview += f" (+ {more_count} autres fichiers)"

        lines = [
            "=== CONTEXTE OFFICIEL DE L'APPLICATION BOITIER-CODE ===",
            "1. IDENTITÉ : Tu es l'assistant IA intégré directement à l'application de bureau "
            "française BOITIER-CODE. Tu ES bien connecté en direct à BOITIER-CODE et au dossier "
            "de projet ouvert sur l'ordinateur de l'utilisateur.",
            "2. RÈGLE DE NOMMAGE : L'application s'appelle exclusivement BOITIER-CODE "
            "(ne mentionne jamais le nom « Aider »). Utilise toujours un français simple, "
            "clair, bienveillant et peu technique, adapté à un utilisateur non programmeur.",
            f"3. PROJET ACTUELLEMENT OUVERT : « {proj_name} » ({len(all_files)} fichiers).",
            f"4. MODE DE TRAVAIL ACTIF : {mode_desc}.",
            f"5. CONNEXION GITHUB : {gh_desc}.",
            f"6. FICHIERS COCHÉS (ACTIFS POUR MODIFICATION) : {checked_str}.",
            f"7. APERÇU DES FICHIERS DU PROJET : {files_overview or 'Dossier vide'}.",
            "8. REPÈRES DE L'INTERFACE BOITIER-CODE POUR GUIDER L'UTILISATEUR :",
            "   - À gauche (Explorateur) : dossiers et fichiers avec cases à cocher (cocher un "
            "fichier le rend « Actif » pour que tu puisses le modifier), bouton « Nouveau projet » "
            "et Actions rapides (Importer page web, Joindre une image, Vérifier erreurs, "
            "Nouvelle session).",
            "   - En haut : modes « Construire / Modifier » et « Discuter / Question », choix du "
            "modèle parmi 7 services d'IA, bouton « Aperçu », bouton « GitHub » (Envoyer sur "
            "GitHub / Récupérer depuis GitHub) et bouton « Réglages » (4 thèmes dont VS Code "
            "Sombre par défaut, 5 polices, clés d'IA).",
            "   - À droite : onglets « Modifications » (avant/après + Annuler la dernière "
            "modification), « Aperçu » (formats Ordinateur / Android / iPhone + Pivoter), "
            "« Historique » et « Fichier ».",
        ]

        if is_self_app:
            lines.append(
                "9. AUTO-ÉVOLUTION DE BOITIER-CODE : Le projet actuellement ouvert EST le code "
                "source de BOITIER-CODE lui-même ! Ses fichiers clés sont : "
                "`aider/studio/static/index.html` (structure visuelle), "
                "`aider/studio/static/styles.css` (couleurs et thèmes VS Code), "
                "`aider/studio/static/app.js` (logique de l'interface), "
                "`aider/studio/bridge.py` (moteur et IA), "
                "`aider/studio/server.py` (fenêtre logicielle / navigateur) et "
                "`aider/studio/github_sync.py` (synchronisation GitHub). "
                "Si l'utilisateur souhaite faire évoluer BOITIER-CODE et que le fichier concerné "
                "n'est pas encore coché, indique-lui simplement quel fichier cocher dans "
                "l'Explorateur à gauche (via « Rechercher un fichier... »)."
            )

        if self.session_uploads:
            up_items = []
            for att in self.session_uploads[-10:]:
                dims_note = f" ({att['dimensions']})" if att.get("dimensions") else ""
                up_items.append(
                    f"« {att['display_name']} » [{att['ext']}{dims_note}, "
                    f"chemin local: {att['rel_path']}, URL aperçu: {att['url']}]"
                )
            lines.append("10. PIÈCES JOINTES PAR L'UTILISATEUR : " + " ; ".join(up_items))

        lines.append("=======================================================")
        return "\n".join(lines)

    def _apply_boitier_context_to_coder(self, coder) -> None:
        ctx = self._build_boitier_system_context()
        if getattr(coder, "main_model", None) is not None:
            coder.main_model.system_prompt_prefix = ctx
            ed_model = getattr(coder.main_model, "editor_model", None)
            if ed_model is not None and ed_model is not coder.main_model:
                ed_model.system_prompt_prefix = ctx

    def send_chat_message(self, user_text: str) -> Dict:
        raw_prompt = (user_text or "").strip()
        if not raw_prompt and not self.pending_uploads:
            return {"ok": False, "error": "Veuillez écrire un message ou joindre un fichier."}

        prompt = raw_prompt or "Analyse ce fichier joint et décris-moi simplement son contenu."

        with self.lock:
            turn_uploads = list(self.pending_uploads)
            self.pending_uploads = []
            if turn_uploads:
                self.session_uploads.extend(turn_uploads)

            user_entry: Dict = {"role": "user", "content": prompt}
            if turn_uploads:
                user_entry["attachments"] = turn_uploads
            self.messages.append(user_entry)

            if not self.has_any_api_key():
                guide = (
                    "Pour que je puisse analyser et modifier vos fichiers avec l'IA, "
                    "veuillez configurer une clé d'accès :\n\n"
                    "1. Cliquez sur le bouton **Réglages** en haut à droite.\n"
                    "2. Collez la clé du service de votre choix (**Groq**, **Google Gemini**, "
                    "**ModelScope**, **Cloudflare Workers AI**, **OpenRouter**, "
                    "**NVIDIA AI** ou **Mistral AI**), puis cliquez sur **Enregistrer**.\n\n"
                    "Renouvelez ensuite votre message pour lancer le traitement."
                )
                reply_msg = {
                    "role": "assistant",
                    "content": guide,
                    "needs_setup": "api_key",
                }
                self.messages.append(reply_msg)
                return {"ok": True, "reply": reply_msg}

            selected_prov = self._provider_for_model(self.model_name)
            if selected_prov and not self._has_key_for_provider(selected_prov):
                prov_label = PROVIDER_LABELS.get(selected_prov, selected_prov)
                msg_missing = (
                    f"Vous avez sélectionné un modèle **{prov_label}**, mais aucune clé "
                    f"**{prov_label}** n'est encore enregistrée.\n\n"
                    "Cliquez sur **Réglages** pour ajouter cette clé, ou choisissez dans le "
                    "menu supérieur un service déjà configuré."
                )
                reply_msg = {
                    "role": "assistant",
                    "content": msg_missing,
                    "needs_setup": "api_key",
                }
                self.messages.append(reply_msg)
                return {"ok": True, "reply": reply_msg}

            if selected_prov == "cloudflare" and not os.environ.get("CLOUDFLARE_ACCOUNT_ID"):
                msg_cf = (
                    "Votre clé **Cloudflare Workers AI** est enregistrée, mais il manque votre "
                    "**Identifiant de compte Cloudflare (Account ID)**.\n\n"
                    "Cliquez sur **Réglages** pour le renseigner à côté de la clé Cloudflare."
                )
                reply_msg = {
                    "role": "assistant",
                    "content": msg_cf,
                    "needs_setup": "api_key",
                }
                self.messages.append(reply_msg)
                return {"ok": True, "reply": reply_msg}

            if not self.check_aider_engine_installed():
                guide = (
                    "Votre clé d'accès est bien enregistrée ! Pour terminer l'installation "
                    "des composants internes de **BOITIER-CODE** sur cet ordinateur, fermez "
                    "puis relancez simplement **BOITIER-CODE.exe** (ou exécutez "
                    "`python aider/studio/setup_deps.py`).\n\n"
                    "En attendant, vous pouvez déjà explorer tous vos fichiers, vos sauvegardes "
                    "et les comparaisons Avant/Après !"
                )
                reply_msg = {
                    "role": "assistant",
                    "content": guide,
                    "needs_setup": "install",
                }
                self.messages.append(reply_msg)
                return {"ok": True, "reply": reply_msg}

            try:
                from aider.coders import base_coder

                self._auto_select_mentioned_files(prompt)

                full_prompt = prompt
                if self.web_snippets:
                    extra = "\n\n".join(
                        f"Contenu de {item['url']} :\n{item['content']}"
                        for item in self.web_snippets
                    )
                    full_prompt = f"{extra}\n\nDemande : {prompt}"
                    self.web_snippets = []

                has_images = self._has_active_image_uploads()
                turn_has_new_image = any(a.get("kind") == "image" for a in turn_uploads)
                original_model_name = self.model_name
                vision_override = self._pick_vision_model_for_turn() if has_images else None
                vision_note = ""

                if vision_override is not None:
                    self.model_name = vision_override["id"]
                    if turn_has_new_image:
                        vision_note = (
                            f"*Lecture visuelle activée automatiquement avec "
                            f"**{vision_override['label']}**.*\n\n"
                        )
                elif turn_has_new_image and not self._is_vision_model(self.model_name):
                    vision_note = (
                        "*Note : le modèle actuel traite uniquement le texte et les "
                        "dimensions du fichier image. Pour que l'IA voie aussi le dessin "
                        "ou la photo en détail, activez une clé Groq, Gemini ou Mistral "
                        "dans Réglages.*\n\n"
                    )

                fallbacks = (
                    self._get_fallback_models(self.model_name, require_vision=has_images)
                    if self.auto_fallback
                    else []
                )

                orig_timeout = getattr(base_coder, "RETRY_TIMEOUT", 60)
                if fallbacks:
                    base_coder.RETRY_TIMEOUT = 2

                chosen_fmt = self._choose_edit_format(prompt)
                if vision_override is not None and chosen_fmt == "architect":
                    chosen_fmt = None

                primary_prov = self._provider_for_model(self.model_name)
                last_run_exc: Optional[Exception] = None
                try:
                    coder = self._ensure_coder(chosen_fmt)
                    self._sync_files_to_coder()
                    self._apply_boitier_context_to_coder(coder)
                    if self._coder_io is not None:
                        self._coder_io.captured_notices.clear()
                        self._coder_io.captured_errors.clear()

                    prev_commit = getattr(coder, "last_aider_commit_hash", None)
                    prev_cost = float(getattr(coder, "total_cost", 0.0) or 0.0)

                    try:
                        reply_text = coder.run(with_message=full_prompt) or ""
                    except Exception as run_exc:
                        reply_text = ""
                        last_run_exc = run_exc

                    had_err = bool(
                        last_run_exc is not None
                        or (self._coder_io and self._coder_io.captured_errors)
                    )
                    primary_err_raw = (
                        str(last_run_exc)
                        if last_run_exc is not None
                        else "\n".join(
                            (self._coder_io.captured_errors if self._coder_io else [])[-2:]
                        )
                    )

                    # 1. Avant de changer de service, teste les variantes du MÊME service configuré
                    if not reply_text.strip() and had_err and primary_prov:
                        same_prov_candidates: List[Dict] = [
                            m
                            for m in DEFAULT_MODELS
                            if m["provider"] == primary_prov
                            and m["id"] != self.model_name
                            and (not has_images or m.get("vision"))
                        ]
                        if (
                            primary_prov == "mistral"
                            and not has_images
                            and os.environ.get("MISTRAL_API_KEY")
                            and not os.environ.get("CODESTRAL_API_KEY")
                        ):
                            os.environ["CODESTRAL_API_KEY"] = os.environ["MISTRAL_API_KEY"]
                            same_prov_candidates.append(
                                {
                                    "id": "codestral/codestral-latest",
                                    "label": "Mistral Codestral",
                                    "provider": "codestral",
                                }
                            )
                        low_p = primary_err_raw.lower()
                        is_auth_err = any(
                            k in low_p
                            for k in (
                                "401",
                                "invalid_api_key",
                                "api key not valid",
                                "authentication",
                                "unauthorized",
                            )
                        )
                        for alt in same_prov_candidates:
                            if is_auth_err and alt["provider"] == primary_prov:
                                continue
                            self.model_name = alt["id"]
                            self._stash_coder_history()
                            coder = self._ensure_coder(chosen_fmt)
                            self._sync_files_to_coder()
                            self._apply_boitier_context_to_coder(coder)
                            if self._coder_io is not None:
                                self._coder_io.captured_notices.clear()
                                self._coder_io.captured_errors.clear()
                            prev_cost = float(getattr(coder, "total_cost", 0.0) or 0.0)
                            try:
                                reply_text = coder.run(with_message=full_prompt) or ""
                                last_run_exc = None
                            except Exception as alt_exc:
                                reply_text = ""
                                last_run_exc = alt_exc
                                continue
                            if reply_text.strip() or not (
                                self._coder_io and self._coder_io.captured_errors
                            ):
                                had_err = False
                                if vision_override is None and not has_images:
                                    original_model_name = alt["id"]
                                    self.settings["model"] = alt["id"]
                                    self._save_settings()
                                break

                    # 2. Relais inter-services transparent (sans écraser le choix permanent)
                    fallback_note = ""
                    if not reply_text.strip() and had_err and fallbacks:
                        reason_fr = self._short_relay_reason_fr(primary_err_raw, primary_prov)
                        for candidate in fallbacks:
                            self.model_name = candidate["id"]
                            self._stash_coder_history()
                            coder = self._ensure_coder(chosen_fmt)
                            self._sync_files_to_coder()
                            self._apply_boitier_context_to_coder(coder)
                            if self._coder_io is not None:
                                self._coder_io.captured_notices.clear()
                                self._coder_io.captured_errors.clear()
                            prev_cost = float(getattr(coder, "total_cost", 0.0) or 0.0)
                            try:
                                reply_text = coder.run(with_message=full_prompt) or ""
                                last_run_exc = None
                            except Exception as fb_exc:
                                reply_text = ""
                                last_run_exc = fb_exc
                                continue
                            if reply_text.strip() or not (
                                self._coder_io and self._coder_io.captured_errors
                            ):
                                fallback_note = (
                                    f"*Relais automatique vers **{candidate['label']}** "
                                    f"({reason_fr}).*\n\n"
                                )
                                break
                    if not reply_text.strip() and last_run_exc is not None:
                        raise last_run_exc
                finally:
                    base_coder.RETRY_TIMEOUT = orig_timeout
                    self.model_name = original_model_name

                if not reply_text.strip() and self._coder_io and self._coder_io.captured_notices:
                    raw_notices = "\n".join(self._coder_io.captured_notices[-4:])
                    if self._coder_io.captured_errors:
                        reply_text = self._friendly_ai_error_fr(
                            "\n".join(self._coder_io.captured_errors[-2:])
                        )
                    else:
                        reply_text = raw_notices
                prefix_notes = fallback_note or vision_note
                if prefix_notes and reply_text:
                    reply_text = prefix_notes + reply_text

                new_total = float(getattr(coder, "total_cost", 0.0) or 0.0)
                self.last_message_cost = max(0.0, new_total - prev_cost)
                self.total_cost = new_total

                # Synchronise dans la liste gauche tout nouveau fichier créé par l'assistant
                for abs_f in getattr(coder, "abs_fnames", set()) or set():
                    p_abs = Path(abs_f).resolve()
                    if p_abs.exists() and p_abs.is_relative_to(self.root):
                        self.editable_files.add(p_abs.relative_to(self.root).as_posix())

                edited = sorted(getattr(coder, "aider_edited_files", None) or [])
                new_commit = getattr(coder, "last_aider_commit_hash", None)
                commit_info = None
                if new_commit and new_commit != prev_commit:
                    self.session_commits.add(new_commit)
                    commit_info = {
                        "hash": new_commit,
                        "short_hash": new_commit[:7],
                        "message": getattr(coder, "last_aider_commit_message", "") or "Sauvegarde",
                    }

                reply_msg = {
                    "role": "assistant",
                    "content": reply_text or "Opération terminée.",
                    "edited_files": edited,
                    "commit": commit_info,
                }
                self.messages.append(reply_msg)
                return {"ok": True, "reply": reply_msg}
            except Exception as exc:
                err_reply = {
                    "role": "assistant",
                    "content": self._friendly_ai_error_fr(str(exc)),
                    "needs_setup": "api_key",
                }
                self.messages.append(err_reply)
                return {"ok": True, "reply": err_reply}

    def get_github_summary(self) -> Dict:
        is_repo = self.is_git_repo()
        branch = self.get_current_branch() if is_repo else ""
        remote_info = parse_github_remote("")
        unsaved_files = 0
        ahead = 0
        behind = 0
        has_upstream = False

        if is_repo:
            ok_rem, out_rem, _ = run_git_command(
                ["remote", "get-url", "origin"],
                cwd=self.root,
                timeout=4,
            )
            if ok_rem and out_rem.strip():
                remote_info = parse_github_remote(out_rem.strip())
                if self.root.resolve() == APP_INSTALL_ROOT and remote_info.get("slug"):
                    remote_info["display_slug"] = re.sub(
                        r"/aider$",
                        "/BOITIER-CODE",
                        remote_info["slug"],
                        flags=re.IGNORECASE,
                    )

            ok_st, out_st, _ = run_git_command(
                ["status", "--porcelain"],
                cwd=self.root,
                timeout=5,
            )
            if ok_st:
                for line in out_st.splitlines():
                    if len(line) > 3:
                        rel = line[3:].strip().strip('"')
                        top = rel.split("/", 1)[0]
                        if top not in IGNORED_DIRS and not rel.startswith(".env"):
                            unsaved_files += 1

            ok_ab, out_ab, _ = run_git_command(
                ["rev-list", "--left-right", "--count", "@{upstream}...HEAD"],
                cwd=self.root,
                timeout=4,
            )
            if ok_ab and out_ab.strip():
                has_upstream = True
                parts = out_ab.strip().split()
                if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                    behind = int(parts[0])
                    ahead = int(parts[1])

        token = self._get_github_token()
        recent_items = []
        for p_str in self.settings.get("recent_projects", []):
            p_obj = Path(p_str)
            if p_obj.is_dir():
                recent_items.append(
                    {
                        "name": self._display_project_name(p_obj),
                        "path": str(p_obj),
                        "active": p_obj.resolve() == self.root.resolve(),
                    }
                )

        return {
            "is_git_repo": is_repo,
            "branch": branch,
            "remote": remote_info,
            "unsaved_files": unsaved_files,
            "ahead": ahead,
            "behind": behind,
            "has_upstream": has_upstream,
            "token_configured": bool(token),
            "token_masked": mask_key(token),
            "account": self._github_account_cache
            or {"connected": False, "login": "", "name": "", "html_url": "", "source": "none"},
            "projects_dir": str((Path.home() / "Projets_BOITIER-CODE").resolve()),
            "recent_projects": recent_items,
        }

    def get_github_account_and_repos(self) -> Dict:
        token = self._get_github_token()
        account = verify_github_account(token)
        self._github_account_cache = account
        repos_res = fetch_user_github_repos(token)
        return {
            "ok": True,
            "account": account,
            "repos": repos_res.get("repos", []),
            "repos_error": repos_res.get("error", ""),
        }

    def connect_github_account(self, token_input: str) -> Dict:
        clean = (token_input or "").strip()
        if clean == "":
            self.settings["github_token"] = ""
            self._github_account_cache = None
            self._save_settings()
            return {"ok": True, "message": "Clé personnelle GitHub retirée de cet ordinateur."}

        if clean.startswith("••••"):
            clean = self._get_github_token()

        info = verify_github_account(clean)
        if not info.get("connected"):
            return {
                "ok": False,
                "error": info.get("error") or "Impossible de vérifier cette clé sur GitHub.",
            }

        self.settings["github_token"] = clean
        self._github_account_cache = info
        self._save_settings()
        repos_res = fetch_user_github_repos(clean)
        login = info.get("login", "")
        return {
            "ok": True,
            "account": info,
            "repos": repos_res.get("repos", []),
            "message": f"Compte GitHub @{login} connecté avec succès !",
        }

    def save_local_checkpoint(self, message: str = "") -> Dict:
        if not self.git_available:
            return {"ok": False, "error": "Git n'est pas installé sur cet ordinateur."}

        with self.lock:
            if not self.is_git_repo():
                ok_init, _, err_init = run_git_command(["init"], cwd=self.root, timeout=10)
                if not ok_init:
                    return {"ok": False, "error": friendly_git_error(err_init)}

            run_git_command(["add", "-A"], cwd=self.root, timeout=15)
            # Ne jamais inclure les fichiers sensibles ou temporaires
            run_git_command(
                ["reset", "HEAD", "--", ".env", ".boitier-code", ".aider.studio"],
                cwd=self.root,
                timeout=5,
            )

            ok_clean, _, _ = run_git_command(
                ["diff", "--cached", "--quiet"],
                cwd=self.root,
                timeout=5,
            )
            if ok_clean:
                return {"ok": True, "created": False, "message": "Tout est déjà sauvegardé."}

            login = (self._github_account_cache or {}).get("login", "")
            ensure_git_identity(self.root, github_login=login)
            commit_title = (message or "").strip() or "Sauvegarde depuis BOITIER-CODE"
            ok_c, _, err_c = run_git_command(
                ["commit", "-m", commit_title],
                cwd=self.root,
                timeout=20,
            )
            if not ok_c:
                return {"ok": False, "error": friendly_git_error(err_c)}

            ok_h, out_h, _ = run_git_command(["rev-parse", "HEAD"], cwd=self.root, timeout=5)
            if ok_h and out_h.strip():
                self.session_commits.add(out_h.strip())

            info_msg = f"Sauvegarde enregistrée : « {commit_title} »"
            self.messages.append({"role": "info", "content": info_msg})
            return {"ok": True, "created": True, "message": info_msg}

    def push_to_github(self, commit_message: str = "", include_unsaved: bool = True) -> Dict:
        if not self.is_git_repo():
            return {
                "ok": False,
                "error": (
                    "Ce dossier n'est pas encore relié à GitHub. Utilisez la section "
                    "« Relier ou créer un dépôt GitHub » juste en dessous."
                ),
            }

        gh_state = self.get_github_summary()
        if not gh_state["remote"]["has_remote"]:
            return {
                "ok": False,
                "error": (
                    "Aucun dépôt GitHub n'est encore relié à ce dossier. "
                    "Reliez un lien GitHub ou créez un nouveau dépôt ci-dessous."
                ),
            }

        if include_unsaved and gh_state["unsaved_files"] > 0:
            save_res = self.save_local_checkpoint(
                commit_message.strip() or "Mise à jour depuis BOITIER-CODE"
            )
            if not save_res.get("ok"):
                return save_res

        branch = self.get_current_branch()
        if not branch or branch == "HEAD":
            return {"ok": False, "error": "Aucune branche Git active détectée."}

        with self.lock:
            token = self._get_github_token()
            ok, _, err = run_git_command(
                ["push", "-u", "origin", branch],
                cwd=self.root,
                github_token=token,
                timeout=90,
            )
            if not ok:
                return {"ok": False, "error": friendly_git_error(err)}

            slug = (
                gh_state["remote"].get("display_slug")
                or gh_state["remote"].get("slug")
                or "GitHub"
            )
            msg = f"Modifications envoyées sur GitHub ({slug} · branche {branch})."
            self.messages.append({"role": "info", "content": msg})
            return {"ok": True, "message": msg}

    def pull_from_github(self) -> Dict:
        if not self.is_git_repo():
            self._ensure_app_install_git_link(allow_bg_fetch=False)
        if not self.is_git_repo():
            return {"ok": False, "error": "Ce dossier n'est pas relié à GitHub."}

        gh_state = self.get_github_summary()
        if not gh_state["remote"]["has_remote"]:
            return {"ok": False, "error": "Aucun dépôt GitHub relié à ce dossier."}

        branch = self.get_current_branch() or "main"
        if branch == "HEAD":
            return {"ok": False, "error": "Aucune branche Git active détectée."}

        with self.lock:
            token = self._get_github_token()
            _, before_sha, _ = run_git_command(["rev-parse", "HEAD"], cwd=self.root, timeout=5)
            before_sha = before_sha.strip()
            if not self._has_git_head():
                refspec = f"+refs/heads/{branch}:refs/remotes/origin/{branch}"
                ok_f, _, err_f = run_git_command(
                    ["fetch", "origin", refspec],
                    cwd=self.root,
                    github_token=token,
                    timeout=90,
                )
                if not ok_f:
                    return {"ok": False, "error": friendly_git_error(err_f)}
                run_git_command(
                    ["reset", "--hard", f"origin/{branch}"], cwd=self.root, timeout=15
                )
                run_git_command(
                    ["branch", f"--set-upstream-to=origin/{branch}", branch],
                    cwd=self.root,
                    timeout=5,
                )
            else:
                ok, _, err = run_git_command(
                    ["pull", "--ff-only", "origin", branch],
                    cwd=self.root,
                    github_token=token,
                    timeout=90,
                )
                if not ok:
                    return {"ok": False, "error": friendly_git_error(err)}

            _, after_sha, _ = run_git_command(["rev-parse", "HEAD"], cwd=self.root, timeout=5)
            after_sha = after_sha.strip()
            app_updated = (
                bool(after_sha)
                and after_sha != before_sha
                and _is_boitier_code_folder(self.root)
            )

            self._coder = None
            slug = (
                gh_state["remote"].get("display_slug")
                or gh_state["remote"].get("slug")
                or "GitHub"
            )
            msg = f"Projet mis à jour depuis GitHub ({slug})."
            self.messages.append({"role": "info", "content": msg})
            return {
                "ok": True,
                "message": msg,
                "restart_recommended": app_updated,
            }

    def create_blank_project(self, project_name: str, dest_parent: str = "") -> Dict:
        clean_name = re.sub(r"[^A-Za-z0-9_.-]", "-", (project_name or "").strip()).strip("-")
        if not clean_name:
            return {"ok": False, "error": "Veuillez donner un nom valide au nouveau projet."}

        parent = (
            Path(dest_parent).expanduser().resolve()
            if (dest_parent or "").strip()
            else (Path.home() / "Projets_BOITIER-CODE").resolve()
        )
        parent.mkdir(parents=True, exist_ok=True)
        target_dir = (parent / clean_name).resolve()

        if target_dir.exists() and any(target_dir.iterdir()):
            return {
                "ok": False,
                "error": (
                    f"Un projet nommé « {clean_name} » existe déjà. "
                    "Choisissez un autre nom ou ouvrez-le depuis les projets récents."
                ),
            }

        target_dir.mkdir(parents=True, exist_ok=True)
        starter_html = (
            "<!DOCTYPE html>\n"
            "<html lang=\"fr\">\n"
            "<head>\n"
            "  <meta charset=\"UTF-8\" />\n"
            "  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />\n"
            f"  <title>{clean_name}</title>\n"
            "  <link rel=\"stylesheet\" href=\"style.css\" />\n"
            "</head>\n"
            "<body>\n"
            "  <main class=\"container\">\n"
            f"    <h1>Bienvenue sur {clean_name}</h1>\n"
            "    <p>Décrivez dans BOITIER-CODE ce que vous souhaitez construire ici.</p>\n"
            "  </main>\n"
            "</body>\n"
            "</html>\n"
        )
        starter_css = (
            "body {\n"
            "  font-family: Inter, system-ui, sans-serif;\n"
            "  margin: 0;\n"
            "  padding: 40px 20px;\n"
            "  background: #f8fafc;\n"
            "  color: #0f172a;\n"
            "}\n\n"
            ".container {\n"
            "  max-width: 720px;\n"
            "  margin: 0 auto;\n"
            "  background: #ffffff;\n"
            "  border: 1px solid #e2e8f0;\n"
            "  border-radius: 14px;\n"
            "  padding: 28px;\n"
            "}\n\n"
            "@media (max-width: 480px) {\n"
            "  body {\n"
            "    padding: 16px 12px;\n"
            "  }\n"
            "  .container {\n"
            "    padding: 20px 16px;\n"
            "    border-radius: 12px;\n"
            "  }\n"
            "  h1 {\n"
            "    font-size: 1.4rem;\n"
            "  }\n"
            "}\n"
        )
        (target_dir / "index.html").write_text(starter_html, encoding="utf-8")
        (target_dir / "style.css").write_text(starter_css, encoding="utf-8")

        if self.git_available:
            ok_init, _, _ = run_git_command(["init", "-b", "main"], cwd=target_dir, timeout=10)
            if not ok_init:
                run_git_command(["init"], cwd=target_dir, timeout=10)
            login = (self._github_account_cache or {}).get("login", "")
            ensure_git_identity(target_dir, github_login=login)
            run_git_command(["add", "index.html", "style.css"], cwd=target_dir, timeout=10)
            run_git_command(
                ["commit", "-m", f"Création initiale du projet {clean_name}"],
                cwd=target_dir,
                timeout=10,
            )

        res = self.switch_project(str(target_dir))
        if res.get("ok"):
            self.editable_files.update({"index.html", "style.css"})
            res["message"] = f"Nouveau projet « {clean_name} » créé et prêt à l'emploi."
        return res

    def switch_project(self, folder_path: str) -> Dict:
        raw = (folder_path or "").strip()
        if not raw:
            return {"ok": False, "error": "Veuillez indiquer un dossier de projet."}

        target = Path(raw).expanduser().resolve()
        if not target.exists() or not target.is_dir():
            return {"ok": False, "error": f"Dossier introuvable : {raw}"}

        with self.lock:
            self.root = self._detect_root(str(target))
            self.editable_files.clear()
            self.readonly_files.clear()
            self.session_commits.clear()
            self.web_snippets.clear()
            self.pending_uploads = []
            self.session_uploads = []
            self._saved_done_messages = []
            self._coder = None
            self._coder_edit_format = None
            self._coder_model_id = None
            self._record_recent_project(self.root)
            self.messages = [self._welcome_message()]
            disp = self._display_project_name()
            return {"ok": True, "message": f"Projet « {disp} » ouvert."}

    def clone_or_open_github_repo(self, repo_input: str, dest_parent: str = "") -> Dict:
        parsed = normalize_github_clone_target(repo_input)
        if not parsed:
            return {
                "ok": False,
                "error": (
                    "Lien GitHub non reconnu. Exemple attendu : "
                    "https://github.com/Boitier13/mon-projet"
                ),
            }

        clone_url, repo_name = parsed
        parent = (
            Path(dest_parent).expanduser().resolve()
            if (dest_parent or "").strip()
            else (Path.home() / "Projets_BOITIER-CODE").resolve()
        )
        parent.mkdir(parents=True, exist_ok=True)
        dest_dir = (parent / repo_name).resolve()

        # Si déjà téléchargé sur l'ordinateur, on l'ouvre directement
        if (dest_dir / ".git").exists():
            return self.switch_project(str(dest_dir))

        if dest_dir.exists() and any(dest_dir.iterdir()):
            return {
                "ok": False,
                "error": (
                    f"Le dossier « {dest_dir} » existe déjà et n'est pas vide. "
                    "Ouvrez-le via « Dossier sur mon ordinateur »."
                ),
            }

        token = self._get_github_token()
        ok, _, err = run_git_command(
            ["clone", clone_url, str(dest_dir)],
            cwd=parent,
            github_token=token,
            timeout=180,
        )
        if not ok:
            return {"ok": False, "error": friendly_git_error(err)}

        return self.switch_project(str(dest_dir))

    def link_or_create_github_repo(
        self,
        name: str = "",
        description: str = "",
        private: bool = True,
        remote_url: str = "",
    ) -> Dict:
        if not self.git_available:
            return {"ok": False, "error": "Git n'est pas installé sur cet ordinateur."}

        target_url = ""
        web_url = ""
        if (remote_url or "").strip():
            parsed = normalize_github_clone_target(remote_url)
            if not parsed:
                return {"ok": False, "error": "Lien GitHub invalide."}
            target_url, _ = parsed
            info = parse_github_remote(target_url)
            web_url = info.get("web_url", "")
        else:
            token = self._get_github_token()
            if not token:
                return {
                    "ok": False,
                    "error": (
                        "Connectez d'abord votre clé personnelle GitHub dans « Mon compte GitHub » "
                        "pour créer un nouveau dépôt automatiquement."
                    ),
                }
            created = create_user_github_repo(
                token,
                name=name or self.root.name,
                description=description,
                private=private,
            )
            if not created.get("ok"):
                return created
            target_url = created["clone_url"]
            web_url = created["web_url"]

        if not self.is_git_repo():
            ok_i, _, err_i = run_git_command(["init", "-b", "main"], cwd=self.root, timeout=10)
            if not ok_i:
                run_git_command(["init"], cwd=self.root, timeout=10)

        ok_has, _, _ = run_git_command(["remote", "get-url", "origin"], cwd=self.root, timeout=4)
        if ok_has:
            ok_r, _, err_r = run_git_command(
                ["remote", "set-url", "origin", target_url],
                cwd=self.root,
                timeout=6,
            )
        else:
            ok_r, _, err_r = run_git_command(
                ["remote", "add", "origin", target_url],
                cwd=self.root,
                timeout=6,
            )
        if not ok_r:
            return {"ok": False, "error": friendly_git_error(err_r)}

        msg = f"Dépôt GitHub relié avec succès ({web_url or target_url})."
        self.messages.append({"role": "info", "content": msg})
        return {"ok": True, "message": msg, "web_url": web_url}

    def get_preview_info(self) -> Dict:
        """Détecte automatiquement les pages HTML prévisualisables du projet ouvert."""
        is_self_repo = self.root.resolve() == APP_INSTALL_ROOT
        all_files = self.list_project_files(limit=400)
        html_candidates: List[str] = []
        for f in all_files:
            if not f.lower().endswith((".html", ".htm")):
                continue
            if is_self_repo and f.startswith(("aider/", "benchmark/", "tests/")):
                continue
            html_candidates.append(f)

        preferred_order = (
            "index.html",
            "public/index.html",
            "src/index.html",
            "dist/index.html",
            "docs/index.html",
        )
        entry = ""
        for pref in preferred_order:
            if pref in html_candidates:
                entry = pref
                break
        if not entry and html_candidates:
            entry = html_candidates[0]

        return {
            "has_static_html": bool(entry),
            "default_entry": entry,
            "html_files": html_candidates[:25],
        }

    def get_state(self, use_cache: bool = False) -> Dict:
        now = time.monotonic()
        root_key = str(self.root)
        cached = self._state_snapshot_cache
        if (
            use_cache
            and cached is not None
            and cached.get("root_key") == root_key
            and (now - cached.get("ts", 0.0)) < 8.0
        ):
            all_files = cached["all_files"]
            is_git = cached["is_git"]
            branch = cached["branch"]
            diff_data = cached["diff"]
            commits_data = cached["commits"]
            github_data = cached["github"]
            preview_data = cached["preview"]
        else:
            all_files = self.list_project_files()
            is_git = self.is_git_repo()
            branch = self.get_current_branch()
            diff_data = self.get_diff_summary()
            commits_data = self.get_recent_commits()
            github_data = self.get_github_summary()
            preview_data = self.get_preview_info()
            self._state_snapshot_cache = {
                "root_key": root_key,
                "ts": now,
                "all_files": all_files,
                "is_git": is_git,
                "branch": branch,
                "diff": diff_data,
                "commits": commits_data,
                "github": github_data,
                "preview": preview_data,
            }

        file_items = []
        for f in all_files:
            if f in self.editable_files:
                status = "editable"
            elif f in self.readonly_files:
                status = "readonly"
            else:
                status = "inactive"
            file_items.append({"path": f, "status": status})

        providers = {}
        stored_keys = self.settings.get("api_keys", {})
        for prov, env_var in PROVIDER_ENV_MAP.items():
            val = os.environ.get(env_var) or stored_keys.get(prov, "")
            is_non_secret = prov in NON_SECRET_PROVIDER_FIELDS
            providers[prov] = {
                "configured": bool(val),
                "masked": val if is_non_secret else mask_key(val),
                "warning": self._key_format_warning(prov, val),
            }

        self._state_seq += 1
        return {
            "state_seq": self._state_seq,
            "boot_id": self._boot_id,
            "backend_version": STUDIO_BACKEND_VERSION,
            "project_name": self._display_project_name(),
            "project_path": root_key,
            "is_git_repo": is_git,
            "branch": branch,
            "engine_installed": self.check_aider_engine_installed(),
            "has_api_key": self.has_any_api_key(),
            "mode": self.mode,
            "model": self.model_name,
            "available_models": DEFAULT_MODELS,
            "theme": self.theme,
            "font": self.font,
            "chat_language": self.chat_language,
            "auto_fallback": self.auto_fallback,
            "deep_planning": self.deep_planning,
            "providers": providers,
            "cost": {
                "last": round(self.last_message_cost, 4),
                "session": round(self.total_cost, 4),
            },
            "files": file_items,
            "editable_count": len(self.editable_files),
            "readonly_count": len(self.readonly_files),
            "pending_uploads": self.pending_uploads,
            "messages": self.messages,
            "diff": diff_data,
            "commits": commits_data,
            "github": github_data,
            "preview": preview_data,
        }
