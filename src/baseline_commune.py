"""Baseline commune aux parties 1 et 2 de la nouvelle feuille de route.

Une seule famille de variables (le « pont » de 19 variables : les 6 variables
de McGill, les 4 ratios molaires et 9 descripteurs RDKit du lipide ionisable)
sert à **tous** les tests, pour que les chiffres de R1 (publications inconnues)
et de R2 (McGill) soient ceux d'un même modèle.

* **R1, généralisation** : publications entières retirées de la littérature,
  plis tirés au hasard et répétés. Aucune ligne du laboratoire visé n'est vue.
* **R2, performance pour McGill** : les trois découpages de l'étape 01, avec
  trois bras. `G` (littérature seule), `L` (McGill seul), `GL` (littérature
  plus McGill brut, sans pondération).

Le Q² est toujours mesuré contre la moyenne d'entraînement (pour R2 : celle du
pli McGill d'entraînement, même pour G, afin que les bras soient comparables).
"""
from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.base import BaseEstimator, RegressorMixin, clone
from sklearn.cross_decomposition import PLSRegression
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import (ExtraTreesRegressor, HistGradientBoostingRegressor,
                              RandomForestRegressor)
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import RBF, ConstantKernel, WhiteKernel
from sklearn.impute import SimpleImputer
from sklearn.linear_model import ElasticNet, Ridge
from sklearn.model_selection import GridSearchCV, GroupKFold
from sklearn.neighbors import KNeighborsRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVR

from . import data_augmentation as da
from . import data_mcgill as dm
from . import pretrain as pt
from .experiments_mcgill import DECOUPAGES

warnings.filterwarnings("ignore")

RACINE = Path(__file__).resolve().parent.parent
#: copie locale du classeur du custom dataset (le fichier d'origine est un
#: espace réservé OneDrive que Python ne parvient pas toujours à ouvrir)
CACHE_CUSTOM = RACINE / "donnees" / "litterature" / "custom_dataset_final.xlsx"

VARIABLES = list(pt.VARIABLES_COMPLETES)
#: cibles disponibles des deux côtés (nom commun -> colonne McGill)
CIBLES_CQA = {"taille": "mean_size", "pdi": "pdi", "zeta": "zeta_potential"}
UNITES = {"taille": "nm", "pdi": "", "zeta": "mV", "ee": "%"}
GRAINE = 20261126


# =========================================================================
#  Données
# =========================================================================

def charger_litterature() -> pd.DataFrame:
    """Atlas + custom dataset, dans le langage de McGill, publication gardée.

    Même construction que `pretrain.charger_litterature_complete`, mais l'indice
    et l'identifiant de publication sont conservés (indispensables à R1), et
    l'EE est ajoutée (R1 seulement : McGill n'a pas encore de mesure d'EE).
    """
    if CACHE_CUSTOM.exists():
        da.CLASSEUR_CUSTOM = CACHE_CUSTOM
    d = da.charger_combine()
    cible_type = d["target_type"].astype(str).str.strip()
    d = d[~cible_type.isin(pt.CARGOS_ECARTES)].copy()
    cible_type = cible_type[d.index]

    out = pd.DataFrame(index=d.index)
    out["cargo_mRNA"] = cible_type.isin(pt.CARGOS_CHARGES).astype(int)
    tampon = d["aq_buffer_type"].astype(str).str.strip().str.lower()
    out["buffer_H20"] = 0
    out["buffer_Acetate"] = (tampon == "acetate").astype(int)
    out["buffer_Citrate"] = (tampon == "citrate").astype(int)
    out["concentration_mM"] = pt.mg_par_ml_en_mm(d["lipid_conc_final_mg_mL"])
    out["log_concentration"] = np.log10(out["concentration_mM"])
    for c in pt.RATIOS:
        out[c] = pd.to_numeric(d[c], errors="coerce")
    out = pd.concat([out, pt._descripteurs_il(d["ionizable_lipid_smiles"])], axis=1)
    out["publication"] = d["paper_id"].astype(str)
    out["lipide"] = d["ionizable_lipid"].astype(str).str.strip()
    out["taille"] = pd.to_numeric(d["particle_size_nm"], errors="coerce")
    out["pdi"] = pd.to_numeric(d["pdi"], errors="coerce")
    out["zeta"] = pd.to_numeric(d["zeta_potential_mv"], errors="coerce")
    out["ee"] = pd.to_numeric(d["encapsulation_efficiency_percent"], errors="coerce")
    return out.reset_index(drop=True)


def charger_mcgill() -> pd.DataFrame:
    """McGill avec les colonnes constantes du pont ; cibles renommées."""
    d = pt.charger_mcgill_etendu().reset_index(drop=True)
    for nom, col in CIBLES_CQA.items():
        d[nom] = d[col]
    return d


# =========================================================================
#  Modèles
# =========================================================================

