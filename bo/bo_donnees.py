"""Données locales de transfection (étape 01.1) et ajouts des campagnes suivantes.

Chaque condition est une production indépendante de LNP formulée dans un tampon donné ; les trois puits
techniques d'une plaque en sont des réplicats **techniques** (le bruit entre productions, ~0,22 en log10,
est bien plus grand que le bruit technique, ~0,10 : voir `sd_lot` dans :mod:`bo_config`).

La table de travail a une ligne par (lignée, condition) :
``y`` (moyenne de la métrique sur les puits), ``y_sd_tech`` (écart-type entre puits), ``n_puits``,
``tox`` (toxicité moyenne), ``tox_sd_tech``, plus ``espece``, ``pH``, ``molarite``.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from bo_config import METRIQUES

DOSSIER = Path(__file__).resolve().parents[1]                 # racine du dépôt (LNP_OPTI)
RACINE = DOSSIER                                              # le paquet `src` est à la racine du dépôt
DOSSIER_DONNEES = DOSSIER / "donnees"
PUITS_011 = DOSSIER_DONNEES / "te_puits.csv"                  # mesures de l'étape 01.1 (projet par défaut)


def charger_puits(chemin: Path | None = None) -> pd.DataFrame:
    """Table des puits des 24 formulations du plan (3 lignées), avec les trois métriques en log10."""
    p = pd.read_csv(chemin or PUITS_011)
    p = p[p["lnp_plan"]].copy()
    p["log_gcu_max_norm"] = np.log10(p["plateau_norm"].clip(lower=1.0))
    p["log_gcu_max"] = np.log10(p["plateau"].clip(lower=1.0))
    return p


def agreger_conditions(puits: pd.DataFrame, metrique: str = "auc_norm") -> pd.DataFrame:
    """Une ligne par (lignée, condition) à partir des puits."""
    col = METRIQUES[metrique][0]
    g = puits.groupby(["lignee", "condition", "espece", "pH", "molarite"], observed=True)
    out = g.agg(y=(col, "mean"), y_sd_tech=(col, "std"), n_puits=(col, "size"),
                tox=("tox", "mean"), tox_sd_tech=("tox", "std")).reset_index()
    out[["y_sd_tech", "tox_sd_tech"]] = out[["y_sd_tech", "tox_sd_tech"]].fillna(0.0)
    return out


def sd_technique(puits: pd.DataFrame, metrique: str, lignee: str, colonne: str | None = None) -> float:
    """Écart-type technique poolé (racine de la moyenne des variances intra-condition)."""
    col = colonne or METRIQUES[metrique][0]
    s = puits[puits["lignee"] == lignee].groupby("condition")[col].var(ddof=1).dropna()
    return float(np.sqrt(s.mean())) if len(s) else 0.1


def charger_conditions(lignee: str, metrique: str = "auc_norm", dossier_ajouts: Path | None = None) -> tuple[pd.DataFrame, dict]:
    """Conditions d'une lignée (étape 01.1 + ajouts des campagnes) et écarts-types techniques poolés."""
    puits = charger_puits()
    cond = agreger_conditions(puits, metrique)
    cond = cond[cond["lignee"] == lignee].drop(columns="lignee").reset_index(drop=True)
    cond["source"] = "étape 01.1"
    cond["lot"] = "01.1"
    sd = {"y": sd_technique(puits, metrique, lignee), "tox": sd_technique(puits, metrique, lignee, "tox")}
    ajouts = lire_ajouts(lignee, metrique, dossier_ajouts)
    if len(ajouts):
        cond = pd.concat([cond, ajouts], ignore_index=True)
    return cond, sd


def chemin_ajouts(lignee: str, metrique: str, dossier: Path | None = None) -> Path:
    return (dossier or DOSSIER_DONNEES) / f"ajouts_{lignee}_{metrique}.csv"


def lire_ajouts(lignee: str, metrique: str, dossier: Path | None = None) -> pd.DataFrame:
    c = chemin_ajouts(lignee, metrique, dossier)
    return pd.read_csv(c) if c.exists() else pd.DataFrame()


def enregistrer_ajouts(nouvelles: pd.DataFrame, lignee: str, metrique: str, dossier: Path | None = None) -> Path:
    """Ajoute des conditions mesurées (colonnes de la table de travail) au fichier de campagne."""
    c = chemin_ajouts(lignee, metrique, dossier)
    c.parent.mkdir(parents=True, exist_ok=True)
    existantes = pd.read_csv(c) if c.exists() else pd.DataFrame()
    tout = pd.concat([existantes, nouvelles], ignore_index=True)
    tout.to_csv(c, index=False)
    return c
