#!/usr/bin/env python3
"""Vérification et installation initiale robuste des dépendances de BOITIER-CODE.

Fonctionne aussi bien depuis une archive .zip téléchargée (sans dossier .git)
que depuis un dépôt Git, même dans un chemin Windows contenant des espaces ou accents.
"""

import ctypes
import os
import subprocess
import sys
from pathlib import Path

REQUIRED_MODULES = (
    "litellm",
    "git",
    "yaml",
    "packaging",
    "bs4",
    "rich",
    "prompt_toolkit",
    "diskcache",
    "networkx",
    "grep_ast",
    "diff_match_patch",
    "jsonschema",
    "configargparse",
)


def check_dependencies_installed() -> bool:
    """Renvoie True si les bibliothèques internes essentielles sont déjà présentes."""
    for mod_name in REQUIRED_MODULES:
        try:
            __import__(mod_name)
        except Exception:
            return False
    return True


def _configure_windows_console() -> None:
    if os.name == "nt":
        try:
            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            ctypes.windll.kernel32.SetConsoleTitleW(
                "BOITIER-CODE - Installation initiale (1re utilisation)"
            )
        except Exception:
            pass
    try:
        if sys.stdout is not None:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if sys.stderr is not None:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _ensure_pip_available() -> None:
    res = subprocess.run(
        [sys.executable, "-m", "pip", "--version"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if res.returncode != 0:
        subprocess.run([sys.executable, "-m", "ensurepip", "--upgrade"], check=False)


def _write_install_log(content: str) -> Path:
    cfg_dir = Path.home() / ".boitier-code"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    log_path = cfg_dir / "installation.log"
    log_path.write_text(content, encoding="utf-8", errors="replace")
    return log_path


def _verify_in_fresh_python(env: dict) -> bool:
    res = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--check"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return res.returncode == 0


def install_dependencies(repo_root: Path) -> int:
    _configure_windows_console()
    req_file = repo_root / "requirements.txt"
    if not req_file.is_file():
        print("Fichier requirements.txt introuvable dans :", repo_root)
        return 1

    print("=" * 66)
    print("  Bienvenue dans BOITIER-CODE !")
    print("  Première utilisation sur cet ordinateur :")
    print("  Installation automatique des composants internes en cours...")
    print("  (Cette opération n'a lieu qu'une seule fois, patientez 1 à 3 min)")
    print("=" * 66)
    print(flush=True)

    _ensure_pip_available()

    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["SETUPTOOLS_SCM_PRETEND_VERSION"] = "0.86.3"

    base_cmd = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--prefer-binary",
        "--disable-pip-version-check",
        "--no-warn-script-location",
        "-r",
        str(req_file),
    ]

    proc = subprocess.run(base_cmd, cwd=str(repo_root), env=env)
    if proc.returncode == 0 and _verify_in_fresh_python(env):
        print("\nInstallation terminée avec succès ! Ouverture de BOITIER-CODE...")
        return 0

    print("\nNouvelle tentative en mode utilisateur local (--user)...")
    user_cmd = base_cmd[:4] + ["--user"] + base_cmd[4:]
    proc_user = subprocess.run(user_cmd, cwd=str(repo_root), env=env)
    if proc_user.returncode == 0 and _verify_in_fresh_python(env):
        print("\nInstallation terminée avec succès ! Ouverture de BOITIER-CODE...")
        return 0

    log_path = _write_install_log(
        f"Échec de l'installation initiale.\nDossier : {repo_root}\n"
        f"Python  : {sys.executable}\nCodes   : {proc.returncode} / {proc_user.returncode}\n"
    )
    print("\n" + "=" * 66)
    print("  L'installation n'a pas pu se terminer complètement.")
    print("  Vérifiez que votre connexion Internet est stable, puis")
    print("  relancez simplement BOITIER-CODE.exe (le téléchargement")
    print("  reprendra là où il s'était arrêté).")
    print(f"  Journal enregistré dans : {log_path}")
    print("=" * 66)
    if "--no-pause" not in sys.argv:
        try:
            input("\nAppuyez sur la touche Entrée pour fermer cette fenêtre...")
        except Exception:
            pass
    return 1


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--check" in args:
        return 0 if check_dependencies_installed() else 1

    if check_dependencies_installed():
        return 0

    repo_root = Path(__file__).resolve().parents[2]
    return install_dependencies(repo_root)


if __name__ == "__main__":
    sys.exit(main())
