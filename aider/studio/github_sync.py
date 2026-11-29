import base64
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

GITHUB_API_BASE = "https://api.github.com"
WIN_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def scrub_secrets(text: str) -> str:
    """Masque tout en-tête ou jeton éventuel dans un message d'erreur Git."""
    if not text:
        return ""
    cleaned = re.sub(r"basic\s+[A-Za-z0-9+/=]+", "basic ****", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"(ghp_|github_pat_)[A-Za-z0-9_]+", "****", cleaned)
    cleaned = re.sub(r"https://[^@\s]+@github\.com", "https://github.com", cleaned)
    return cleaned.strip()


def parse_github_remote(remote_url: str) -> Dict:
    """Extrait proprement les informations d'un dépôt GitHub à partir d'une URL Git."""
    raw = (remote_url or "").strip()
    if not raw:
        return {
            "has_remote": False,
            "is_github": False,
            "owner": "",
            "repo": "",
            "slug": "",
            "web_url": "",
            "clean_url": "",
        }

    clean = re.sub(r"^https://[^@/]+@", "https://", raw)
    match = re.search(
        r"github\.com[:/](?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?/?$",
        clean,
    )
    if match:
        owner = match.group("owner")
        repo = match.group("repo")
        slug = f"{owner}/{repo}"
        return {
            "has_remote": True,
            "is_github": True,
            "owner": owner,
            "repo": repo,
            "slug": slug,
            "web_url": f"https://github.com/{slug}",
            "clean_url": f"https://github.com/{slug}.git",
        }

    return {
        "has_remote": True,
        "is_github": False,
        "owner": "",
        "repo": "",
        "slug": clean,
        "web_url": clean if clean.startswith("http") else "",
        "clean_url": clean,
    }


def normalize_github_clone_target(url_or_slug: str) -> Optional[Tuple[str, str]]:
    """Accepte 'Proprietaire/Projet' ou n'importe quel lien github.com et renvoie (url, nom)."""
    val = (url_or_slug or "").strip()
    if not val:
        return None

    # Format court : Proprietaire/Projet
    short_match = re.match(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?$", val)
    if short_match and "://" not in val:
        owner, repo = short_match.group(1), short_match.group(2)
        return f"https://github.com/{owner}/{repo}.git", repo

    # Lien complet GitHub (même si l'utilisateur a copié /tree/main ou un sous-dossier)
    url_match = re.search(
        r"github\.com[:/]([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git|/|$)",
        val,
    )
    if url_match:
        owner, repo = url_match.group(1), url_match.group(2)
        return f"https://github.com/{owner}/{repo}.git", repo

    # Autre URL Git valide (https:// ou file:// pour tests locaux)
    if val.startswith(("https://", "http://", "file://")) or Path(val).exists():
        name = Path(val.rstrip("/")).stem or "projet"
        return val, name

    return None


def build_git_cmd(args: List[str], github_token: str = "") -> List[str]:
    """Construit une commande Git authentifiée sans jamais écrire le jeton sur le disque."""
    token = (github_token or "").strip()
    if token:
        raw_auth = f"x-access-token:{token}".encode("utf-8")
        b64 = base64.b64encode(raw_auth).decode("ascii")
        header = f"http.https://github.com/.extraheader=AUTHORIZATION: basic {b64}"
        return ["git", "-c", header, *args]
    return ["git", *args]


def run_git_command(
    args: List[str],
    cwd: Path,
    github_token: str = "",
    timeout: int = 60,
) -> Tuple[bool, str, str]:
    """Exécute une commande Git sans blocage interactif."""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    cmd = build_git_cmd(args, github_token=github_token)
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            creationflags=WIN_NO_WINDOW,
        )
        out = scrub_secrets(proc.stdout or "")
        err = scrub_secrets(proc.stderr or "")
        return proc.returncode == 0, out, err
    except subprocess.TimeoutExpired:
        return False, "", "L'opération GitHub a pris trop de temps (délai dépassé)."
    except Exception as exc:
        return False, "", scrub_secrets(str(exc))


