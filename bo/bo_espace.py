"""Espace de conception : grille de conditions candidates, distances, hors-domaine.

Les entrées du modèle sont toujours ``(pH, log10 molarité, est_acétate)``, que tous les paramètres soient
actifs ou non : un paramètre non actif est simplement maintenu à sa valeur fixe dans les conditions
proposées, mais le modèle utilise TOUTES les données mesurées.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from bo_config import ESPECES, DOMAINE_MESURE, ConfigEspace


def matrice_X(d: pd.DataFrame) -> np.ndarray:
    return np.column_stack([d["pH"].to_numpy(float), np.log10(d["molarite"].to_numpy(float)),
                            (d["espece"] == "acetate").to_numpy(float)])


class EspaceConception:
    def __init__(self, config: ConfigEspace | None = None):
        self.cfg = (config or ConfigEspace()).valider()

    # ---- paramètres actifs ----------------------------------------------------------------
    @property
    def actifs(self) -> tuple:
        return tuple(self.cfg.parametres_actifs)

    def especes(self) -> list[str]:
        return list(ESPECES) if "espece" in self.actifs else [self.cfg.valeurs_fixes["espece"]]

    def bornes_pH(self, espece: str) -> tuple[float, float]:
        if "pH" in self.actifs:
            return tuple(self.cfg.domaine[espece]["pH"])
        v = float(self.cfg.valeurs_fixes["pH"])
        return (v, v)

    def bornes_molarite(self) -> tuple[float, float]:
        if "molarite" in self.actifs:
            return tuple(self.cfg.domaine["molarite"])
        v = float(self.cfg.valeurs_fixes["molarite"])
        return (v, v)

    def n_continus(self) -> int:
        return int("pH" in self.actifs) + int("molarite" in self.actifs)

    # ---- candidats --------------------------------------------------------------------------
    def valeurs_pH(self, espece: str, pas: float | None = None) -> np.ndarray:
        lo, hi = self.bornes_pH(espece)
        if lo == hi:
            return np.array([lo])
        pas = pas or self.cfg.pas_pH
        return np.round(np.arange(lo, hi + 1e-9, pas), 4)

    def valeurs_molarite(self, n: int | None = None) -> np.ndarray:
        lo, hi = self.bornes_molarite()
        if lo == hi:
            return np.array([lo])
        return np.geomspace(lo, hi, n or self.cfg.n_molarite)

    def candidats(self, pas_pH: float | None = None, n_molarite: int | None = None) -> pd.DataFrame:
        lignes = []
        for esp in self.especes():
            for p in self.valeurs_pH(esp, pas_pH):
                for m in self.valeurs_molarite(n_molarite):
                    lignes.append({"espece": esp, "pH": float(p), "molarite": float(m)})
        d = pd.DataFrame(lignes)
        d["hors_domaine"] = [self.cfg.hors_domaine_mesure(r.espece, r.pH, r.molarite) for r in d.itertuples()]
        return d

    # ---- distances ----------------------------------------------------------------------------
    def distances(self, a: pd.DataFrame, b: pd.DataFrame) -> np.ndarray:
        """Distance normalisée entre chaque ligne de `a` et chaque ligne de `b` (infinie entre espèces différentes)."""
        if len(a) == 0 or len(b) == 0:
            return np.full((len(a), len(b)), np.inf)
        dp = (a["pH"].to_numpy(float)[:, None] - b["pH"].to_numpy(float)[None, :]) / self.cfg.echelle_pH
        dm = (np.log10(a["molarite"].to_numpy(float))[:, None]
              - np.log10(b["molarite"].to_numpy(float))[None, :]) / self.cfg.echelle_log_molarite
        d = np.sqrt(dp ** 2 + dm ** 2)
        d[a["espece"].to_numpy()[:, None] != b["espece"].to_numpy()[None, :]] = np.inf
        return d

    def decrire(self) -> str:
        parts = []
        for p in ("espece", "pH", "molarite"):
            if p in self.actifs:
                if p == "espece":
                    parts.append("espèce : acétate ou citrate")
                elif p == "pH":
                    b = {e: self.bornes_pH(e) for e in self.especes()}
                    parts.append("pH : " + " ; ".join(f"{e} {lo:g}-{hi:g}" for e, (lo, hi) in b.items()))
                else:
                    lo, hi = self.bornes_molarite()
                    parts.append(f"molarité : {lo:g}-{hi:g} mM")
            else:
                parts.append(f"{p} FIXE = {self.cfg.valeurs_fixes[p]}")
        return " | ".join(parts)
