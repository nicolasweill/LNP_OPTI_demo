"""Étape 01.1 — descripteurs cinétiques de l'expression du transgène.

L'« efficacité de transfection » n'est pas un scalaire : l'Incucyte donne une
courbe par puits, toutes les 2 h sur ~90 h. Trois familles de descripteurs
sont extraites, et elles ne disent pas la même chose du mécanisme :

* **amplitude** — combien de mRNA a été délivré et traduit (`plateau`, `auc`) ;
* **cinétique** — à quelle vitesse (`pente_initiale`, `t_demi`, `lag`) : une
  amplitude identique atteinte plus lentement signe un échappement endosomal
  plus difficile, pas une dose plus faible ;
* **survie** — la confluence de phase, qui mesure la prolifération et donc la
  toxicité de la formulation.

Le descripteur primaire est `auc_norm` = ∫ (GCU corrigé / confluence) dt :
l'expression intégrée *par cellule*. Sans la division par la confluence, un
puits plus peuplé paraît mieux transfecté.

Correction de fond : le GCU à t=0 (quelques milliers d'unités) est de
l'autofluorescence ; il est soustrait puits par puits avant tout calcul.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
from scipy.optimize import curve_fit
from scipy.signal import savgol_filter

E = np.e


# --- modèles de croissance -------------------------------------------------


def logistique(t, amplitude, k, t50):
    """Logistique à 3 paramètres (le plancher est déjà soustrait)."""
    return amplitude / (1.0 + np.exp(-k * (t - t50)))


def gompertz(t, amplitude, mu, lam):
    """Gompertz en paramétrage de Zwietering (mu = pente max, lam = latence)."""
    return amplitude * np.exp(-np.exp(mu * E / amplitude * (lam - t) + 1.0))


def _aic(y, yhat, n_param):
    resid = y - yhat
    n = len(y)
    sse = float(np.sum(resid**2))
    if sse <= 0:
        sse = 1e-12
    return n * np.log(sse / n) + 2 * n_param


def _r2(y, yhat):
    sst = float(np.sum((y - np.mean(y)) ** 2))
    if sst <= 0:
        return np.nan
    return 1.0 - float(np.sum((y - yhat) ** 2)) / sst


def ajuster_courbe(t, y):
    """Ajuste logistique et Gompertz, retient le meilleur par AIC."""
    t = np.asarray(t, float)
    y = np.asarray(y, float)
    a0 = max(float(np.nanmax(y)), 1e-9)
    resultats = {}
    essais = (
        ("logistique", logistique, [a0, 0.1, float(np.median(t))], 3),
        ("gompertz", gompertz, [a0, a0 / max(t.max(), 1.0), t.min()], 3),
    )
    for nom, f, p0, k in essais:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                popt, _ = curve_fit(
                    f,
                    t,
                    y,
                    p0=p0,
                    maxfev=40000,
                    bounds=(
                        [1e-9, 1e-9, -200.0],
                        [50 * a0 + 1.0, np.inf, 400.0],
                    ),
                )
            yhat = f(t, *popt)
            resultats[nom] = {
                "popt": popt,
                "aic": _aic(y, yhat, k),
                "r2": _r2(y, yhat),
            }
        except Exception:
            continue
    if not resultats:
        return {
            "modele": None,
            "amplitude_fit": np.nan,
            "taux_fit": np.nan,
            "t_demi_fit": np.nan,
            "lag_fit": np.nan,
            "r2_fit": np.nan,
        }
    nom = min(resultats, key=lambda n: resultats[n]["aic"])
    popt = resultats[nom]["popt"]
    if nom == "logistique":
        amplitude, k, t50 = popt
        # pente maximale d'une logistique : A*k/4, atteinte en t50
        taux, t_demi, lag = amplitude * k / 4.0, t50, t50 - 2.0 / k
    else:
        amplitude, mu, lam = popt
        taux, lag = mu, lam
        # y = A/2  =>  t = lam + (1 - ln(ln 2)) * A / (mu * e)
        t_demi = (
            lam + (1.0 - np.log(np.log(2.0))) * amplitude / (E * mu)
            if mu > 0
            else np.nan
        )
    return {
        "modele": nom,
        "amplitude_fit": float(amplitude),
        "taux_fit": float(taux),
        "t_demi_fit": float(t_demi),
        "lag_fit": float(lag),
        "r2_fit": float(resultats[nom]["r2"]),
    }


# --- descripteurs par puits ------------------------------------------------


def _lisser(y):
    n = len(y)
    fen = min(11, n if n % 2 == 1 else n - 1)
    if fen < 5:
        return np.asarray(y, float)
    return savgol_filter(np.asarray(y, float), fen, 2)


def descripteurs_puits(sous: pd.DataFrame, fenetre_pente_h: float = 24.0) -> dict:
    """Descripteurs d'un puits (table triée par `heures`)."""
    sous = sous.sort_values("heures")
    t = sous["heures"].to_numpy(float)
    gcu = sous["gcu"].to_numpy(float)
    conf = sous["confluence"].to_numpy(float)

    fond = gcu[0]
    gcu_c = np.clip(gcu - fond, 0.0, None)
    conf_s = np.clip(conf, 1e-3, None)
    norm = gcu_c / conf_s

    gcu_lisse = _lisser(gcu_c)
    norm_lisse = _lisser(norm)

    # pente initiale : regression log-lineaire sur la premiere fenetre
    masque = t <= fenetre_pente_h
    y_init = gcu_c[masque]
    pente = np.nan
    if masque.sum() >= 4 and np.all(np.isfinite(y_init)):
        yy = np.log(np.clip(y_init, 1.0, None))
        pente = float(np.polyfit(t[masque], yy, 1)[0])

    fit = ajuster_courbe(t, gcu_c)
    fit_conf = ajuster_courbe(t, np.clip(conf - conf[0], 0.0, None))

    # temps au demi-plateau, lu directement sur la courbe lissee
    plateau = float(np.max(gcu_lisse))
    t_demi_obs = np.nan
    if plateau > 0:
        idx = np.argmax(gcu_lisse >= plateau / 2.0)
        t_demi_obs = float(t[idx])

    return {
        "fond_gcu": float(fond),
        "auc_gcu": float(np.trapezoid(gcu_c, t)),
        "auc_norm": float(np.trapezoid(norm, t)),
        "plateau": plateau,
        "plateau_norm": float(np.max(norm_lisse)),
        "gcu_fin": float(gcu_c[-1]),
        "norm_fin": float(norm[-1]),
        "pente_initiale": pente,
        "t_demi_obs": t_demi_obs,
        "confluence_t0": float(conf[0]),
        "confluence_fin": float(conf[-1]),
        "taux_croissance": fit_conf["taux_fit"],
        "duree_h": float(t[-1]),
        **fit,
    }