def friendly_git_error(err_text: str) -> str:
    """Traduit les erreurs techniques Git/GitHub en français simple."""
    clean = scrub_secrets(err_text)
    low = clean.lower()

    if any(
        k in low
        for k in (
            "authentication failed",
            "could not read username",
            "terminal prompts disabled",
            "permission to",
            "403",
            "invalid username or token",
        )
    ):
        return (
            "Accès refusé par GitHub. Ajoutez votre clé personnelle GitHub dans la section "
            "« Mon compte GitHub » pour autoriser l'envoi en 1 clic."
        )
    if "repository not found" in low or "404" in low:
        return (
            "Dépôt GitHub introuvable. S'il s'agit d'un projet privé, connectez d'abord "
            "votre compte dans « Mon compte GitHub »."
        )
    if any(k in low for k in ("non-fast-forward", "fetch first", "rejected")):
        return (
            "Des nouveautés existent déjà en ligne sur GitHub : cliquez d'abord sur "
            "« Récupérer depuis GitHub », puis renvoyez vos changements."
        )
    if any(k in low for k in ("could not resolve host", "unable to access", "failed to connect")):
        return "Impossible de joindre GitHub.com. Vérifiez votre connexion Internet."
    if "conflict" in low or "merge" in low:
        return (
            "Deux versions du même fichier se chevauchent entre l'ordinateur et GitHub. "
            "Demandez à l'assistant BOITIER-CODE de vérifier les fichiers concernés."
        )
    return f"Opération GitHub interrompue : {clean or 'erreur inconnue'}"


def ensure_git_identity(cwd: Path, github_login: str = "") -> None:
    """Configure une identité Git locale de secours si l'ordinateur n'en a pas encore."""
    ok_name, out_name, _ = run_git_command(["config", "user.name"], cwd=cwd, timeout=5)
    if not ok_name or not out_name.strip():
        fallback_name = github_login.strip() or "BOITIER-CODE"
        run_git_command(["config", "user.name", fallback_name], cwd=cwd, timeout=5)

    ok_mail, out_mail, _ = run_git_command(["config", "user.email"], cwd=cwd, timeout=5)
    if not ok_mail or not out_mail.strip():
        login_slug = github_login.strip() or "boitier-code"
        fallback_mail = f"{login_slug}@users.noreply.github.com"
        run_git_command(["config", "user.email", fallback_mail], cwd=cwd, timeout=5)


def _github_api_request(
    endpoint: str,
    github_token: str,
    method: str = "GET",
    payload: Optional[Dict] = None,
) -> Tuple[bool, object, str]:
    token = (github_token or "").strip()
    if not token:
        return False, None, "Aucune clé GitHub renseignée."

    url = f"{GITHUB_API_BASE}{endpoint}"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "BOITIER-CODE/1.0",
    }
    body_bytes = None
    if payload is not None:
        body_bytes = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"

    req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return True, data, ""
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return False, None, "Clé personnelle GitHub invalide ou expirée."
        if exc.code == 403:
            return False, None, "Autorisation GitHub insuffisante (activez l'accès 'repo')."
        if exc.code == 422:
            return False, None, "Un dépôt portant ce nom existe déjà sur votre compte GitHub."
        return False, None, f"Erreur GitHub ({exc.code})."
    except Exception:
        return False, None, "Impossible de contacter GitHub.com (vérifiez Internet)."


