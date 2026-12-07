"""Modèle global (littérature) utilisé comme moyenne a priori sur les axes « lipides ».

Données : LNPDB (18 858 lignes, 40 publications), cible = efficacité de transfection **standardisée par publication**
(z-score intra-publication). Le modèle global ne prédit donc qu'un *classement* à l'intérieur d'une publication, jamais
un niveau absolu : le niveau est recalé sur les mesures locales (voir :mod:`bo2_gp`).

Deux modèles au choix (``ConfigGlobal.modele``) :

* ``lion_recalage`` : arbres extrêmes sur (formulation + contexte) + empreintes LiON du lipide ionisable (300 variables) ;
* ``rf_ridge``      : forêt aléatoire sur (formulation + contexte + chimie du lipide ionisable) ; la partie « ridge
  local sur le tampon » est dans :mod:`bo2_gp`.

Le modèle ne voit pas le tampon (pH, molarité : jamais renseignés dans la littérature). Il est appelé avec le tampon
fixé à l'acétate : son rôle est de dire comment les LIPIDES (lipide ionisable, rapports molaires) déplacent le TE.

Calibration : prédiction hors publication (5 plis de publications entières) → pente ``b`` du z observé sur le z prédit
(centré par publication) et écart-type résiduel. Ces deux nombres fixent l'a priori : confiance dans le global (b) et
incertitude résiduelle. Résultats mis en cache dans ``donnees/``.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from bo2_config import COLONNES_LIPIDES, LIPIDES_IONISABLES, REFERENCE, ConfigGlobal
from bo_donnees import DOSSIER_DONNEES, RACINE

if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

LIGNEES_CONNUES = {"HeLa": "Model_type_HeLa"}      # IHH et MDA-MB-231 n'existent pas dans la LNPDB : type cellulaire laissé à zéro


def _arbres(nom: str, cfg: ConfigGlobal):
    from sklearn.ensemble import ExtraTreesRegressor, RandomForestRegressor
    if nom == "lion_recalage":
        return ExtraTreesRegressor(n_estimators=cfg.n_arbres, min_samples_leaf=5, max_features=0.3, n_jobs=-1,
                                   random_state=cfg.graine)
    return RandomForestRegressor(n_estimators=cfg.n_arbres, min_samples_leaf=5, max_features=0.2, n_jobs=-1,
                                 random_state=cfg.graine)


class ModeleGlobal:
    """Charge la LNPDB, entraîne le modèle global, le calibre hors publication, prédit pour des formulations hypothétiques."""

    def __init__(self, cfg: ConfigGlobal | None = None, lignee: str = "HeLa", dossier_cache: Path | None = None):
        from src import data_litterature as dl

        self.cfg = (cfg or ConfigGlobal()).valider()
        self.lignee = lignee
        self.dossier = Path(dossier_cache) if dossier_cache else DOSSIER_DONNEES
        d = dl.charger_lnpdb()
        j = dl.jeux_lnpdb(d)
        self.d = d
        self.base = j["formulation+contexte"]
        self.complet = j["formulation+contexte+chimie"]
        self.chimie_cols = [c for c in self.complet.columns if c not in self.base.columns]
        self.y = d[dl.CIBLE_LNPDB].to_numpy(float)
        self.g = d["groupe"].astype(str).to_numpy()
        self.empreintes = self._empreintes()
        self.colonnes = (list(self.base.columns) + list(self.empreintes.columns)) if self.cfg.modele == "lion_recalage" \
            else list(self.complet.columns)
        self.X = self._matrice_entrainement()
        self.poids = np.ones(len(self.y))
        self._gabarit_contexte()
        self.modele = None
        self._cache_pred: dict = {}
        self.extra = []                 # lignes McGill ajoutées lors d'un ré-entraînement
        self.custom = None              # (X, z, groupe de publication, groupe de mesure) du custom dataset
        if self.cfg.utiliser_custom:
            self._charger_custom()

    # ---- custom dataset ---------------------------------------------------------------------------------
    def _charger_custom(self) -> None:
        """Lignes in vitro du custom dataset (efficacité de transfection), au format des variables de la LNPDB.

        Cible : log10(valeur) standardisé dans chaque groupe (publication × modèle × mesure, au moins 8 lignes, variance
        non nulle), comme pour la LNPDB (z intra-publication) : on ne transporte que des classements. Les lignes in vivo
        sont écartées (le modèle global sert à guider des plaques in vitro).
        """
        from src import baseline_commune as bc
        from src import generalisation_centree as gc

        lit, d = gc.charger()
        t = pd.ExcelFile(bc.CACHE_CUSTOM).parse("transfection_efficiency")
        t = t[(t.is_control == 0) & (t.value > 0)].copy()
        c = d[d.base == "Custom"].drop_duplicates("lnp_id")
        m = t.merge(c, left_on="formulation", right_on="lnp_id", how="inner")
        m = m[m.model.astype(str).str.contains("in vitro", case=False)].copy()
        m["y"] = np.log10(m["value"].astype(float))
        m["grp"] = m["doi"].astype(str) + "|" + m["model"].astype(str) + "|" + m["readout"].astype(str)
        n = m.groupby("grp")["y"].transform("size")
        sd = m.groupby("grp")["y"].transform("std")
        m = m[(n >= 8) & (sd > 0)].reset_index(drop=True)
        m["z"] = (m["y"] - m.groupby("grp")["y"].transform("mean")) / m.groupby("grp")["y"].transform("std")
        il = m["ionizable_lipid"].astype(str)
        m = m[il.isin(LIPIDES_IONISABLES)].reset_index(drop=True)      # SM-102 et ALC-0315 pour les lignes in vitro retenues
        self.custom_tab = m
        self.custom = (self._variables_custom(m), m["z"].to_numpy(float), m["doi"].astype(str).to_numpy(), m["grp"].to_numpy())

    def _variables_custom(self, m: pd.DataFrame) -> np.ndarray:
        n = len(m)
        base = np.tile(self.gabarit.reindex(self.base.columns).to_numpy(float), (n, 1))
        idx = {c: i for i, c in enumerate(self.base.columns)}

        def pose(col, val):
            if col in idx:
                base[:, idx[col]] = val

        def a_zero(prefixes):
            for c in self.base.columns:
                if c.startswith(prefixes):
                    pose(c, 0.0)

        pose("IL_molratio", m["ratio_ionizable"].to_numpy(float))
        pose("HL_molratio", m["ratio_helper"].to_numpy(float))
        pose("CHL_molratio", m["ratio_sterol"].to_numpy(float))
        pose("PEG_molratio", m["ratio_peg"].to_numpy(float))
        a_zero(("HL_name_", "CHL_name_", "PEG_name_", "Model_type_", "Dialysis_buffer_", "Cargo_type_", "Aqueous_buffer_"))
        for i, r in enumerate(m.itertuples()):
            h = str(r.helper_lipid)
            if f"HL_name_{h}" in idx:
                base[i, idx[f"HL_name_{h}"]] = 1.0
            s = str(r.sterol_lipid).lower()
            if "cholesterol" in s:
                base[i, idx["CHL_name_Cholesterol"]] = 1.0
            if "sitosterol" in s:
                base[i, idx["CHL_name_Beta-Sitosterol"]] = 1.0
            p = str(r.peg_lipid)
            if f"PEG_name_{p}" in idx:
                base[i, idx[f"PEG_name_{p}"]] = 1.0
            mod = str(r.model)
            for cle, col in (("HEK293", "Model_type_HEK293T"), ("BMM", "Model_type_BMDM"), ("HeLa", "Model_type_HeLa")):
                if cle in mod and col in idx:
                    base[i, idx[col]] = 1.0
            tamp = str(r.aq_buffer_type).lower()
            base[i, idx["Aqueous_buffer_acetate"]] = float("acetate" in tamp)
            base[i, idx["Aqueous_buffer_citrate"]] = float("citrate" in tamp)
            base[i, idx["Aqueous_buffer_Unknown"]] = float("acetate" not in tamp and "citrate" not in tamp)
            fin = str(r.final_buffer_species)
            base[i, idx["Dialysis_buffer_PBS" if "PBS" in fin else "Dialysis_buffer_None"]] = 1.0
            meth = str(r.method_family)
            base[i, idx["Mixing_method_microfluidics"]] = float("microfluid" in meth)
            base[i, idx["Mixing_method_handmixed"]] = float("manual" in meth)
            vert = "green" in str(r.readout).lower() or "gfp" in str(r.readout).lower()
            base[i, idx["Cargo_type_GFP" if vert else "Cargo_type_FLuc"]] = 1.0
        il = m["ionizable_lipid"].astype(str).to_numpy()
        if self.cfg.modele == "lion_recalage":
            return np.hstack([base, np.vstack([self.fp_il[i] for i in il])])
        return np.hstack([base, np.vstack([self.chimie_il[i] for i in il])])

    def jeu_entrainement(self, inclure_custom: bool = True, inclure_extra: bool = True):
        """(X, z, poids, groupes) : LNPDB + custom (+ mesures McGill du ré-entraînement actif)."""
        X, y, w, g = [self.X], [self.y], [self.poids], [self.g]
        if inclure_custom and self.custom is not None:
            Xc, zc, gc_, _ = self.custom
            X.append(Xc), y.append(zc), w.append(np.full(len(zc), self.cfg.poids_custom)), g.append(gc_)
        if inclure_extra:
            for Xe, ze, we in self.extra:
                X.append(Xe), y.append(ze), w.append(we), g.append(np.full(len(ze), "mcgill"))
        return np.vstack(X), np.concatenate(y), np.concatenate(w), np.concatenate(g)

    def etiquette(self) -> str:
        return self.cfg.modele + (f"_custom{self.cfg.poids_custom:g}" if self.cfg.utiliser_custom else "_lnpdb")

    # ---- données ------------------------------------------------------------------------------------
    def _empreintes(self) -> pd.DataFrame:
        from src import data_litterature as dl
        chemin = dl.DEPOT_LNPDB_ORIGINE / "single_split" / "fingerprints_all_data.csv"
        fp = pd.read_csv(chemin).drop_duplicates("IL_SMILES").set_index("IL_SMILES")
        e = fp.reindex(self.d["IL_SMILES"]).to_numpy(float)
        moy = np.nanmean(e, axis=0)
        e = np.where(np.isnan(e), moy, e)
        self.fp_table = fp
        return pd.DataFrame(e, index=self.d.index, columns=[f"lion_{i}" for i in range(e.shape[1])])

    def _matrice_entrainement(self) -> np.ndarray:
        if self.cfg.modele == "lion_recalage":
            return pd.concat([self.base, self.empreintes], axis=1).to_numpy(float)
        return self.complet.to_numpy(float)

    def _gabarit_contexte(self) -> None:
        """Ligne de contexte « in vitro, ARNm » (colonnes de contexte à leur valeur la plus fréquente)."""
        d = self.d
        ok = ((d["Model_target_in_vitro"] == 1) & (d["Cargo_mRNA"] == 1)).to_numpy()
        ctx = self.base.loc[ok]
        mode = ctx.astype(float).round(0).mean(axis=0).round(0)
        mode["Dose_ug_nucleicacid"] = float(ctx["Dose_ug_nucleicacid"].median())
        mode["IL_to_nucleicacid_massratio"] = float(ctx["IL_to_nucleicacid_massratio"].median())
        self.gabarit = mode
        # chimie et empreinte de chaque lipide ionisable pris en charge
        self.chimie_il, self.fp_il = {}, {}
        for il in LIPIDES_IONISABLES:
            i = np.flatnonzero((d["IL_name"] == il).to_numpy())[0]
            self.chimie_il[il] = self.complet.iloc[i][self.chimie_cols].to_numpy(float)
            self.fp_il[il] = self.empreintes.iloc[i].to_numpy(float)

    # ---- construction des variables d'une formulation hypothétique ------------------------------------------
    def variables(self, design: pd.DataFrame, espece_forcee: str | None = "acetate", lignee: str | None = None) -> np.ndarray:
        n = len(design)
        base = np.tile(self.gabarit.reindex(self.base.columns).to_numpy(float), (n, 1))
        idx = {c: i for i, c in enumerate(self.base.columns)}

        def pose(col, val):
            if col in idx:
                base[:, idx[col]] = val

        pose("IL_molratio", design["pct_IL"].to_numpy(float))
        pose("HL_molratio", design["pct_HL"].to_numpy(float))
        pose("PEG_molratio", design["pct_PEG"].to_numpy(float))
        pose("CHL_molratio", 100.0 - design["pct_IL"].to_numpy(float) - design["pct_HL"].to_numpy(float)
             - design["pct_PEG"].to_numpy(float))
        for c in self.base.columns:
            if c.startswith(("HL_name_", "CHL_name_", "PEG_name_")):
                pose(c, 0.0)
        pose("HL_name_DSPC", 1.0)
        pose("CHL_name_Cholesterol", 1.0)
        pose("PEG_name_DMG-PEG2000", 1.0)
        for c in self.base.columns:
            if c.startswith("Model_type_"):
                pose(c, 0.0)
        pose(LIGNEES_CONNUES.get(lignee or self.lignee, "_"), 1.0)
        pose("Mixing_method_microfluidics", 1.0)
        pose("Mixing_method_handmixed", 0.0)
        esp = np.full(n, espece_forcee) if espece_forcee else design["espece"].to_numpy()
        pose("Aqueous_buffer_acetate", (esp == "acetate").astype(float))
        pose("Aqueous_buffer_citrate", (esp == "citrate").astype(float))
        pose("Aqueous_buffer_Unknown", 0.0)
        X = base
        il = design["IL"].to_numpy()
        if self.cfg.modele == "lion_recalage":
            fp = np.vstack([self.fp_il[i] for i in il])
            return np.hstack([X, fp])
        ch = np.vstack([self.chimie_il[i] for i in il])
        return np.hstack([X, ch])

    # ---- entraînement -------------------------------------------------------------------------------------
    def entrainer(self) -> "ModeleGlobal":
        X, y, w, _ = self.jeu_entrainement()
        self.modele = _arbres(self.cfg.modele, self.cfg).fit(X, y, sample_weight=w)
        self._cache_pred = {}
        return self

    def predire(self, design: pd.DataFrame, lignee: str | None = None) -> np.ndarray:
        """Classement prédit (z intra-publication) de formulations hypothétiques, tampon fixé à l'acétate."""
        if self.modele is None:
            self.entrainer()
        cles = design[COLONNES_LIPIDES].round(3).astype(str).agg("|".join, axis=1).to_numpy()
        inconnus = [i for i, c in enumerate(cles) if (c, lignee or self.lignee) not in self._cache_pred]
        if inconnus:
            sous = design.iloc[inconnus]
            p = self.modele.predict(self.variables(sous, "acetate", lignee))
            for i, v in zip(inconnus, p):
                self._cache_pred[(cles[i], lignee or self.lignee)] = float(v)
        return np.array([self._cache_pred[(c, lignee or self.lignee)] for c in cles])

    # ---- calibration hors publication -----------------------------------------------------------------------
    def chemin_calibration(self) -> Path:
        return self.dossier / f"calibration_global_{self.etiquette()}_{self.cfg.n_arbres}.json"

    def _chemin_oof(self) -> Path:
        return self.dossier / f"oof_global_{self.etiquette()}_{self.cfg.n_arbres}.npz"

    def calibrer(self, forcer: bool = False) -> dict:
        """Prédictions hors publication (5 plis de publications entières) → pente, résidu, ρ intra. Mis en cache.

        Le jeu est la LNPDB (+ custom si activé, poids ``poids_custom``). Les lignes McGill du ré-entraînement actif
        n'y sont pas : la calibration décrit le global *avant* d'avoir vu le laboratoire.
        """
        c = self.chemin_calibration()
        if c.exists() and not forcer:
            self.calibration = json.loads(c.read_text(encoding="utf-8"))
            return self.calibration
        from scipy import stats
        from src import baseline_commune as bc

        X, y, w, g = self.jeu_entrainement(inclure_extra=False)
        gm = np.concatenate([self.g] + ([self.custom[3]] if self.custom is not None else []))      # groupe de mesure
        est_custom = np.r_[np.zeros(len(self.y), bool), np.ones(len(y) - len(self.y), bool)]
        p = np.full(len(y), np.nan)
        for tr, te in bc.plis_publication(g, 5, bc.GRAINE):
            m = _arbres(self.cfg.modele, self.cfg).fit(X[tr], y[tr], sample_weight=w[tr])
            p[te] = m.predict(X[te])
        pc = p - pd.Series(p).groupby(gm).transform("mean").to_numpy()
        yc = y - pd.Series(y).groupby(gm).transform("mean").to_numpy()
        pente = float((pc * yc).sum() / (pc ** 2).sum())
        res = yc - pente * pc
        out = {"pente_z": pente, "sd_residu_z": float(res.std()), "rho_intra": float(bc.rho_intra(y[~est_custom], p[~est_custom], gm[~est_custom])),
               "n": int(len(y)), "n_custom": int(est_custom.sum()), "modele": self.cfg.modele, "custom": bool(self.custom is not None)}
        if est_custom.any():
            pcc, ycc = pc[est_custom], yc[est_custom]
            out["pente_custom"] = float((pcc * ycc).sum() / (pcc ** 2).sum()) if (pcc ** 2).sum() > 0 else float("nan")
            rhos = []
            for u in np.unique(gm[est_custom]):
                i = est_custom & (gm == u)
                if i.sum() >= 8 and np.std(p[i]) > 1e-12:
                    rhos.append(stats.spearmanr(y[i], p[i]).statistic)
            out["rho_custom_median"] = float(np.median(rhos)) if rhos else float("nan")
        self.calibration = out
        self.dossier.mkdir(parents=True, exist_ok=True)
        c.write_text(json.dumps(out), encoding="utf-8")
        np.savez_compressed(self._chemin_oof(), y=y, p=p, g=gm, custom=est_custom)
        return out

    def oof(self):
        f = self._chemin_oof()
        if not f.exists():
            self.calibrer(forcer=True)
        z = np.load(f, allow_pickle=True)
        return z["y"], z["p"], z["g"]

    def evaluer_custom(self, poids=(0.0, 1.0, 5.0, 20.0), forcer: bool = False) -> pd.DataFrame:
        """Le custom dataset aide-t-il à classer des formulations d'une publication du custom jamais vue ?

        Pour chaque publication du custom (quatre en in vitro) : entraînement sur la LNPDB + les AUTRES publications du
        custom (poids w ; w = 0 : LNPDB seule), test sur la publication écartée. Métrique : ρ de Spearman de chaque groupe
        (publication × modèle cellulaire × mesure), puis médiane et moyenne.
        """
        f = self.dossier / f"evaluation_custom_{self.cfg.modele}_{self.cfg.n_arbres}.csv"
        if f.exists() and not forcer:
            return pd.read_csv(f)
        from scipy import stats

        if self.custom is None:
            self._charger_custom()
        Xc, zc, gc_, gm = self.custom
        lignes = []
        for w in poids:
            for pub in np.unique(gc_):
                te = gc_ == pub
                X = np.vstack([self.X, Xc[~te]]) if w > 0 else self.X
                y = np.r_[self.y, zc[~te]] if w > 0 else self.y
                sw = np.r_[self.poids, np.full((~te).sum(), w)] if w > 0 else self.poids
                m = _arbres(self.cfg.modele, self.cfg).fit(X, y, sample_weight=sw)
                p = m.predict(Xc[te])
                for u in np.unique(gm[te]):
                    i = gm[te] == u
                    if i.sum() >= 8 and np.std(p[i]) > 1e-12:
                        lignes.append({"modele": self.cfg.modele, "poids_custom": w, "publication": pub, "groupe": u,
                                       "n": int(i.sum()), "rho": float(stats.spearmanr(zc[te][i], p[i]).statistic)})
        d = pd.DataFrame(lignes)
        d.to_csv(f, index=False)
        return d

    # ---- ré-entraînement actif ----------------------------------------------------------------------------------
    def ajouter_mesures(self, cond: pd.DataFrame, lignee: str | None = None, poids: float | None = None) -> int:
        """Ajoute des conditions McGill (avec colonnes de lipides) au jeu d'entraînement ; la cible est le z du lot."""
        if len(cond) < 3:
            return 0
        y = cond["y"].to_numpy(float)
        z = (y - y.mean()) / (y.std() or 1.0)
        X = self.variables(cond, espece_forcee=None, lignee=lignee)
        w = np.full(len(z), float(poids if poids is not None else self.cfg.poids_mcgill))
        self.extra.append((X, z, w))
        return len(z)
