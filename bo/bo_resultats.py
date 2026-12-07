"""Retour des résultats : de l'export Incucyte à la table des conditions, et simulation « bac à sable ».

Chemin réel (après une plaque) :

1. ``lire_incucyte`` lit les grilles GCU et confluence de l'export (même format que le classeur de l'étape 01.1 :
   blocs « Time Stamp: ... Elapsed » suivis d'une grille 8 × 12), les associe au plan de la plaque et renvoie une table
   longue (puits, temps, GCU, confluence) ;
2. ``conditions_depuis_cinetiques`` calcule, par puits, l'AUC normalisée par la confluence, le GCU maximal et la
   toxicité (par rapport aux puits Media de la plaque) avec les fonctions de l'étape 01.1 (`src.cinetique_te`), puis
   agrège par condition ;
3. ``Campagne.ajouter_resultats`` (voir :mod:`bo_campagne`) ajoute ces conditions au jeu et ré-ajuste le modèle.

``simuler_resultats`` ne sert qu'à illustrer la boucle quand aucune plaque n'a été mesurée : il tire des « mesures »
dans la distribution a posteriori du modèle (plus bruits de lot et technique). Ces valeurs sont FICTIVES et ne
doivent jamais être enregistrées dans les données de la campagne.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from bo_config import METRIQUES, ConfigObjectif
from bo_donnees import RACINE, agreger_conditions
from bo_espace import matrice_X
from bo_gp import ModeleGP

if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))


def lire_incucyte(chemin_xlsx: str | Path, feuille_gcu: str, feuille_confluence: str, plan: pd.DataFrame, lignee: str) -> pd.DataFrame:
    """Table longue (une ligne par puits et par temps) pour une lignée, avec les colonnes du plan de plaque."""
    import openpyxl
    from src import data_te as dt

    wb = openpyxl.load_workbook(chemin_xlsx, read_only=True, data_only=True)
    gcu = dt._blocs([list(r) for r in wb[feuille_gcu].iter_rows(values_only=True)])
    conf = dt._blocs([list(r) for r in wb[feuille_confluence].iter_rows(values_only=True)])
    temps = sorted(set(gcu) & set(conf))
    lignes = []
    for r in plan.itertuples():
        i, j = "ABCDEFGH".index(r.ligne), r.colonne - 1
        if r.role == "vide":
            continue
        cond = r.etiquette if r.role != "controle" or r.etiquette == "Media" else r.etiquette
        for t in temps:
            lignes.append((lignee, r.puits, r.ligne, r.colonne, cond, t, gcu[t][i, j], conf[t][i, j],
                           r.espece if isinstance(r.espece, str) else None,
                           float(r.pH) if pd.notna(r.pH) else np.nan, float(r.molarite) if pd.notna(r.molarite) else np.nan,
                           bool(r.lnp_plan), r.role))
    return pd.DataFrame(lignes, columns=["lignee", "puits", "ligne", "colonne", "condition", "heures", "gcu", "confluence",
                                         "espece", "pH", "molarite", "lnp_plan", "role"])


def conditions_depuis_cinetiques(longue: pd.DataFrame, metrique: str = "auc_norm", lot: str = "lot-?") -> pd.DataFrame:
    """Table de travail (une ligne par condition mesurée) à partir de la table longue d'une plaque."""
    from src import cinetique_te as ct

    puits = ct.table_puits(longue)
    puits["log_gcu_max_norm"] = np.log10(puits["plateau_norm"].clip(lower=1.0))
    puits["log_gcu_max"] = np.log10(puits["plateau"].clip(lower=1.0))
    role = longue.groupby("puits")["role"].first()
    puits["role"] = puits["puits"].map(role)
    experimental = puits[puits["role"].isin(["optimisation", "exploration", "replication_lot"])]
    cond = agreger_conditions(experimental, metrique)
    cond["source"] = "plaque campagne"
    cond["lot"] = lot
    return cond.drop(columns="lignee")


def simuler_resultats(modele: ModeleGP, propositions: pd.DataFrame, cfg: ConfigObjectif, sd_tech: dict, n_puits: int = 3,
                      graine: int = 0, lot: str = "SIMULATION") -> pd.DataFrame:
    """Résultats FICTIFS : tirage a posteriori conjoint aux conditions proposées, plus bruit de lot et technique."""
    rng = np.random.default_rng(graine)
    X = matrice_X(propositions)
    f = modele.te.gp.sample_y(X, 1, random_state=int(rng.integers(1e9)))[:, 0] * modele.te.s0 + modele.te.mu0
    g = modele.tox.gp.sample_y(X, 1, random_state=int(rng.integers(1e9)))[:, 0] * modele.tox.s0 + modele.tox.mu0
    out = propositions[["espece", "pH", "molarite"]].copy().reset_index(drop=True)
    out["condition"] = propositions["id"].to_numpy()
    out["y"] = f + rng.normal(0, cfg.sd_lot, len(f)) + rng.normal(0, sd_tech["y"] / np.sqrt(n_puits), len(f))
    out["y_sd_tech"] = sd_tech["y"]
    out["n_puits"] = n_puits
    out["tox"] = g + rng.normal(0, cfg.sd_lot_tox, len(g)) + rng.normal(0, sd_tech["tox"] / np.sqrt(n_puits), len(g))
    out["tox_sd_tech"] = sd_tech["tox"]
    out["source"] = "SIMULATION (bac à sable)"
    out["lot"] = lot
    return out