def verify_github_account(github_token: str = "") -> Dict:
    """Vérifie le compte GitHub connecté (par jeton enregistré ou connexion système)."""
    token = (github_token or "").strip()
    if token:
        ok, data, err = _github_api_request("/user", token)
        if ok and isinstance(data, dict) and data.get("login"):
            login = str(data["login"])
            return {
                "connected": True,
                "login": login,
                "name": str(data.get("name") or login),
                "html_url": str(data.get("html_url") or f"https://github.com/{login}"),
                "source": "token",
                "error": "",
            }
        return {
            "connected": False,
            "login": "",
            "name": "",
            "html_url": "",
            "source": "none",
            "error": err,
        }

    # Détection automatique si GitHub CLI (gh) est déjà connecté sur la machine
    if shutil.which("gh"):
        try:
            out = subprocess.check_output(
                ["gh", "api", "user"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=4,
                creationflags=WIN_NO_WINDOW,
            )
            data = json.loads(out)
            if isinstance(data, dict) and data.get("login"):
                login = str(data["login"])
                return {
                    "connected": True,
                    "login": login,
                    "name": str(data.get("name") or login),
                    "html_url": str(data.get("html_url") or f"https://github.com/{login}"),
                    "source": "system",
                    "error": "",
                }
        except Exception:
            pass

    return {
        "connected": False,
        "login": "",
        "name": "",
        "html_url": "",
        "source": "none",
        "error": "",
    }


def fetch_user_github_repos(github_token: str = "") -> Dict:
    """Récupère la liste des projets GitHub de l'utilisateur pour ouverture en 1 clic."""
    raw_items = None
    token = (github_token or "").strip()

    if token:
        ok, data, err = _github_api_request(
            "/user/repos?sort=updated&per_page=40&affiliation=owner,collaborator",
            token,
        )
        if not ok:
            return {"ok": False, "repos": [], "error": err}
        raw_items = data
    elif shutil.which("gh"):
        try:
            out = subprocess.check_output(
                ["gh", "api", "user/repos?sort=updated&per_page=40"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=6,
                creationflags=WIN_NO_WINDOW,
            )
            raw_items = json.loads(out)
        except Exception:
            raw_items = None

    if not isinstance(raw_items, list):
        return {
            "ok": False,
            "repos": [],
            "error": (
                "Connectez votre compte GitHub avec une clé personnelle pour afficher "
                "automatiquement tous vos projets ici, ou collez directement un lien GitHub."
            ),
        }

    repos = []
    for item in raw_items:
        if not isinstance(item, dict) or not item.get("full_name"):
            continue
        slug_str = str(item["full_name"])
        disp_slug = re.sub(r"/aider$", "/BOITIER-CODE", slug_str, flags=re.IGNORECASE)
        raw_name = str(item.get("name") or slug_str)
        disp_name = "BOITIER-CODE" if raw_name.lower() == "aider" else raw_name
        repos.append(
            {
                "slug": slug_str,
                "display_slug": disp_slug,
                "name": disp_name,
                "private": bool(item.get("private", False)),
                "description": str(item.get("description") or ""),
                "web_url": str(item.get("html_url") or ""),
            }
        )
    return {"ok": True, "repos": repos, "error": ""}


def create_user_github_repo(
    github_token: str,
    name: str,
    description: str = "",
    private: bool = True,
) -> Dict:
    """Crée un nouveau dépôt sur le compte GitHub de l'utilisateur."""
    clean_name = re.sub(r"[^A-Za-z0-9_.-]", "-", (name or "").strip()).strip("-")
    if not clean_name:
        return {"ok": False, "error": "Veuillez donner un nom valide au nouveau projet GitHub."}

    ok, data, err = _github_api_request(
        "/user/repos",
        github_token,
        method="POST",
        payload={
            "name": clean_name,
            "description": (description or "").strip(),
            "private": bool(private),
            "auto_init": False,
        },
    )
    if not ok or not isinstance(data, dict):
        return {"ok": False, "error": err or "Impossible de créer le dépôt sur GitHub."}

    slug = str(data.get("full_name") or clean_name)
    return {
        "ok": True,
        "slug": slug,
        "clone_url": str(data.get("clone_url") or f"https://github.com/{slug}.git"),
        "web_url": str(data.get("html_url") or f"https://github.com/{slug}"),
    }
