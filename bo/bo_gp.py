"""Processus gaussiens locaux : efficacité de transfection et toxicité, bruit connu par condition.

Un GP par lignée et par grandeur :

* ``TE``  : la métrique d'efficacité de transfection (log10), entrées (pH, log10 molarité, est_acétate) ;
* ``tox`` : la toxicité (1 − croissance / croissance du témoin Media).

Le bruit d'observation de chaque condition est **connu** et fixé (pas ajusté) :
``var_i = sd_lot² + sd_tech² / n_puits_i``. Le bruit de lot (variation entre deux productions identiques)
domine le bruit technique ; c'est lui qui limite ce que le modèle peut prédire (étape 01.1 : plafond de
Q² ≈ 0,64). Les hyperparamètres du noyau (variance du signal, longueurs de corrélation par entrée) sont
estimés par maximum de vraisemblance.

Un point « fantôme » (croyance du krigeage) permet de choisir un lot de conditions sans qu'elles se
ressemblent : on ajoute au modèle une mesure fictive égale à sa propre prédiction, avec les mêmes
hyperparamètres, ce qui réduit l'incertitude autour de ce point.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
from scipy.stats import norm
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import ConstantKernel, Matern

from bo_config import ConfigObjectif
from bo_espace import matrice_X


def _noyau():
    return ConstantKernel(1.0, (1e-2, 1e2)) * Matern(
        length_scale=[1.0, 0.3, 1.0], length_scale_bounds=[(0.3, 20.0), (0.05, 5.0), (0.2, 50.0)], nu=2.5)


class _GP:
    """GP sur une grandeur, cible standardisée, bruit par point connu."""

    def __init__(self, X, y, var_bruit, graine=0, n_restarts=10, noyau=None, optimiser=True):
        self.X, self.y, self.var = np.asarray(X, float), np.asarray(y, float), np.asarray(var_bruit, float)
        self.mu0, self.s0 = float(self.y.mean()), float(self.y.std() or 1.0)
        z = (self.y - self.mu0) / self.s0
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.gp = GaussianProcessRegressor(
                kernel=noyau if noyau is not None else _noyau(), alpha=self.var / self.s0 ** 2,
                normalize_y=False, n_restarts_optimizer=n_restarts if optimiser else 0,
                optimizer="fmin_l_bfgs_b" if optimiser else None, random_state=graine)
            self.gp.fit(self.X, z)

    def predire(self, X):
        m, s = self.gp.predict(np.asarray(X, float), return_std=True)
        return m * self.s0 + self.mu0, s * self.s0

    def avec_points(self, X_new, y_new, var_new):
        """Nouveau GP, mêmes hyperparamètres, données augmentées (mesures ou points fantômes)."""
        X = np.vstack([self.X, np.asarray(X_new, float)])
        y = np.r_[self.y, np.asarray(y_new, float)]
        v = np.r_[self.var, np.asarray(var_new, float)]
        return _GP(X, y, v, noyau=self.gp.kernel_, optimiser=False)


class ModeleGP:
    """Modèle local d'une lignée : TE et toxicité, probabilité de respecter la contrainte de survie."""

    def __init__(self, cond: pd.DataFrame, cfg_obj: ConfigObjectif, sd_tech: dict, graine: int = 0, n_restarts: int = 10):
        self.cond = cond.reset_index(drop=True).copy()
        self.cfg = cfg_obj.valider()
        self.sd_tech = sd_tech
        X = matrice_X(self.cond)
        n = self.cond["n_puits"].to_numpy(float)
        self.var_te = self.cfg.sd_lot ** 2 + sd_tech["y"] ** 2 / n
        self.var_tox = self.cfg.sd_lot_tox ** 2 + sd_tech["tox"] ** 2 / n
        self.te = _GP(X, self.cond["y"], self.var_te, graine, n_restarts)
        self.tox = _GP(X, self.cond["tox"], self.var_tox, graine, n_restarts)

    # ---- prédiction -------------------------------------------------------------------------
    def predire(self, d: pd.DataFrame) -> pd.DataFrame:
        X = matrice_X(d)
        mu, sd = self.te.predire(X)
        mt, st = self.tox.predire(X)
        out = d.copy()
        out["mu"], out["sd"], out["mu_tox"], out["sd_tox"] = mu, sd, mt, st
        out["p_faisable"] = norm.cdf((self.cfg.seuil_tox - mt) / np.clip(st, 1e-9, None))
        return out

    def meilleur_faisable(self) -> tuple[float, pd.Series | None]:
        """Meilleure moyenne a posteriori de la métrique parmi les conditions mesurées dont la survie est probable.

        On utilise la moyenne du modèle aux points mesurés plutôt que la valeur brute : celle-ci porte le bruit
        de lot (±0,22), qui ferait « battre » un record dû au hasard.
        """
        p = self.predire(self.cond)
        ok = p[p["p_faisable"] >= 0.5]
        base = ok if len(ok) else p
        i = base["mu"].idxmax()
        return float(base.loc[i, "mu"]), base.loc[i]

    def amelioration_esperee(self, d: pd.DataFrame, meilleur: float | None = None) -> pd.DataFrame:
        """Expected improvement contrainte : EI × probabilité de respecter la contrainte de survie."""
        meilleur = self.meilleur_faisable()[0] if meilleur is None else meilleur
        p = self.predire(d)
        sd = np.clip(p["sd"].to_numpy(), 1e-9, None)
        z = (p["mu"].to_numpy() - meilleur - self.cfg.xi) / sd
        ei = (p["mu"].to_numpy() - meilleur - self.cfg.xi) * norm.cdf(z) + sd * norm.pdf(z)
        p["ei"] = ei
        p["cei"] = ei * p["p_faisable"].to_numpy()
        p["score_exploration"] = p["sd"].to_numpy() * np.sqrt(p["p_faisable"].to_numpy())
        return p

    # ---- points fantômes ------------------------------------------------------------------------
    def avec_fantomes(self, pts: pd.DataFrame, n_puits: int = 3) -> "ModeleGP":
        """Modèle augmenté de mesures fictives égales à leur propre prédiction (croyance du krigeage)."""
        p = self.predire(pts)
        X = matrice_X(pts)
        m = object.__new__(ModeleGP)
        m.cond, m.cfg, m.sd_tech = self.cond, self.cfg, self.sd_tech
        m.var_te, m.var_tox = self.var_te, self.var_tox
        v_te = self.cfg.sd_lot ** 2 + self.sd_tech["y"] ** 2 / n_puits
        v_tx = self.cfg.sd_lot_tox ** 2 + self.sd_tech["tox"] ** 2 / n_puits
        m.te = self.te.avec_points(X, p["mu"].to_numpy(), np.full(len(pts), v_te))
        m.tox = self.tox.avec_points(X, p["mu_tox"].to_numpy(), np.full(len(pts), v_tx))
        return m

    # ---- diagnostics --------------------------------------------------------------------------------
    def hyperparametres(self) -> dict:
        def lire(g):
            k = g.gp.kernel_
            return {"variance_signal": float(k.k1.constant_value * g.s0 ** 2),
                    "longueur_pH": float(k.k2.length_scale[0]), "longueur_log_molarite": float(k.k2.length_scale[1]),
                    "longueur_espece": float(k.k2.length_scale[2])}
        return {"TE": lire(self.te), "tox": lire(self.tox)}

    def validation_croisee(self) -> pd.DataFrame:
        """Leave-one-condition-out à hyperparamètres fixés : prédiction, incertitude, écart standardisé."""
        X = matrice_X(self.cond)
        lignes = []
        for i in range(len(self.cond)):
            m = np.arange(len(self.cond)) != i
            for nom, gp, y, var in (("TE", self.te, self.cond["y"].to_numpy(), self.var_te),
                                    ("tox", self.tox, self.cond["tox"].to_numpy(), self.var_tox)):
                g = _GP(X[m], y[m], var[m], noyau=gp.gp.kernel_, optimiser=False)
                mu, sd = g.predire(X[[i]])
                lignes.append({"condition": self.cond["condition"].iloc[i], "grandeur": nom, "observe": y[i],
                               "prediction": float(mu[0]), "sd_latent": float(sd[0]),
                               "sd_total": float(np.sqrt(sd[0] ** 2 + var[i])),
                               "moyenne_reste": float(y[m].mean())})
        d = pd.DataFrame(lignes)
        d["z"] = (d["observe"] - d["prediction"]) / d["sd_total"]
        return d

    def resume_validation(self) -> pd.DataFrame:
        d = self.validation_croisee()
        out = []
        for nom, s in d.groupby("grandeur"):
            press = float(((s["observe"] - s["prediction"]) ** 2).sum())
            sst = float(((s["observe"] - s["moyenne_reste"]) ** 2).sum())
            out.append({"grandeur": nom, "Q2_LOO": 1 - press / sst, "RMSE_LOO": float(np.sqrt(press / len(s))),
                        "MAE_LOO": float((s["observe"] - s["prediction"]).abs().mean()),
                        "couverture_90": float((s["z"].abs() <= 1.645).mean()), "z_moyen_abs": float(s["z"].abs().mean())})
        return pd.DataFrame(out)
