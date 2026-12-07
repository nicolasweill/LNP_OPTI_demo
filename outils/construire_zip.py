"""Builds the release archive dist/LNP-OPTI.zip (works on Windows, Linux and macOS).

    python outils/construire_zip.py

The zip holds one folder "LNP-OPTI/" ready to unzip and double-click. It is built here rather than
with GitHub's "Download ZIP" because that one loses the executable bit of lancer.sh and may leave
Windows line endings in the shell scripts. Here: .sh / .desktop are forced to LF, .bat / .ps1 to CRLF,
and lancer.sh gets the Unix permission 755 inside the archive.
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
SORTIE = RACINE / "dist" / "LNP-OPTI.zip"
DOSSIER = "LNP-OPTI"

EXCLURE_DOSSIERS = {".git", ".github", "dist", "runtime", "__pycache__", "projets", "cache_modeles",
                    "sauvegardes", ".idea", ".vscode", ".venv", "venv"}
EXCLURE_NOMS = {".DS_Store", "Thumbs.db"}
EXCLURE_SUFFIXES = {".pyc", ".zip"}
EXECUTABLES = {"lancer.sh", "LNP-OPTI.desktop"}


def fichiers():
    for p in sorted(RACINE.rglob("*")):
        rel = p.relative_to(RACINE)
        if not p.is_file() or any(part in EXCLURE_DOSSIERS for part in rel.parts[:-1]):
            continue
        if p.name in EXCLURE_NOMS or p.suffix in EXCLURE_SUFFIXES:
            continue
        if rel.parts[0] == "donnees" and len(rel.parts) > 1 and rel.parts[1] == "litterature":
            continue
        yield p, rel


def contenu(p: Path) -> bytes:
    data = p.read_bytes()
    if p.suffix in {".sh", ".desktop"}:
        data = data.replace(b"\r\n", b"\n")
    elif p.suffix in {".bat", ".ps1"}:
        data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return data


def main() -> None:
    SORTIE.parent.mkdir(exist_ok=True)
    n = 0
    with zipfile.ZipFile(SORTIE, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p, rel in fichiers():
            info = zipfile.ZipInfo(f"{DOSSIER}/{rel.as_posix()}", date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3                       # Unix: so that the permissions are honoured
            info.external_attr = (0o755 if p.name in EXECUTABLES else 0o644) << 16
            z.writestr(info, contenu(p))
            n += 1
    print(f"{SORTIE}  ({n} fichiers, {SORTIE.stat().st_size / 1e6:.1f} Mo)")


if __name__ == "__main__":
    sys.exit(main())