def table_puits(long: pd.DataFrame) -> pd.DataFrame:
    """Un enregistrement par (lignée, puits), avec toxicité et normalisations."""
    lignes = []
    cles = ["lignee", "puits", "ligne", "colonne", "condition", "espece", "pH",
            "molarite", "lnp_plan"]
    for (lignee, puits), sous in long.groupby(["lignee", "puits"], sort=False):
        meta = {c: sous[c].iloc[0] for c in cles}
        lignes.append({**meta, **descripteurs_puits(sous)})
    tab = pd.DataFrame(lignes)

    # --- toxicite -----------------------------------------------------------
    # La confluence finale absolue n'est pas comparable d'un puits a l'autre :
    # les puits Media ont ete ensemences plus clairsemes (t0 ~10 % contre
    # ~15 % pour le plan), si bien qu'un indice fonde sur la confluence finale
    # brute donne des toxicites negatives absurdes. On rapporte donc la
    # *croissance* (confluence finale / confluence initiale) a celle des puits
    # Media de la meme plaque.
    tab["croissance"] = tab["confluence_fin"] / tab["confluence_t0"].clip(lower=1e-3)
    ref = (
        tab[tab["condition"] == "Media"]
        .groupby("lignee")[["croissance", "confluence_fin"]]
        .median()
        .rename(columns={"croissance": "croissance_media",
                         "confluence_fin": "confluence_media"})
    )
    tab = tab.merge(ref, on="lignee", how="left")
    tab["tox"] = 1.0 - tab["croissance"] / tab["croissance_media"]
    #: variante naive, conservee pour montrer pourquoi elle est ecartee
    tab["tox_confluence_absolue"] = 1.0 - tab["confluence_fin"] / tab["confluence_media"]

    # --- normalisation inter-lignees : mediane des 24 conditions du plan
    ref_plan = (
        tab[tab["lnp_plan"]]
        .groupby("lignee")["auc_norm"]
        .median()
        .rename("auc_norm_plaque")
    )
    tab = tab.merge(ref_plan, on="lignee", how="left")
    tab["auc_norm_rel"] = tab["auc_norm"] / tab["auc_norm_plaque"]
    tab["log_auc_norm"] = np.log10(np.clip(tab["auc_norm"], 1e-9, None))

    # --- densite de semis : ecart a la mediane de plaque a t0
    med_t0 = tab.groupby("lignee")["confluence_t0"].transform("median")
    tab["semis_ecart"] = tab["confluence_t0"] / med_t0
    tab["semis_suspect"] = (tab["semis_ecart"] < 0.6) | (tab["semis_ecart"] > 1.6)
    return tab


def table_conditions(puits: pd.DataFrame) -> pd.DataFrame:
    """Agrégation par (lignée, condition) : moyenne, CV technique."""
    cibles = [
        "auc_norm", "auc_gcu", "plateau", "plateau_norm", "pente_initiale",
        "t_demi_obs", "taux_fit", "lag_fit", "tox", "confluence_fin",
        "auc_norm_rel", "log_auc_norm",
    ]
    agg = {c: ["mean", "std"] for c in cibles}
    out = puits.groupby(["lignee", "condition"]).agg(agg)
    out.columns = [f"{a}_{b}" for a, b in out.columns]
    meta = puits.groupby(["lignee", "condition"])[
        ["espece", "pH", "molarite", "lnp_plan"]
    ].first()
    out = meta.join(out).reset_index()
    out["cv_auc_norm"] = out["auc_norm_std"] / out["auc_norm_mean"]
    return out
