"""Espace de conception élargi : tampon (espèce, pH, molarité) × lipides (lipide ionisable, rapports molaires).

Une condition est décrite par ``espece, pH, molarite, IL, pct_IL, pct_HL, pct_PEG`` ; le cholestérol est le reste
(``pct_CHOL = 100 − IL − HL − PEG``), avec un plancher. Le tampon vient de :class:`bo_espace.EspaceConception`.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import qmc

from bo2_config import COLONNES_LIPIDES, LIPIDES_IONISABLES, ConfigLipides
from bo_config import ConfigEspace
from bo_espace import EspaceConception

COLONNES = ["espece", "pH", "molarite"] + COLONNES_LIPIDES


def coordonnees_lipides(d: pd.DataFrame, cfg: ConfigLipides) -> np.ndarray:
    """Coordonnées utilisées par le noyau et les distances : mol % / échelle, plus un bloc catégoriel pour le lipide."""
    e = np.asarray(cfg.echelle_pct, float)
    pct = d[["pct_IL", "pct_HL", "pct_PEG"]].to_numpy(float) / e
    il = np.column_stack([(d["IL"].to_numpy() == n).astype(float) for n in LIPIDES_IONISABLES]) * cfg.distance_IL / np.sqrt(2)
    return np.hstack([pct, il])


class EspaceGlobal:
    def __init__(self, cfg_espace: ConfigEspace | None = None, cfg_lipides: ConfigLipides | None = None, graine: int = 0):
        self.cfg = (cfg_espace or ConfigEspace()).valider()
        self.lip = (cfg_lipides or ConfigLipides()).valider()
        self.tampon = EspaceConception(self.cfg)
        self.graine = graine
        self.colonnes = list(COLONNES)

    # ---- description ----------------------------------------------------------------------------
    @property
    def actifs(self) -> tuple:
        return tuple(self.cfg.parametres_actifs) + tuple(self.lip.parametres_actifs)

    def especes(self) -> list[str]:
        return self.tampon.especes()

    def reference(self) -> dict:
        return {k: self.lip.valeurs_fixes[k] for k in COLONNES_LIPIDES}

    def pct_chol(self, d: pd.DataFrame) -> np.ndarray:
        return 100.0 - d["pct_IL"].to_numpy(float) - d["pct_HL"].to_numpy(float) - d["pct_PEG"].to_numpy(float)

    # ---- candidats ----------------------------------------------------------------------------------
    def compositions(self) -> pd.DataFrame:
        """Compositions lipidiques candidates : la référence + une séquence de Sobol sur les axes actifs, par lipide."""
        L = self.lip
        ils = list(L.lipides_ionisables) if "IL" in L.parametres_actifs else [L.valeurs_fixes["IL"]]
        axes = [p for p in ("pct_IL", "pct_HL", "pct_PEG") if p in L.parametres_actifs]
        lignes = []
        for il in ils:
            base = {k: L.valeurs_fixes[k] for k in ("pct_IL", "pct_HL", "pct_PEG")}
            lignes.append({"IL": il, **base})
            if axes:
                n = int(2 ** np.ceil(np.log2(max(L.n_compositions, 2))))
                u = qmc.Sobol(d=len(axes), seed=self.graine, scramble=True).random(n)
                for row in u:
                    c = dict(base)
                    for a, v in zip(axes, row):
                        lo, hi = L.bornes[a]
                        c[a] = round(lo + v * (hi - lo), 1 if a != "pct_PEG" else 2)
                    if 100.0 - c["pct_IL"] - c["pct_HL"] - c["pct_PEG"] >= L.pct_chol_min:
                        lignes.append({"IL": il, **c})
        out = pd.DataFrame(lignes).drop_duplicates().reset_index(drop=True)
        return out

    def candidats(self, pas_pH: float = 0.5, n_molarite: int = 6) -> pd.DataFrame:
        b = self.tampon.candidats(pas_pH, n_molarite)
        c = self.compositions()
        d = b.assign(_k=1).merge(c.assign(_k=1), on="_k").drop(columns="_k")
        ref = self.reference()
        lipides_ref = (d["IL"] == ref["IL"]).to_numpy().copy()
        for k in ("pct_IL", "pct_HL", "pct_PEG"):
            lipides_ref = lipides_ref & np.isclose(d[k].to_numpy(float), float(ref[k]))
        d["hors_domaine"] = d["hors_domaine"].to_numpy() | ~lipides_ref      # lipides ≠ McGill : extrapolation par le modèle global
        return d[COLONNES + ["hors_domaine"]].reset_index(drop=True)

    # ---- distances ----------------------------------------------------------------------------------
    def distances(self, a: pd.DataFrame, b: pd.DataFrame) -> np.ndarray:
        if len(a) == 0 or len(b) == 0:
            return np.full((len(a), len(b)), np.inf)
        db = self.tampon.distances(a, b)
        xa, xb = coordonnees_lipides(a, self.lip), coordonnees_lipides(b, self.lip)
        dl2 = ((xa[:, None, :] - xb[None, :, :]) ** 2).sum(axis=2)
        return np.sqrt(np.where(np.isinf(db), np.inf, db ** 2 + dl2))

    def decrire(self) -> str:
        t = self.tampon.decrire()
        L = self.lip
        parts = []
        parts.append("lipide ionisable : " + " / ".join(L.lipides_ionisables) if "IL" in L.parametres_actifs
                     else f"lipide ionisable FIXE = {L.valeurs_fixes['IL']}")
        for p, nom in (("pct_IL", "% lipide ionisable"), ("pct_HL", "% DSPC"), ("pct_PEG", "% DMG-PEG2000")):
            parts.append(f"{nom} : {L.bornes[p][0]:g}-{L.bornes[p][1]:g}" if p in L.parametres_actifs
                         else f"{nom} FIXE = {L.valeurs_fixes[p]}")
        return t + " | " + " | ".join(parts) + f" | cholestérol = reste (≥ {L.pct_chol_min:g} %)"