class CibleStandardisee(BaseEstimator, RegressorMixin):
    """Enveloppe : cible centrée-réduite, et réglage interne **par groupes**.

    Les hyperparamètres sont choisis par validation croisée groupée à
    l'intérieur du pli d'entraînement (publications entières écartées), sinon
    le réglage favoriserait les modèles qui interpolent à l'intérieur d'une
    étude, exactement ce que R1 cherche à éviter.
    """

    def __init__(self, modele=None, grille=None, n_plis_internes=3):
        self.modele = modele
        self.grille = grille
        self.n_plis_internes = n_plis_internes

    def fit(self, X, y, groupes=None, poids=None):
        """`poids` : poids d'observation, transmis à l'étape finale du pipeline
        (``m__sample_weight``). Le réglage interne reste non pondéré."""
        y = np.asarray(y, dtype=float)
        self.mu_, self.sd_ = y.mean(), (y.std() or 1.0)
        z = (y - self.mu_) / self.sd_
        m = clone(self.modele)
        fp = {} if poids is None else {"m__sample_weight": np.asarray(poids, float)}
        if self.grille and groupes is not None and len(np.unique(groupes)) >= 3:
            cv = GroupKFold(n_splits=min(self.n_plis_internes, len(np.unique(groupes))))
            m = GridSearchCV(m, self.grille, cv=cv, scoring="neg_mean_squared_error",
                             n_jobs=1)
            m.fit(X, z, groups=groupes, **fp)
        else:
            m.fit(X, z, **fp)
        self.m_ = m
        return self

    def predict(self, X):
        return np.ravel(self.m_.predict(X)) * self.sd_ + self.mu_


def _pipe(modele, echelle=True):
    etapes = [("imput", SimpleImputer(strategy="median", add_indicator=True))]
    if echelle:
        etapes.append(("echelle", StandardScaler()))
    etapes.append(("m", modele))
    return Pipeline(etapes)


def _gp():
    noyau = ConstantKernel(1.0, (1e-2, 1e2)) * RBF(3.0, (1e-1, 1e2)) \
        + WhiteKernel(0.3, (1e-3, 1e1))
    return GaussianProcessRegressor(noyau, normalize_y=False, random_state=0,
                                    n_restarts_optimizer=0)


def zoo(rapide: bool = False) -> dict[str, CibleStandardisee]:
    """Les modèles candidats à la baseline, du plus simple au plus riche."""
    import lightgbm as lgb

    def w(modele, grille=None, echelle=True):
        g = {f"m__{k}": v for k, v in (grille or {}).items()} or None
        return CibleStandardisee(_pipe(modele, echelle), g)

    z = {
        "moyenne": w(DummyRegressor(strategy="mean"), echelle=False),
        "ridge": w(Ridge(), {"alpha": [0.1, 1, 10, 100, 1000]}),
        "elastic net": w(ElasticNet(max_iter=5000),
                         {"alpha": [0.003, 0.03, 0.3], "l1_ratio": [0.3, 0.9]}),
        "PLS": w(PLSRegression(scale=False), {"n_components": [2, 4, 8]}),
        "k plus proches voisins": w(KNeighborsRegressor(), {"n_neighbors": [5, 15, 40]}),
        "SVR": w(SVR(), {"C": [1, 10], "epsilon": [0.1]}),
        "forêt aléatoire": w(RandomForestRegressor(
            n_estimators=250, min_samples_leaf=3, max_features=0.5, n_jobs=1,
            random_state=0), echelle=False),
        "arbres extrêmes": w(ExtraTreesRegressor(
            n_estimators=250, min_samples_leaf=3, max_features=0.7, n_jobs=1,
            random_state=0), echelle=False),
        "gradient boosting (histogrammes)": w(HistGradientBoostingRegressor(
            max_iter=150, learning_rate=0.05, max_leaf_nodes=15,
            l2_regularization=1.0, random_state=0),
            {"min_samples_leaf": [5, 20]}, echelle=False),
        "LightGBM": w(lgb.LGBMRegressor(
            n_estimators=250, learning_rate=0.03, num_leaves=15,
            min_child_samples=8, subsample=0.8, subsample_freq=1,
            colsample_bytree=0.8, reg_lambda=1.0, random_state=0, n_jobs=1,
            verbose=-1), echelle=False),
    }
    if not rapide:
        z["processus gaussien"] = w(_gp())
    return z


# =========================================================================
#  Métriques et découpages
# =========================================================================

def q2(y, p, moy_train) -> float:
    sst = float(np.sum((y - moy_train) ** 2))
    return np.nan if sst <= 0 else 1.0 - float(np.sum((y - p) ** 2)) / sst


def mae(y, p) -> float:
    return float(np.mean(np.abs(y - p)))


def rho_intra(obs, pred, groupes, n_min=5) -> float:
    rs = []
    for g in pd.unique(groupes):
        m = groupes == g
        if m.sum() < n_min or np.std(obs[m]) == 0 or np.std(pred[m]) == 0:
            continue
        r = stats.spearmanr(obs[m], pred[m]).statistic
        if np.isfinite(r):
            rs.append(r)
    return float(np.median(rs)) if rs else np.nan


