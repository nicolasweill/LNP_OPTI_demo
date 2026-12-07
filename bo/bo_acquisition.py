"""Choix des conditions d'une plaque : optimisation, exploration, replication de lot.

Trois rôles, choisis dans cet ordre :

1. **replication_lot** : re-production d'une condition déjà mesurée (nouveau lot), parmi les meilleures ; c'est la
   seule façon de réduire le bruit de lot (le plus grand bruit du jeu) ;
2. **optimisation** : conditions nouvelles qui maximisent l'*expected improvement contrainte* (EI × probabilité que la
   toxicité reste sous le seuil) ;
3. **exploration** : conditions nouvelles où le modèle est le plus incertain (écart-type du TE × √ probabilité de survie).

Chaque choix est suivi d'un point « fantôme » (croyance du krigeage) qui abaisse l'incertitude autour de la condition
choisie : les conditions d'un même lot ne se ressemblent donc pas. Aucune condition nouvelle ne tombe à moins de
`distance_min` d'une condition déjà mesurée ou déjà choisie (distance normalisée, voir :mod:`bo_espace`).

Les colonnes qui décrivent une condition sont celles de ``esp.colonnes`` (par défaut espèce, pH, molarité ; l'approche 2
y ajoute les lipides) : cette fonction ne suppose rien d'autre.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from bo_config import ConfigPlaque
from bo_espace import EspaceConception
from bo_gp import ModeleGP

SUITE = ["hors_domaine", "mu", "sd", "mu_tox", "sd_tox", "p_faisable", "ei", "cei", "score_exploration", "condition_source"]
COLONNES = ["id", "role", "espece", "pH", "molarite"] + SUITE


def _colonnes(esp) -> list[str]:
    return list(getattr(esp, "colonnes", ["espece", "pH", "molarite"]))


def _filtrer_proches(esp, cands: pd.DataFrame, deja: pd.DataFrame) -> pd.DataFrame:
    if len(deja) == 0 or len(cands) == 0:
        return cands
    d = esp.distances(cands, deja).min(axis=1)
    return cands[d >= esp.cfg.distance_min]


def choisir_conditions(modele: ModeleGP, esp: EspaceConception, n_optimisation: int, n_exploration: int,
                       n_replications_lot: int = 0, n_replicats_puits: int = 3) -> pd.DataFrame:
    """Renvoie un tableau de conditions à tester (colonnes `id, role, <conception>, ...`), id N01, N02, ..."""
    cols = _colonnes(esp)
    sortie_cols = ["id", "role"] + cols + SUITE
    cond = modele.cond
    cands = esp.candidats()
    lignes: list[dict] = []
    courant = modele
    occupes = cond[cols].copy()          # conditions déjà mesurées

    # ---- 1. replications de lot ---------------------------------------------------------------
    n_rep = min(n_replications_lot, n_optimisation, len(cond))
    if n_rep > 0:
        p = modele.predire(cond)
        meilleurs = p[p["p_faisable"] >= 0.5].sort_values("mu", ascending=False)
        if len(meilleurs) < n_rep:
            meilleurs = p.sort_values("mu", ascending=False)
        for _, r in meilleurs.head(n_rep).iterrows():
            lignes.append({"role": "replication_lot", **{k: r[k] for k in cols},
                           "hors_domaine": False, "mu": r["mu"], "sd": r["sd"], "mu_tox": r["mu_tox"], "sd_tox": r["sd_tox"],
                           "p_faisable": r["p_faisable"], "ei": np.nan, "cei": np.nan, "score_exploration": np.nan,
                           "condition_source": r["condition"]})
        courant = courant.avec_fantomes(pd.DataFrame(lignes)[cols], n_replicats_puits)

    def occupes_actuels() -> pd.DataFrame:
        pris = pd.DataFrame([{k: l[k] for k in cols} for l in lignes if l["role"] != "replication_lot"]) \
            if lignes else pd.DataFrame(columns=cols)
        return pd.concat([occupes, pris], ignore_index=True)

    def pas(role: str, n: int, cle: str):
        nonlocal courant
        for _ in range(n):
            libres = _filtrer_proches(esp, cands, occupes_actuels())
            if libres.empty:
                break
            ev = courant.amelioration_esperee(libres, modele.meilleur_faisable()[0])
            r = ev.loc[ev[cle].idxmax()]
            lignes.append({"role": role, **{k: r[k] for k in cols + ["hors_domaine", "mu", "sd", "mu_tox", "sd_tox",
                                                                      "p_faisable", "ei", "cei", "score_exploration"]},
                           "condition_source": ""})
            courant = courant.avec_fantomes(pd.DataFrame([r[cols]]), n_replicats_puits)

    # ---- 2. optimisation, 3. exploration ----------------------------------------------------------
    pas("optimisation", max(0, n_optimisation - n_rep), "cei")
    pas("exploration", n_exploration, "score_exploration")

    out = pd.DataFrame(lignes)
    if out.empty:
        return pd.DataFrame(columns=sortie_cols)
    ordre = {"optimisation": 0, "replication_lot": 1, "exploration": 2}
    out = out.sort_values("role", key=lambda s: s.map(ordre), kind="stable").reset_index(drop=True)
    out.insert(0, "id", [f"N{i + 1:02d}" for i in range(len(out))])
    return out[sortie_cols]


def proposer(modele: ModeleGP, esp: EspaceConception, cfg_plaque: ConfigPlaque) -> pd.DataFrame:
    """Applique la répartition de la plaque (poids, contrôles, réplicats) et choisit les conditions."""
    cfg_plaque.valider()
    r = cfg_plaque.repartition()
    return choisir_conditions(modele, esp, r["n_optimisation"], r["n_exploration"],
                              cfg_plaque.n_replications_lot, cfg_plaque.n_replicats_puits)
