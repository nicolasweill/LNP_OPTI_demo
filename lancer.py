"""Lance l'application et ouvre le navigateur.

    python lancer.py
    python lancer.py --port 9000 --sans-navigateur

Dépendances : numpy, pandas, scipy, scikit-learn, matplotlib, openpyxl (voir requirements.txt).
Le serveur lui-même n'emploie que la bibliothèque standard de Python.
"""
from __future__ import annotations

import argparse
import sys
import threading
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "serveur"))

MANQUANTES = []
for _m in ("numpy", "pandas", "scipy", "sklearn", "matplotlib", "openpyxl"):
    try:
        __import__(_m)
    except ImportError:
        MANQUANTES.append({"sklearn": "scikit-learn"}.get(_m, _m))
if MANQUANTES:
    print("Bibliothèques manquantes : " + ", ".join(MANQUANTES))
    print("Installez-les avec :  python -m pip install " + " ".join(MANQUANTES))
    raise SystemExit(1)

import app  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="Application d'apprentissage actif bayésien (LNP)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--hote", default="127.0.0.1")
    ap.add_argument("--sans-navigateur", action="store_true")
    a = ap.parse_args()

    url = f"http://{a.hote}:{a.port}/"
    if deja_lance(url):               # double-clic sur le lanceur alors que l'application tourne déjà
        print(f"LNP·OPTI est déjà lancé : {url}")
        if not a.sans_navigateur:
            webbrowser.open(url)
        return
    if not a.sans_navigateur:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    app.lancer(port=a.port, hote=a.hote)


def deja_lance(url: str) -> bool:
    """Vrai si une instance de l'application répond déjà à cette adresse."""
    import urllib.request

    try:
        with urllib.request.urlopen(url + "api/choix", timeout=1.5):
            return True
    except Exception:
        return False


if __name__ == "__main__":
    main()