def plis_publication(groupes: np.ndarray, n_plis: int, graine: int):
    """Publications entières réparties au hasard, plis d'effectifs équilibrés."""
    rng = np.random.default_rng(graine)
    pubs = pd.unique(groupes)
    taille = pd.Series(groupes).value_counts()
    pubs = list(rng.permutation(pubs))
    pubs.sort(key=lambda p: -taille[p])          # gros d'abord, ordre aléatoire stable
    charge = np.zeros(n_plis)
    pli_de = {}
    for p in pubs:
        k = int(np.argmin(charge + rng.random(n_plis) * 1e-6))
        pli_de[p] = k
        charge[k] += taille[p]
    f = np.array([pli_de[g] for g in groupes])
    return [(np.where(f != k)[0], np.where(f == k)[0]) for k in range(n_plis)]


def plis_aleatoires(n: int, n_plis: int, graine: int):
    rng = np.random.default_rng(graine)
    f = rng.permutation(np.arange(n) % n_plis)
    return [(np.where(f != k)[0], np.where(f == k)[0]) for k in range(n_plis)]


# =========================================================================
#  R1 : généralisation
# =========================================================================

def evaluer_r1(lit: pd.DataFrame, cible: str, nom: str, modele, schema: str,
               n_rep: int = 3, n_plis: int = 5, variables=None) -> dict:
    """Q², MAE, ρ intra pour un modèle, une cible et un schéma ('publication' ou
    'aleatoire'). Moyenne sur `n_rep` découpages."""
    variables = variables or VARIABLES
    d = lit[lit[cible].notna()].reset_index(drop=True)
    X, y, g = d[variables].to_numpy(float), d[cible].to_numpy(float), d["publication"].to_numpy()
    q2s, maes, rhos = [], [], []
    for r in range(n_rep):
        dec = (plis_publication(g, n_plis, GRAINE + r) if schema == "publication"
               else plis_aleatoires(len(y), n_plis, GRAINE + r))
        p, mt = np.full(len(y), np.nan), np.full(len(y), np.nan)
        for tr, te in dec:
            m = clone(modele).fit(X[tr], y[tr], groupes=g[tr])
            p[te] = m.predict(X[te])
            mt[te] = y[tr].mean()
        q2s.append(1 - np.sum((y - p) ** 2) / np.sum((y - mt) ** 2))
        maes.append(mae(y, p))
        rhos.append(rho_intra(y, p, g))
    return {"cible": cible, "modele": nom, "schema": schema, "n": len(y),
            "n_publications": int(pd.unique(g).size),
            "q2": float(np.mean(q2s)), "q2_sd": float(np.std(q2s)),
            "mae": float(np.mean(maes)), "rho_intra": float(np.nanmean(rhos))}


# =========================================================================
#  R2 : McGill, trois bras
# =========================================================================

def evaluer_r2(lit: pd.DataFrame, mcg: pd.DataFrame, cible: str, nom: str,
               modele, variables=None) -> list[dict]:
    """Pour un modèle et une cible : bras G, L, GL sur les trois découpages."""
    variables = variables or VARIABLES
    lt = lit[lit[cible].notna()].reset_index(drop=True)
    mc = mcg[mcg[cible].notna()].reset_index(drop=True)
    XL, yL, gL = lt[variables].to_numpy(float), lt[cible].to_numpy(float), lt["publication"].to_numpy()
    XM, yM = mc[variables].to_numpy(float), mc[cible].to_numpy(float)
    gM = ("mcgill_" + mc["concentration_mM"].astype(str)).to_numpy()

    g_seul = clone(modele).fit(XL, yL, groupes=gL)          # G : appris une fois
    pG = g_seul.predict(XM)

    lignes = []
    for cle, dec in DECOUPAGES.items():
        acc = {a: {"sse": 0.0, "sst": 0.0, "err": []} for a in ("G", "L", "GL")}
        for _, tr, te in dec.plis(mc):
            tr, te = np.asarray(tr), np.asarray(te)
            mt = yM[tr].mean()
            preds = {
                "G": pG[te],
                "L": clone(modele).fit(XM[tr], yM[tr], groupes=gM[tr]).predict(XM[te]),
                "GL": clone(modele).fit(np.vstack([XL, XM[tr]]),
                                        np.r_[yL, yM[tr]],
                                        groupes=np.r_[gL, gM[tr]]).predict(XM[te]),
            }
            for a, p in preds.items():
                acc[a]["sse"] += float(np.sum((yM[te] - p) ** 2))
                acc[a]["sst"] += float(np.sum((yM[te] - mt) ** 2))
                acc[a]["err"].extend(np.abs(yM[te] - p))
        for a, v in acc.items():
            lignes.append({"cible": cible, "modele": nom, "decoupage": cle, "bras": a,
                           "q2": np.nan if v["sst"] <= 0 else 1 - v["sse"] / v["sst"],
                           "mae": float(np.mean(v["err"]))})
    return lignes
