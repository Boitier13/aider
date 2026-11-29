import argparse
import json
import mimetypes
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

from .bridge import AiderStudioBridge

STATIC_DIR = Path(__file__).parent / "static"
MAX_BODY_BYTES = 18 * 1024 * 1024

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".pdf": "application/pdf",
    ".ico": "image/x-icon",
}


class StudioHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        super().server_bind()

    def __init__(self, server_address, handler_class, bridge: AiderStudioBridge):
        super().__init__(server_address, handler_class)
        self.bridge = bridge


class StudioRequestHandler(BaseHTTPRequestHandler):
    server: StudioHTTPServer

    def log_message(self, format, *args):
        # Garde la console propre et silencieuse
        return

    def _send_json(self, payload: dict, status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _serve_static(self, filename: str) -> None:
        target = (STATIC_DIR / filename).resolve()
        if not target.is_relative_to(STATIC_DIR.resolve()) or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Fichier introuvable")
            return

        data = target.read_bytes()
        ctype = MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _serve_project_preview(self, rel_path: str) -> None:
        bridge = self.server.bridge
        clean_rel = urllib.parse.unquote(rel_path or "").lstrip("/")
        if not clean_rel:
            info = bridge.get_preview_info()
            clean_rel = info.get("default_entry") or "index.html"

        safe = bridge.resolve_safe_path(clean_rel)
        if safe and safe.is_dir():
            safe = bridge.resolve_safe_path(f"{clean_rel.rstrip('/')}/index.html")

        if not safe or not safe.is_file():
            html = (
                "<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'>"
                "<style>body{font-family:Inter,sans-serif;padding:32px;color:#475569;"
                "background:#f8fafc;line-height:1.6;}h3{color:#0f172a;margin-top:0;}</style>"
                "</head><body><h3>Aperçu prêt</h3>"
                "<p>Dès que votre projet contient un fichier <code>index.html</code> "
                "(ou que vous connectez un port d'application ci-dessus), le rendu visuel "
                "s'affiche directement dans cet espace.</p></body></html>"
            ).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(html)
            return

        data = safe.read_bytes()
        guessed, _ = mimetypes.guess_type(str(safe))
        ctype = MIME_TYPES.get(safe.suffix.lower()) or guessed or "application/octet-stream"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _proxy_local_port(self, port_str: str, subpath: str, query: str) -> None:
        if not port_str.isdigit():
            self.send_error(HTTPStatus.BAD_REQUEST, "Port invalide")
            return
        port = int(port_str)
        server_port = self.server.server_address[1]
        if port < 1024 or port > 65535 or port == server_port:
            self.send_error(HTTPStatus.BAD_REQUEST, "Port non autorisé")
            return

        qs_part = f"?{query}" if query else ""
        target_url = f"http://127.0.0.1:{port}/{subpath.lstrip('/')}{qs_part}"
        try:
            req = urllib.request.Request(target_url, headers={"User-Agent": "BOITIER-CODE/1.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = resp.read()
                ctype = resp.headers.get("Content-Type", "text/html; charset=utf-8")
                self.send_response(resp.status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
        except Exception:
            html = (
                "<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'>"
                "<style>body{font-family:Inter,sans-serif;padding:32px;color:#475569;"
                "background:#f8fafc;line-height:1.6;}h3{color:#0f172a;margin-top:0;}</style>"
                f"</head><body><h3>Aucune application active sur le port {port}</h3>"
                "<p>Démarrez votre serveur local sur ce port puis cliquez sur "
                "<strong>Actualiser</strong>.</p></body></html>"
            ).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

    def _read_json_body(self) -> Optional[dict]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0

        if length <= 0:
            return {}
        if length > MAX_BODY_BYTES:
            self._send_json(
                {"ok": False, "error": "Données envoyées trop volumineuses."},
                status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            )
            return None

        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            self._send_json(
                {"ok": False, "error": "Format de requête invalide."},
                status=HTTPStatus.BAD_REQUEST,
            )
            return None

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path in ("/", "/index.html"):
            self._serve_static("index.html")
            return

        if path == "/favicon.ico":
            self._serve_static("logo.ico")
            return

        if path.startswith("/static/"):
            rel = path[len("/static/") :]
            self._serve_static(rel)
            return

        if path.startswith("/uploads/"):
            raw_name = urllib.parse.unquote(path[len("/uploads/") :]).lstrip("/")
            uploads_dir = (self.server.bridge.root / ".boitier-code" / "uploads").resolve()
            target = (uploads_dir / raw_name).resolve()
            if not target.is_relative_to(uploads_dir) or not target.is_file():
                self.send_error(HTTPStatus.NOT_FOUND, "Pièce jointe introuvable")
                return
            data = target.read_bytes()
            ctype = MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/preview" or path.startswith("/preview/"):
            rel = path[len("/preview") :].lstrip("/")
            self._serve_project_preview(rel)
            return

        if path.startswith("/app-proxy/"):
            rest = path[len("/app-proxy/") :]
            parts = rest.split("/", 1)
            port_str = parts[0]
            subpath = parts[1] if len(parts) > 1 else ""
            self._proxy_local_port(port_str, subpath, parsed.query)
            return

        if path == "/api/state":
            self._send_json(self.server.bridge.get_state())
            return

        if path == "/api/file-content":
            qs = urllib.parse.parse_qs(parsed.query)
            rel_path = (qs.get("path") or [""])[0]
            self._send_json(self.server.bridge.read_file_preview(rel_path))
            return

        if path == "/api/github/account":
            res = self.server.bridge.get_github_account_and_repos()
            res["state"] = self.server.bridge.get_state()
            self._send_json(res)
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Page introuvable")

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        body = self._read_json_body()
        if body is None:
            return

        bridge = self.server.bridge

        if path == "/api/files/toggle":
            res = bridge.toggle_file(
                str(body.get("path", "")),
                str(body.get("status", "inactive")),
            )
            res["state"] = bridge.get_state(use_cache=True)
            self._send_json(res)
            return

        if path == "/api/mode":
            res = bridge.set_mode(str(body.get("mode", "code")))
            res["state"] = bridge.get_state(use_cache=True)
            self._send_json(res)
            return

        if path == "/api/model":
            res = bridge.set_model(str(body.get("model", "")))
            res["state"] = bridge.get_state(use_cache=True)
            self._send_json(res)
            return

        if path == "/api/settings":
            res = bridge.update_preferences(body)
            res["state"] = bridge.get_state(use_cache=True)
            self._send_json(res)
            return

        if path == "/api/test-keys":
            res = bridge.test_configured_providers()
            self._send_json(res)
            return

        if path == "/api/chat":
            res = bridge.send_chat_message(str(body.get("message", "")))
            res["state"] = bridge.get_state()
            self._send_json(res)
            return

        if path == "/api/clear":
            res = bridge.clear_chat()
            res["state"] = bridge.get_state(use_cache=True)
            self._send_json(res)
            return

        if path == "/api/web":
            res = bridge.add_web_page(str(body.get("url", "")))
            res["state"] = bridge.get_state(use_cache=True)
            self._send_json(res)
            return

        if path == "/api/image":
            res = bridge.add_image_upload(
                str(body.get("filename", "")),
                str(body.get("data_url", "")),
            )
            res["state"] = bridge.get_state(use_cache=True)
            self._send_json(res)
            return

        if path == "/api/upload":
            res = bridge.add_file_upload(
                str(body.get("filename", "")),
                str(body.get("data_url", "")),
            )
            res["state"] = bridge.get_state(use_cache=True)
            self._send_json(res)
            return

        if path == "/api/upload/remove":
            res = bridge.remove_pending_upload(str(body.get("id", "")))
            res["state"] = bridge.get_state(use_cache=True)
            self._send_json(res)
            return

        if path == "/api/check":
            res = bridge.run_verification()
            res["state"] = bridge.get_state()
            self._send_json(res)
            return

        if path == "/api/undo":
            commit_hash = body.get("commit_hash")
            res = bridge.undo_last_commit(str(commit_hash) if commit_hash else None)
            res["state"] = bridge.get_state()
            self._send_json(res)
            return

        if path == "/api/github/connect":
            res = bridge.connect_github_account(str(body.get("token", "")))
            res["state"] = bridge.get_state()
            self._send_json(res)
            return

        if path == "/api/github/save":
            res = bridge.save_local_checkpoint(str(body.get("message", "")))
            res["state"] = bridge.get_state()
            self._send_json(res)
            return

        if path == "/api/github/push":
            res = bridge.push_to_github(
                commit_message=str(body.get("message", "")),
                include_unsaved=bool(body.get("include_unsaved", True)),
            )
            res["state"] = bridge.get_state()
            self._send_json(res)
            return

        if path == "/api/github/pull":
            res = bridge.pull_from_github()
            res["state"] = bridge.get_state()
            self._send_json(res)
            return

        if path == "/api/github/clone":
            res = bridge.clone_or_open_github_repo(
                str(body.get("repo", "")),
                str(body.get("dest_parent", "")),
            )
            res["state"] = bridge.get_state()
            self._send_json(res)
            return

        if path == "/api/github/link":
            res = bridge.link_or_create_github_repo(
                name=str(body.get("name", "")),
                description=str(body.get("description", "")),
                private=bool(body.get("private", True)),
                remote_url=str(body.get("remote_url", "")),
            )
            res["state"] = bridge.get_state()
            self._send_json(res)
            return

        if path == "/api/project/open":
            res = bridge.switch_project(str(body.get("folder_path", "")))
            res["state"] = bridge.get_state()
            self._send_json(res)
            return

        if path == "/api/project/create":
            res = bridge.create_blank_project(
                str(body.get("name", "")),
                str(body.get("dest_parent", "")),
            )
            res["state"] = bridge.get_state()
            self._send_json(res)
            return

        if path == "/api/restart":
            srv = self.server
            bound_host, bound_port = srv.server_address[0], srv.server_address[1]
            root_arg = str(bridge.root)
            self._send_json({"ok": True, "restarting": True})

            def _respawn_server() -> None:
                time.sleep(0.2)
                try:
                    srv.shutdown()
                    srv.server_close()
                except Exception:
                    pass
                studio_entry = Path(__file__).resolve().parents[2] / "studio.py"
                cmd = [
                    sys.executable,
                    str(studio_entry),
                    "--host",
                    str(bound_host),
                    "--port",
                    str(bound_port),
                    "--no-browser",
                    "--root",
                    root_arg,
                ]
                child_env = dict(os.environ)
                child_env["BOITIER_RESTARTING"] = "1"
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
                try:
                    subprocess.Popen(
                        cmd,
                        cwd=str(studio_entry.parent),
                        env=child_env,
                        close_fds=True,
                        creationflags=flags,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                finally:
                    os._exit(0)

            threading.Thread(target=_respawn_server, daemon=True).start()
            return

        self._send_json(
            {"ok": False, "error": "Action inconnue."},
            status=HTTPStatus.NOT_FOUND,
        )


def _find_available_port(host: str, preferred_port: int) -> int:
    restarting = os.environ.get("BOITIER_RESTARTING") == "1"
    attempts = 16 if restarting else 1
    for idx in range(attempts):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                except OSError:
                    pass
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, preferred_port))
                return preferred_port
            except OSError:
                if idx + 1 < attempts:
                    time.sleep(0.2)
                    continue
                sock.bind((host, 0))
                return sock.getsockname()[1]
    return preferred_port


def find_desktop_app_browser() -> Optional[str]:
    """Détecte Edge, Chrome ou Brave pour ouvrir BOITIER-CODE en fenêtre logicielle dédiée."""
    candidates = []
    if os.name == "nt":
        env_roots = [
            os.environ.get("ProgramFiles(x86)", ""),
            os.environ.get("ProgramFiles", ""),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        rel_binaries = (
            r"Microsoft\Edge\Application\msedge.exe",
            r"Google\Chrome\Application\chrome.exe",
            r"BraveSoftware\Brave-Browser\Application\brave.exe",
        )
        for root_dir in env_roots:
            if not root_dir:
                continue
            for rel in rel_binaries:
                exe_path = Path(root_dir) / rel
                if exe_path.is_file():
                    candidates.append(str(exe_path))

    for cmd_name in (
        "msedge",
        "microsoft-edge",
        "chrome",
        "google-chrome",
        "chromium",
        "chromium-browser",
        "brave",
        "brave-browser",
    ):
        found = shutil.which(cmd_name)
        if found:
            candidates.append(found)

    return candidates[0] if candidates else None


def open_studio_ui(url: str, app_mode: bool = True) -> str:
    """Ouvre l'interface en mode fenêtre dédiée (sans barre d'adresse), sinon dans le navigateur."""
    if app_mode:
        browser_exe = find_desktop_app_browser()
        if browser_exe:
            try:
                subprocess.Popen(
                    [browser_exe, f"--app={url}", "--window-size=1360,860"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return "app"
            except Exception:
                pass
    webbrowser.open(url)
    return "browser"


def _is_studio_already_running(host: str, port: int) -> bool:
    """Vérifie si une instance locale de BOITIER-CODE écoute déjà sur ce port."""
    if port <= 0:
        return False
    check_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    try:
        req = urllib.request.Request(
            f"http://{check_host}:{port}/api/state",
            headers={"Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=0.8) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8"))
            return isinstance(data, dict) and "providers" in data and "project_name" in data
    except Exception:
        return False


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    root: Optional[str] = None,
    settings_path: Optional[Path] = None,
) -> StudioHTTPServer:
    bridge = AiderStudioBridge(root=root, settings_path=settings_path)
    actual_port = _find_available_port(host, port) if port != 0 else 0
    return StudioHTTPServer((host, actual_port), StudioRequestHandler, bridge)


def _ensure_gui_streams_and_install_marker() -> None:
    """Protège sys.stdout/stderr sous pythonw.exe et mémorise le dossier d'installation."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        cfg_dir = Path.home() / ".boitier-code"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        install_root = Path(__file__).resolve().parents[2]
        (cfg_dir / "install_dir.txt").write_text(str(install_root), encoding="utf-8")
    except Exception:
        pass


def launch_studio(
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
    root: Optional[str] = None,
    app_mode: bool = True,
) -> int:
    _ensure_gui_streams_and_install_marker()

    display_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    if open_browser and _is_studio_already_running(host, port):
        existing_url = f"http://{display_host}:{port}"
        open_studio_ui(existing_url, app_mode=app_mode)
        return 0

    server = create_server(host=host, port=port, root=root)
    bound_port = server.server_address[1]
    url = f"http://{display_host}:{bound_port}"

    print("=" * 60)
    print("  BOITIER-CODE est démarré.")
    print(f"  Projet actif  : {server.bridge._display_project_name()}")
    print(f"  Adresse locale: {url}")
    print("  Appuyez sur Ctrl+C pour arrêter l'application.")
    print("=" * 60, flush=True)

    if open_browser:
        threading.Timer(0.4, lambda: open_studio_ui(url, app_mode=app_mode)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt de BOITIER-CODE. À bientôt !")
    finally:
        server.server_close()
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Lance l'application française BOITIER-CODE."
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Adresse d'écoute du serveur (défaut: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port du serveur local (défaut: 8765)",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Ne pas ouvrir automatiquement la fenêtre de l'application",
    )
    parser.add_argument(
        "--browser-tab",
        action="store_true",
        help="Ouvrir dans un onglet classique du navigateur au lieu de la fenêtre dédiée",
    )
    parser.add_argument(
        "--root",
        default=None,
        help="Dossier du projet à ouvrir (défaut: dossier actuel)",
    )
    args = parser.parse_args(argv)
    return launch_studio(
        host=args.host,
        port=args.port,
        open_browser=not args.no_browser,
        root=args.root,
        app_mode=not args.browser_tab,
    )


if __name__ == "__main__":
    sys.exit(main())
