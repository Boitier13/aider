import json
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from aider.studio.bridge import AiderStudioBridge, parse_unified_diff
from aider.studio.github_sync import (
    normalize_github_clone_target,
    parse_github_remote,
    scrub_secrets,
)
from aider.studio.server import (
    _is_studio_already_running,
    create_server,
    open_studio_ui,
)


class TestAiderStudio(unittest.TestCase):
    def setUp(self):
        self.repo_root = str(Path(__file__).resolve().parents[2])
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.settings_file = Path(self.tmp_dir.name) / "studio-settings.json"
        self.server = create_server(
            host="127.0.0.1",
            port=0,
            root=self.repo_root,
            settings_path=self.settings_file,
        )
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.tmp_dir.cleanup()

    def _get_json(self, path: str) -> dict:
        with urllib.request.urlopen(self.base_url + path, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def _post_json(self, path: str, payload: dict) -> dict:
        raw = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + path,
            data=raw,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def test_index_html_contains_themes_fonts_and_branding(self):
        with urllib.request.urlopen(self.base_url + "/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
        self.assertIn("BOITIER-CODE", html)
        self.assertIn("/static/logo.png", html)
        self.assertIn("/static/favicon.png", html)
        self.assertIn('data-theme="vscode-dark"', html)
        self.assertIn('data-font="vscode"', html)
        self.assertIn("family=Inter", html)
        self.assertIn('value="vscode-light"', html)
        self.assertIn('value="vscode-dark"', html)
        self.assertIn('value="vscode"', html)
        self.assertIn('value="georgia"', html)
        self.assertIn('value="sans"', html)
        self.assertIn('value="serif"', html)
        self.assertIn("Construire / Modifier", html)
        self.assertIn("Discuter / Question", html)
        self.assertNotIn('data-mode="architect"', html)
        self.assertIn('id="modalThemeSelect"', html)
        self.assertIn('id="modalFontSelect"', html)
        self.assertIn('class="activity-bar"', html)
        self.assertIn('class="statusbar"', html)
        self.assertIn('id="devBtnDesktop"', html)
        self.assertIn('id="devBtnAndroid"', html)
        self.assertIn('id="devBtnIphone"', html)
        self.assertNotIn('id="costValue"', html)
        self.assertNotIn('id="fontSelect"', html)
        self.assertNotIn('id="themeBtn"', html)

        with urllib.request.urlopen(self.base_url + "/static/logo.png", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Content-Type"), "image/png")
            logo_bytes = resp.read()
            self.assertTrue(logo_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

        with urllib.request.urlopen(self.base_url + "/static/styles.css", timeout=5) as resp:
            css = resp.read().decode("utf-8")
        self.assertIn(':root[data-theme="light"]', css)
        self.assertIn(':root[data-theme="dark"]', css)
        self.assertIn(':root[data-theme="vscode-light"]', css)
        self.assertIn(':root[data-theme="vscode-dark"]', css)
        self.assertIn('"Inter"', css)
        self.assertIn("Georgia", css)

    def test_state_and_file_toggle(self):
        state = self._get_json("/api/state")
        self.assertTrue(state["is_git_repo"])
        self.assertGreater(len(state["files"]), 10)
        self.assertEqual(state["mode"], "code")
        self.assertEqual(state["theme"], "vscode-dark")
        self.assertEqual(state["font"], "vscode")

        res = self._post_json(
            "/api/files/toggle",
            {"path": "README.md", "status": "editable"},
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["state"]["editable_count"], 1)

        res2 = self._post_json(
            "/api/files/toggle",
            {"path": "README.md", "status": "inactive"},
        )
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["state"]["editable_count"], 0)

    def test_mode_theme_and_font_preferences(self):
        res_mode = self._post_json("/api/mode", {"mode": "ask"})
        self.assertTrue(res_mode["ok"])
        self.assertEqual(res_mode["state"]["mode"], "ask")
        self.assertEqual(self.server.bridge._choose_edit_format("Bonjour"), "ask")

        res_code = self._post_json("/api/mode", {"mode": "code"})
        self.assertEqual(res_code["state"]["mode"], "code")
        self.assertIsNone(self.server.bridge._choose_edit_format("Change la couleur"))
        self.assertEqual(
            self.server.bridge._choose_edit_format("Construis une application complète"),
            "architect",
        )

        res_pref = self._post_json(
            "/api/settings",
            {"theme": "vscode-dark", "font": "vscode", "deep_planning": "always"},
        )
        self.assertTrue(res_pref["ok"])
        self.assertEqual(res_pref["state"]["theme"], "vscode-dark")
        self.assertEqual(res_pref["state"]["font"], "vscode")
        self.assertEqual(res_pref["state"]["deep_planning"], "always")
        self.assertEqual(self.server.bridge._choose_edit_format("Petit test"), "architect")

        res_vsc_light = self._post_json(
            "/api/settings",
            {"theme": "vscode-light", "font": "inter"},
        )
        self.assertEqual(res_vsc_light["state"]["theme"], "vscode-light")
        self.assertEqual(res_vsc_light["state"]["font"], "inter")

        res_default = self._post_json(
            "/api/settings",
            {"theme": "light", "font": "georgia"},
        )
        self.assertEqual(res_default["state"]["theme"], "light")
        self.assertEqual(res_default["state"]["font"], "georgia")

    def test_path_traversal_blocked(self):
        bridge = AiderStudioBridge(root=self.repo_root, settings_path=self.settings_file)
        self.assertIsNone(bridge.resolve_safe_path("../../etc/passwd"))
        self.assertIsNone(bridge.resolve_safe_path("/etc/passwd"))
        self.assertIsNone(bridge.resolve_safe_path(".git/config"))
        self.assertIsNone(bridge.resolve_safe_path(".env"))

    def test_github_remote_parsing_and_sync_workflow(self):
        with urllib.request.urlopen(self.base_url + "/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
        self.assertIn("githubModal", html)
        self.assertIn("githubTopBtn", html)

        info_https = parse_github_remote("https://tok123@github.com/Boitier13/aider.git")
        self.assertTrue(info_https["is_github"])
        self.assertEqual(info_https["slug"], "Boitier13/aider")
        self.assertEqual(info_https["web_url"], "https://github.com/Boitier13/aider")

        info_ssh = parse_github_remote("git@github.com:Boitier13/mon-site.git")
        self.assertEqual(info_ssh["slug"], "Boitier13/mon-site")

        clone_target = normalize_github_clone_target(
            "https://github.com/Boitier13/mon-site/tree/main"
        )
        self.assertEqual(
            clone_target,
            ("https://github.com/Boitier13/mon-site.git", "mon-site"),
        )
        self.assertNotIn("ghp_secret999", scrub_secrets("Erreur ghp_secret999 test"))

        # Test complet sauvegarde + push + clone + pull sur dépôts temporaires isolés
        work_base = Path(self.tmp_dir.name)
        bare_remote = work_base / "remote.git"
        local_proj = work_base / "mon_projet"
        clones_dir = work_base / "mes_clones"
        local_proj.mkdir()
        subprocess.check_call(
            ["git", "init", "--bare", "-b", "main", str(bare_remote)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.check_call(
            ["git", "init", "-b", "main"],
            cwd=str(local_proj),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.check_call(
            ["git", "remote", "add", "origin", str(bare_remote)],
            cwd=str(local_proj),
        )
        (local_proj / "bonjour.py").write_text("x = 1\n", encoding="utf-8")

        iso_bridge = AiderStudioBridge(
            root=str(local_proj),
            settings_path=work_base / "iso-settings.json",
        )
        push_res = iso_bridge.push_to_github(commit_message="Première version")
        self.assertTrue(push_res["ok"])
        self.assertEqual(iso_bridge.get_github_summary()["unsaved_files"], 0)

        clone_res = iso_bridge.clone_or_open_github_repo(
            str(bare_remote),
            dest_parent=str(clones_dir),
        )
        self.assertTrue(clone_res["ok"])
        self.assertTrue((clones_dir / "remote" / "bonjour.py").exists())

        # Ajoute une modification depuis local_proj puis vérifie pull depuis le clone
        iso_bridge.switch_project(str(local_proj))
        (local_proj / "bonjour.py").write_text("x = 2\n", encoding="utf-8")
        self.assertTrue(iso_bridge.push_to_github(commit_message="Seconde version")["ok"])

        iso_bridge.switch_project(str(clones_dir / "remote"))
        pull_res = iso_bridge.pull_from_github()
        self.assertTrue(pull_res["ok"])
        self.assertEqual(
            (clones_dir / "remote" / "bonjour.py").read_text(encoding="utf-8"),
            "x = 2\n",
        )

    def test_six_providers_present_and_auto_selected(self):
        with urllib.request.urlopen(self.base_url + "/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
        for input_id in (
            "keyGroq",
            "keyGemini",
            "keyModelscope",
            "keyCloudflare",
            "keyCloudflareAccountId",
            "keyOpenrouter",
            "keyNvidia",
            "keyMistral",
            "keyCodestral",
        ):
            self.assertIn(input_id, html)

        state = self._get_json("/api/state")
        provider_keys = set(state["providers"].keys())
        for expected in (
            "groq",
            "gemini",
            "modelscope",
            "cloudflare",
            "openrouter",
            "nvidia",
            "mistral",
            "codestral",
        ):
            self.assertIn(expected, provider_keys)

        model_ids = {m["id"] for m in state["available_models"]}
        self.assertIn("mistral/devstral-latest", model_ids)
        self.assertIn("mistral/codestral-latest", model_ids)
        self.assertIn("codestral/codestral-latest", model_ids)

        # Saving a Mistral Experiment key auto-selects a Mistral model
        res_m = self._post_json(
            "/api/settings",
            {"api_keys": {"mistral": "mistral-exp-key-9876"}},
        )
        try:
            self.assertTrue(res_m["ok"])
            self.assertTrue(res_m["state"]["providers"]["mistral"]["configured"])
            self.assertTrue(res_m["state"]["model"].startswith("mistral/"))
        finally:
            self._post_json("/api/settings", {"api_keys": {"mistral": ""}})

        # Saving an NVIDIA key auto-selects an NVIDIA model if current model has no key
        res = self._post_json(
            "/api/settings",
            {"api_keys": {"nvidia": "nvapi-test-123456"}},
        )
        try:
            self.assertTrue(res["ok"])
            self.assertTrue(res["state"]["providers"]["nvidia"]["configured"])
            self.assertEqual(res["state"]["providers"]["nvidia"]["masked"], "••••••••3456")
            self.assertTrue(res["state"]["model"].startswith("nvidia_nim/"))
        finally:
            self._post_json("/api/settings", {"api_keys": {"nvidia": ""}})

    def test_no_emojis_no_aider_mentions_and_live_preview(self):
        import re

        emoji_re = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
        for asset in ("/", "/static/styles.css", "/static/app.js"):
            with urllib.request.urlopen(self.base_url + asset, timeout=5) as resp:
                text = resp.read().decode("utf-8")
            self.assertEqual(emoji_re.findall(text), [], f"Emoji found in {asset}")
            self.assertNotIn("aider", text.lower(), f"Word 'aider' found in {asset}")

        # Vérifie l'aperçu en direct (/preview/) sur un projet web temporaire
        web_proj = Path(self.tmp_dir.name) / "site_demo"
        web_proj.mkdir()
        (web_proj / "index.html").write_text(
            "<h1>Bonjour depuis mon application</h1>",
            encoding="utf-8",
        )
        res = self._post_json("/api/project/open", {"folder_path": str(web_proj)})
        self.assertTrue(res["ok"])
        self.assertEqual(res["state"]["preview"]["default_entry"], "index.html")

        with urllib.request.urlopen(self.base_url + "/preview/", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            preview_html = resp.read().decode("utf-8")
        self.assertIn("Bonjour depuis mon application", preview_html)

    def test_create_blank_project_and_auto_fallback_candidates(self):
        dest_parent = Path(self.tmp_dir.name) / "nouveaux_projets"
        res = self._post_json(
            "/api/project/create",
            {"name": "mon-site-vitrine", "dest_parent": str(dest_parent)},
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["state"]["project_name"], "mon-site-vitrine")
        self.assertTrue(res["state"]["is_git_repo"])
        self.assertEqual(res["state"]["editable_count"], 2)
        self.assertEqual(res["state"]["preview"]["default_entry"], "index.html")

        with urllib.request.urlopen(self.base_url + "/preview/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
        self.assertIn("Bienvenue sur mon-site-vitrine", html)

        # Configure deux services d'IA et vérifie la liste de relais automatique
        res_keys = self._post_json(
            "/api/settings",
            {
                "auto_fallback": True,
                "api_keys": {
                    "groq": "gsk_test_1111",
                    "gemini": "AIza_test_2222",
                },
            },
        )
        try:
            self.assertTrue(res_keys["ok"])
            self.assertTrue(res_keys["state"]["auto_fallback"])
            fallbacks = self.server.bridge._get_fallback_models("groq/llama-3.3-70b-versatile")
            providers = [m["provider"] for m in fallbacks]
            self.assertIn("gemini", providers)
            self.assertNotIn("groq", providers)
        finally:
            self._post_json("/api/settings", {"api_keys": {"groq": "", "gemini": ""}})

    def test_unified_diff_parser(self):
        sample = (
            "diff --git a/demo.py b/demo.py\n"
            "index 1111111..2222222 100644\n"
            "--- a/demo.py\n"
            "+++ b/demo.py\n"
            "@@ -1,2 +1,2 @@\n"
            "-ancien = 1\n"
            "+nouveau = 2\n"
            " stable = True\n"
        )
        parsed = parse_unified_diff(sample)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["file"], "demo.py")
        self.assertEqual(parsed[0]["added"], 1)
        self.assertEqual(parsed[0]["removed"], 1)

    def test_standalone_app_window_and_manifest(self):
        from unittest import mock

        with urllib.request.urlopen(self.base_url + "/static/manifest.json", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            manifest = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(manifest["name"], "BOITIER-CODE")
        self.assertEqual(manifest["display"], "standalone")
        self.assertNotIn("aider", json.dumps(manifest).lower())

        for icon_path in ("/static/logo.ico", "/favicon.ico"):
            with urllib.request.urlopen(self.base_url + icon_path, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Content-Type"), "image/x-icon")
                ico_bytes = resp.read()
                self.assertEqual(ico_bytes[:4], b"\x00\x00\x01\x00")

        self.assertTrue(_is_studio_already_running("127.0.0.1", self.port))

        with mock.patch(
            "aider.studio.server.find_desktop_app_browser",
            return_value="/fake/msedge.exe",
        ), mock.patch("aider.studio.server.subprocess.Popen") as popen_mock:
            mode = open_studio_ui("http://127.0.0.1:8765", app_mode=True)
            self.assertEqual(mode, "app")
            called_cmd = popen_mock.call_args[0][0]
            self.assertEqual(called_cmd[0], "/fake/msedge.exe")
            self.assertIn("--app=http://127.0.0.1:8765", called_cmd)

        with mock.patch(
            "aider.studio.server.find_desktop_app_browser",
            return_value=None,
        ), mock.patch("aider.studio.server.webbrowser.open") as wb_mock:
            mode_fb = open_studio_ui("http://127.0.0.1:8765", app_mode=True)
            self.assertEqual(mode_fb, "browser")
            wb_mock.assert_called_once_with("http://127.0.0.1:8765")

    def test_windows_exe_launcher_binary_and_sources(self):
        import struct

        repo_root = Path(__file__).resolve().parents[2]
        exe_path = repo_root / "BOITIER-CODE.exe"
        self.assertTrue(exe_path.is_file())

        data = exe_path.read_bytes()
        self.assertGreater(len(data), 50_000)
        self.assertLess(len(data), 1_000_000)
        self.assertEqual(data[:2], b"MZ")

        pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
        self.assertEqual(data[pe_offset : pe_offset + 4], b"PE\x00\x00")

        machine = struct.unpack_from("<H", data, pe_offset + 4)[0]
        self.assertEqual(machine, 0x8664)  # AMD64 / Windows 64-bit

        opt_offset = pe_offset + 24
        pe_magic = struct.unpack_from("<H", data, opt_offset)[0]
        self.assertEqual(pe_magic, 0x20B)  # PE32+
        subsystem = struct.unpack_from("<H", data, opt_offset + 68)[0]
        self.assertEqual(subsystem, 2)  # IMAGE_SUBSYSTEM_WINDOWS_GUI (zéro fenêtre noire)

        # Vérifie que l'icône PNG haute résolution est bien intégrée dans les ressources .rsrc
        self.assertIn(b"\x89PNG\r\n\x1a\n", data)
        self.assertIn("setup_deps.py".encode("utf-16-le"), data)
        self.assertNotIn("cmd.exe /c".encode("utf-16-le"), data)

        # Vérifie la prise en charge des archives .zip sans dossier .git
        pyproject_txt = (repo_root / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("fallback_version", pyproject_txt)

        # Vérifie le module setup_deps avec un chemin contenant accents et espaces (sans .git)
        import io
        from contextlib import redirect_stdout
        from unittest import mock

        from aider.studio import setup_deps

        zip_dir = Path(self.tmp_dir.name) / "Téléchargements" / "Compressed" / "aider-main"
        zip_dir.mkdir(parents=True, exist_ok=True)
        (zip_dir / "requirements.txt").write_text("packaging>=21.0\n", encoding="utf-8")

        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            res = mock.MagicMock()
            # Simule un 1er essai refusé en écriture système puis réussite avec --user
            res.returncode = 1 if len(calls) == 2 else 0
            return res

        with mock.patch(
            "aider.studio.setup_deps.subprocess.run", side_effect=fake_run
        ), redirect_stdout(io.StringIO()):
            rc = setup_deps.install_dependencies(zip_dir)
        self.assertEqual(rc, 0)
        pip_cmds = [c for c in calls if "install" in c]
        self.assertEqual(len(pip_cmds), 2)
        self.assertIn("--prefer-binary", pip_cmds[0])
        self.assertIn("-r", pip_cmds[0])
        self.assertNotIn("-e", pip_cmds[0])
        self.assertIn("--user", pip_cmds[1])

        # Vérifie que les sources C/RC et les fichiers .bat de sécurité sont bien conservés à côté
        self.assertTrue((repo_root / "aider/studio/launcher/boitier_launcher.c").is_file())
        self.assertTrue((repo_root / "aider/studio/launcher/boitier_launcher.rc").is_file())
        self.assertTrue((repo_root / "aider/studio/setup_deps.py").is_file())
        self.assertTrue((repo_root / "Lancer_BOITIER-CODE.bat").is_file())
        self.assertTrue((repo_root / "Lancer_BOITIER-CODE_Navigateur.bat").is_file())
        self.assertTrue((repo_root / "Creer_Raccourci_Bureau.bat").is_file())

    def test_boitier_code_ai_context_and_zip_github_relink(self):
        from unittest import mock

        # 1. Conscience directe de BOITIER-CODE dans les consignes envoyées à l'IA
        ctx = self.server.bridge._build_boitier_system_context()
        self.assertIn("connecté en direct à BOITIER-CODE", ctx)
        self.assertIn("AUTO-ÉVOLUTION DE BOITIER-CODE", ctx)
        self.assertIn("aider/studio/static/index.html", ctx)

        # 2. Sélection automatique d'un fichier nommé explicitement en mode Construire
        self.server.bridge.mode = "code"
        self.server.bridge.editable_files.clear()
        self.server.bridge._auto_select_mentioned_files(
            "Peux-tu améliorer le texte dans GUIDE_BOITIER-CODE.md ?"
        )
        self.assertIn("GUIDE_BOITIER-CODE.md", self.server.bridge.editable_files)

        # En mode Discuter / Question, aucun fichier ne devient modifiable (lecture seule)
        self.server.bridge.mode = "ask"
        self.server.bridge.editable_files.clear()
        self.server.bridge.readonly_files.clear()
        self.server.bridge._auto_select_mentioned_files("Regarde GUIDE_BOITIER-CODE.md")
        self.assertEqual(len(self.server.bridge.editable_files), 0)
        self.assertIn("GUIDE_BOITIER-CODE.md", self.server.bridge.readonly_files)
        self.server.bridge.readonly_files.clear()
        self.server.bridge.mode = "code"

        # 3. Simulation d'un dossier décompressé depuis main.zip (sans .git au départ)
        work = Path(self.tmp_dir.name) / "sim_zip"
        bare_origin = work / "origin_boitier.git"
        seed_repo = work / "seed"
        unzipped = work / "aider-main"
        seed_repo.mkdir(parents=True)
        unzipped.mkdir(parents=True)

        subprocess.check_call(
            ["git", "init", "--bare", "-b", "main", str(bare_origin)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.check_call(
            ["git", "init", "-b", "main"],
            cwd=str(seed_repo),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        (seed_repo / "studio.py").write_text("# v2\n", encoding="utf-8")
        (seed_repo / "aider" / "studio").mkdir(parents=True)
        (seed_repo / "aider" / "studio" / "bridge.py").write_text("# bridge v2\n", encoding="utf-8")
        subprocess.check_call(["git", "add", "-A"], cwd=str(seed_repo))
        subprocess.check_call(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=t@e.com",
                "commit",
                "-m",
                "Version distante v2",
            ],
            cwd=str(seed_repo),
            stdout=subprocess.DEVNULL,
        )
        subprocess.check_call(
            ["git", "remote", "add", "origin", str(bare_origin)], cwd=str(seed_repo)
        )
        subprocess.check_call(
            ["git", "push", "-u", "origin", "main"],
            cwd=str(seed_repo),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        # Dossier décompressé sans .git avec une ancienne version v1
        (unzipped / "studio.py").write_text("# v1\n", encoding="utf-8")
        (unzipped / "aider" / "studio").mkdir(parents=True)
        (unzipped / "aider" / "studio" / "bridge.py").write_text("# bridge v1\n", encoding="utf-8")

        with mock.patch("aider.studio.bridge.DEFAULT_APP_GITHUB_URL", str(bare_origin)):
            zip_bridge = AiderStudioBridge(
                root=str(unzipped),
                settings_path=work / "zip-settings.json",
            )
            self.assertEqual(zip_bridge._display_project_name(), "BOITIER-CODE")
            self.assertTrue(zip_bridge.is_git_repo())
            self.assertEqual(zip_bridge.get_current_branch(), "main")
            pull_res = zip_bridge.pull_from_github()
            self.assertTrue(pull_res["ok"])
            self.assertEqual((unzipped / "studio.py").read_text(encoding="utf-8"), "# v2\n")

    def test_universal_file_upload_thumbnails_and_auto_vision(self):
        import base64
        import io
        import struct
        import urllib.request
        import zipfile
        import zlib

        work = Path(self.tmp_dir.name) / "upload_proj"
        work.mkdir(parents=True, exist_ok=True)
        (work / "index.html").write_text("<h1>Test</h1>\n", encoding="utf-8")

        up_srv = create_server(
            host="127.0.0.1",
            port=0,
            root=str(work),
            settings_path=work / "up-settings.json",
        )
        up_bridge = up_srv.bridge
        up_port = up_srv.server_address[1]
        import threading

        th = threading.Thread(target=up_srv.serve_forever, daemon=True)
        th.start()
        try:
            base_url = f"http://127.0.0.1:{up_port}"

            # 1. Création d'un vrai PNG 2x1 pixels en mémoire
            def png_chunk(ctype: bytes, data: bytes) -> bytes:
                crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
                return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

            ihdr = struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0)
            idat = zlib.compress(b"\x00\xff\x00\x00\x00\x00\xff")
            png_bytes = (
                b"\x89PNG\r\n\x1a\n"
                + png_chunk(b"IHDR", ihdr)
                + png_chunk(b"IDAT", idat)
                + png_chunk(b"IEND", b"")
            )
            png_b64 = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")

            req = urllib.request.Request(
                f"{base_url}/api/upload",
                data=json.dumps({"filename": "mon logo.png", "data_url": png_b64}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                up_json = json.loads(resp.read().decode("utf-8"))

            self.assertTrue(up_json["ok"])
            att = up_json["attachment"]
            self.assertEqual(att["kind"], "image")
            self.assertEqual(att["dimensions"], "2 × 1 px")
            self.assertEqual(len(up_json["state"]["pending_uploads"]), 1)

            # Vérifie que la miniature /uploads/<fichier> est bien servie par le serveur HTTP
            with urllib.request.urlopen(f"{base_url}{att['url']}", timeout=5) as img_resp:
                self.assertEqual(img_resp.status, 200)
                self.assertEqual(img_resp.headers.get("Content-Type"), "image/png")
                self.assertEqual(img_resp.read(), png_bytes)

            # Vérifie l'aperçu visuel d'une image dans l'onglet Fichier
            prev_img = up_bridge.read_file_preview(att["rel_path"])
            self.assertTrue(prev_img["ok"])
            self.assertTrue(prev_img["is_image"])
            self.assertEqual(prev_img["dimensions"], "2 × 1 px")
            self.assertTrue(prev_img["image_url"].startswith("/preview/"))

            # Retrait d'une pièce jointe en attente avant envoi
            rm_res = up_bridge.remove_pending_upload(att["id"])
            self.assertTrue(rm_res["ok"])
            self.assertEqual(len(up_bridge.pending_uploads), 0)

            # 2. Lecture d'un vrai document Word (.docx) sans bibliothèque externe
            docx_buf = io.BytesIO()
            with zipfile.ZipFile(docx_buf, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "word/document.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:document xmlns:w="'
                    'http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    "<w:body><w:p><w:r><w:t>Cahier des charges BOITIER-CODE</w:t></w:r></w:p>"
                    "<w:p><w:r><w:t>Page accueil moderne</w:t></w:r></w:p></w:body></w:document>",
                )
            docx_b64 = "data:application/octet-stream;base64," + base64.b64encode(
                docx_buf.getvalue()
            ).decode("ascii")
            docx_res = up_bridge.add_file_upload("cahier.docx", docx_b64)
            self.assertTrue(docx_res["ok"])
            self.assertTrue(docx_res["attachment"]["has_text"])
            sidecar_rel = docx_res["attachment"]["text_rel_path"]
            self.assertIn(sidecar_rel, up_bridge.readonly_files)
            sidecar_txt = (work / sidecar_rel).read_text(encoding="utf-8")
            self.assertIn("Cahier des charges BOITIER-CODE", sidecar_txt)
            self.assertIn("Page accueil moderne", sidecar_txt)

            # 3. Yeux automatiques (Auto-Vision) selon le service configuré
            import os
            from unittest import mock

            self.assertTrue(up_bridge._is_vision_model("groq/qwen/qwen3.8-27b"))
            self.assertTrue(up_bridge._is_vision_model("mistral/pixtral-12b-2409"))
            self.assertFalse(up_bridge._is_vision_model("groq/openai/gpt-oss-120b"))

            with mock.patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_key"}, clear=False):
                up_bridge.settings["api_keys"] = {"groq": "gsk_test_key"}
                up_bridge.model_name = "groq/openai/gpt-oss-120b"
                picked_groq = up_bridge._pick_vision_model_for_turn()
                self.assertIsNotNone(picked_groq)
                self.assertEqual(picked_groq["id"], "groq/qwen/qwen3.8-27b")

            with mock.patch.dict(os.environ, {"MISTRAL_API_KEY": "mistral_test_key"}, clear=False):
                up_bridge.settings["api_keys"] = {"mistral": "mistral_test_key"}
                up_bridge.model_name = "mistral/devstral-small-latest"
                picked_mistral = up_bridge._pick_vision_model_for_turn()
                self.assertIsNotNone(picked_mistral)
                self.assertEqual(picked_mistral["id"], "mistral/pixtral-12b-2409")
        finally:
            up_srv.shutdown()
            up_srv.server_close()

    def test_pure_python_pagerank_numpy_guard_and_vision_fallbacks(self):
        import importlib.util
        import os
        import sys
        from unittest import mock

        from aider.studio.bridge import _pure_python_pagerank

        # 1. Vérifie le blocage propre de NumPy/SciPy via PathFinder (sans polluer sys.modules)
        self.assertNotIn("numpy", sys.modules)
        self.assertIsNone(importlib.util.find_spec("numpy"))
        with self.assertRaises(ImportError):
            __import__("numpy")

        # 2. Vérifie le calcul PageRank 100 % Python pur sur un multi-graphe orienté
        class FakeMultiGraph:
            def __init__(self):
                self.nodes = ["index.html", "style.css", "app.js"]
                self._edges = [
                    ("index.html", "app.js", {"weight": 3.0}),
                    ("index.html", "app.js", {"weight": 2.0}),
                    ("app.js", "style.css", {"weight": 1.0}),
                ]

            def out_edges(self, u, data=False):
                return [(s, d, dt) for (s, d, dt) in self._edges if s == u]

        scores = _pure_python_pagerank(
            FakeMultiGraph(),
            personalization={"index.html": 50.0, "style.css": 25.0, "app.js": 25.0},
        )
        self.assertAlmostEqual(sum(scores.values()), 1.0, places=5)
        self.assertGreater(scores["style.css"], scores["index.html"])

        # 3. Vérifie le relais automatique filtré sur les modèles Vision
        with mock.patch.dict(
            os.environ,
            {
                "MODELSCOPE_API_KEY": "ms_test",
                "GROQ_API_KEY": "gsk_test",
                "MISTRAL_API_KEY": "mis_test",
            },
            clear=False,
        ):
            vision_fb = self.server.bridge._get_fallback_models(
                "modelscope/Qwen/Qwen2.5-VL-72B-Instruct",
                require_vision=True,
            )
            fb_ids = [m["id"] for m in vision_fb]
            self.assertIn("groq/qwen/qwen3.8-27b", fb_ids)
            self.assertIn("mistral/pixtral-12b-2409", fb_ids)
            self.assertNotIn("groq/openai/gpt-oss-120b", fb_ids)

        # 4. Vérifie la protection anti-remplissage automatique Edge sur #fileSearch et les clés API
        with urllib.request.urlopen(self.base_url + "/", timeout=5) as resp:
            html_txt = resp.read().decode("utf-8")
        self.assertIn('id="fileSearch"', html_txt)
        self.assertIn('name="boitier_explorer_filter"', html_txt)
        self.assertNotIn('type="password"', html_txt)
        self.assertIn('class="secret-key-input"', html_txt)
        self.assertIn("onpointerdown", html_txt)

    def test_edge_autofill_cleanup_fast_mode_and_key_tester(self):
        import sys
        from unittest import mock

        # 1. Simule une pollution par le gestionnaire de mots de passe Edge :
        # la clé Cloudflare a été recopiée par erreur dans Groq, Gemini et Mistral
        cf_token = "cf_secret_token_9988776655"
        cf_acc = "abcdef1234567890abcdef1234567890"
        try:
            res = self._post_json(
                "/api/settings",
                {
                    "api_keys": {
                        "cloudflare": cf_token,
                        "cloudflare_account_id": cf_acc,
                        "groq": cf_token,
                        "gemini": cf_token,
                        "mistral": cf_acc,
                    }
                },
            )
            self.assertTrue(res["ok"])
            provs = res["state"]["providers"]
            self.assertTrue(provs["cloudflare"]["configured"])
            self.assertTrue(provs["cloudflare_account_id"]["configured"])
            # Les doublons pollués doivent avoir été nettoyés automatiquement
            self.assertFalse(provs["groq"]["configured"])
            self.assertFalse(provs["gemini"]["configured"])
            self.assertFalse(provs["mistral"]["configured"])

            # 2. Vérifie aussi le nettoyage d'un jeton GitHub (ghp_) et la migration d'ancien modèle
            res_gh = self._post_json(
                "/api/settings",
                {"api_keys": {"openrouter": "ghp_accidental_github_token_1234"}},
            )
            self.assertFalse(res_gh["state"]["providers"]["openrouter"]["configured"])
            mig = self._post_json("/api/model", {"model": "groq/llama-3.3-70b-versatile"})
            self.assertEqual(mig["state"]["model"], "groq/openai/gpt-oss-120b")
            self.assertTrue(bool(mig["state"].get("boot_id")))

            # 2b. Vérifie l'avertissement non destructif sur le format d'une clé
            res_warn = self._post_json(
                "/api/settings",
                {"api_keys": {"groq": "wrong_prefix_key_123456"}},
            )
            self.assertTrue(res_warn["ok"])
            self.assertIn("gsk_", res_warn["state"]["providers"]["groq"]["warning"])

            # 3. Vérifie que le basculement vers Discuter / Question incrémente state_seq
            s1 = self._post_json("/api/mode", {"mode": "ask"})
            self.assertTrue(s1["ok"])
            self.assertEqual(s1["state"]["mode"], "ask")
            seq1 = s1["state"]["state_seq"]
            s2 = self._post_json("/api/mode", {"mode": "code"})
            self.assertTrue(s2["ok"])
            self.assertEqual(s2["state"]["mode"], "code")
            self.assertGreater(s2["state"]["state_seq"], seq1)

            # 4. Vérifie le diagnostic POST /api/test-keys
            fake_litellm = mock.MagicMock()
            fake_litellm.completion.return_value = {"id": "ok"}
            with mock.patch.dict(sys.modules, {"litellm": fake_litellm}):
                diag = self._post_json("/api/test-keys", {})
            self.assertTrue(diag["ok"])
            self.assertIn("cloudflare", diag["results"])
            self.assertTrue(diag["results"]["cloudflare"]["ok"])
        finally:
            self._post_json(
                "/api/settings",
                {"api_keys": {"cloudflare": "", "cloudflare_account_id": "", "groq": ""}},
            )


if __name__ == "__main__":
    unittest.main()
