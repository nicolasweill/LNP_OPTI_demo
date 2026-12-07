"""Chemins du projet et mise en place des imports.

Importer ce module rend disponibles :

* ``bo/`` — les modules ``bo_*`` (optimisation bayésienne : processus gaussiens, acquisition, plaque) ;
* la racine du dépôt — pour ``from src import cinetique_te, data_te`` (traitement des mesures Incucyte).

Tous les autres modules du serveur importent celui-ci en premier, de sorte que l'ordre des imports
n'a plus d'importance.
"""
from __future__ import annotations

import sys
from pathlib import Path

#: ... /serveur
SERVEUR = Path(__file__).resolve().parent
#: ... / (racine du dépôt)
APPLICATION = SERVEUR.parent
#: le paquet src est à la racine du dépôt
RACINE = APPLICATION
#: les modules bo_* (moteur d'optimisation bayésienne)
BO_SRC = APPLICATION / "bo"
#: les pages de l'interface
WEB = APPLICATION / "web"

for _p in (str(BO_SRC), str(RACINE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

if not BO_SRC.is_dir():                   # message clair plutôt qu'un ImportError obscur
    raise RuntimeError(
        f"dossier introuvable : {BO_SRC}\n"
        "Le dossier « bo » (moteur d'optimisation) doit se trouver à la racine du dépôt.")
