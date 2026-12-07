"""GP à moyenne a priori issue du modèle global, résidu local (tampon) + résidu lipidique.

Modèle de la grandeur ``y`` (TE en log10 ou toxicité) pour une condition ``x = (tampon, lipides)`` ::

    y(x) = h(x)ᵀ β  +  r_tampon(x_tampon)  +  r_lipides(x_lipides)  +  bruit(x)

* ``h(x) = [1, f_G(x)]`` pour ``lion_recalage`` (f_G : classement prédit par le modèle global, tampon fixé) ;
  ``h(x) = [1, f_G(x), pH, log10 mM, acétate]`` pour ``rf_ridge`` (les trois derniers termes forment le « ridge local »
  sur le tampon : régression linéaire à a priori gaussien) ;
* ``β`` est **intégré** (a priori gaussien) : la pente ``b`` de f_G démarre à sa valeur calibrée hors publication et se
  corrige dès que des mesures avec lipides différents existent (c'est le ré-ajustement « actif » de la confiance dans le
  global) ; son incertitude se propage aux prédictions ;
* ``r_tampon`` : Matérn 5/2 ARD sur (pH, log10 mM, acétate), hyperparamètres par maximum de vraisemblance ;
* ``r_lipides`` : Matérn 5/2 isotrope sur les coordonnées lipidiques, hyperparamètres **fixés** (aucune mesure locale ne
  varie les lipides : ils ne sont pas identifiables) ; son amplitude est l'écart-type résiduel du global hors publication ;
* bruit connu par condition (lot + technique), comme à l'approche 1.

Interface identique à :class:`bo_gp.ModeleGP` : l'acquisition (EI contraint, exploration, fantômes) est réutilisée telle quelle.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import norm

from bo2_config import ConfigGlobal, ConfigLipides
from bo2_espace import coordonnees_lipides
from bo2_global import ModeleGlobal
from bo_config import ConfigObjectif
from bo_espace import matrice_X
from bo_gp import ModeleGP

_S5 = np.sqrt(5.0)


def _matern52(r):
    return (1.0 + _S5 * r + 5.0 / 3.0 * r ** 2) * np.exp(-_S5 * r)


def _dist(A, B, ell):
    d = (A[:, None, :] - B[None, :, :]) / np.asarray(ell, float)
    return np.sqrt((d ** 2).sum(axis=2))


class _GPBase:
    """GP à fonction de base gaussienne : noyau tampon (ajusté) + noyau lipides (fixé) + bruit connu."""

    BORNES = [(-4.0, 1.0), (np.log(0.3), np.log(20.0)), (np.log(0.05), np.log(5.0)), (np.log(0.2), np.log(50.0))]

    def __init__(self, Xb, Xl, H, y, var, beta0, B, s_l, ell_l, theta=None, graine=0, n_restarts=8):
        self.Xb, self.Xl, self.H = np.asarray(Xb, float), np.asarray(Xl, float), np.asarray(H, float)
        self.y, self.var = np.asarray(y, float), np.asarray(var, float)
        self.beta0, self.B, self.s_l, self.ell_l = np.asarray(beta0, float), np.asarray(B, float), float(s_l), float(ell_l)
        if theta is None:
            theta = self._optimiser(graine, n_restarts)
        self.theta = np.asarray(theta, float)
        self._factoriser()

    # ---- noyaux ---------------------------------------------------------------------------------------
    def _K(self, Xb1, Xl1, Xb2, Xl2, theta):
        s_b, ell = np.exp(theta[0]), np.exp(theta[1:4])
        Kb = s_b ** 2 * _matern52(_dist(Xb1, Xb2, ell))
        Kl = self.s_l ** 2 * _matern52(_dist(Xl1, Xl2, np.full(Xl1.shape[1], self.ell_l)))
        return Kb + Kl

    def _Ky(self, theta):
        return self._K(self.Xb, self.Xl, self.Xb, self.Xl, theta) + np.diag(self.var) + self.H @ self.B @ self.H.T

    def _nll(self, theta):
        try:
            L = np.linalg.cholesky(self._Ky(theta) + 1e-9 * np.eye(len(self.y)))
        except np.linalg.LinAlgError:
            return 1e10
        r = self.y - self.H @ self.beta0
        a = np.linalg.solve(L, r)
        return 0.5 * float(a @ a) + float(np.log(np.diag(L)).sum())

    def _optimiser(self, graine, n_restarts):
        rng = np.random.default_rng(graine)
        meilleur = None
        for k in range(n_restarts + 1):
            t0 = np.array([np.log(0.3), np.log(1.0), np.log(0.3), np.log(1.0)]) if k == 0 else \
                np.array([rng.uniform(lo, hi) for lo, hi in self.BORNES])
            r = minimize(self._nll, t0, method="L-BFGS-B", bounds=self.BORNES)
            if meilleur is None or r.fun < meilleur.fun:
                meilleur = r
        return meilleur.x

    def _factoriser(self):
        self.L = np.linalg.cholesky(self._Ky(self.theta) + 1e-9 * np.eye(len(self.y)))
        self.alpha = np.linalg.solve(self.L.T, np.linalg.solve(self.L, self.y - self.H @ self.beta0))

    # ---- prédiction ---------------------------------------------------------------------------------------
    def predire(self, Xb, Xl, H):
        Xb, Xl, H = np.asarray(Xb, float), np.asarray(Xl, float), np.asarray(H, float)
        Ks = self._K(Xb, Xl, self.Xb, self.Xl, self.theta) + H @ self.B @ self.H.T
        mu = H @ self.beta0 + Ks @ self.alpha
        v = np.linalg.solve(self.L, Ks.T)
        prior = np.diag(self._K(Xb, Xl, Xb, Xl, self.theta)) if len(Xb) < 1500 else \
            np.array([self._K(Xb[i:i + 1], Xl[i:i + 1], Xb[i:i + 1], Xl[i:i + 1], self.theta)[0, 0] for i in range(len(Xb))])
        prior = prior + np.einsum("ij,jk,ik->i", H, self.B, H)
        var = prior - (v ** 2).sum(axis=0)
        return mu, np.sqrt(np.clip(var, 1e-12, None))

    def echantillon(self, Xb, Xl, H, rng):
        """Un tirage conjoint de la loi a posteriori (fonction latente) aux points demandés."""
        Xb, Xl, H = np.asarray(Xb, float), np.asarray(Xl, float), np.asarray(H, float)
        Ks = self._K(Xb, Xl, self.Xb, self.Xl, self.theta) + H @ self.B @ self.H.T
        mu = H @ self.beta0 + Ks @ self.alpha
        v = np.linalg.solve(self.L, Ks.T)
        cov = self._K(Xb, Xl, Xb, Xl, self.theta) + H @ self.B @ H.T - v.T @ v
        cov = 0.5 * (cov + cov.T) + 1e-8 * np.eye(len(mu))
        return rng.multivariate_normal(mu, cov)

    def avec_points(self, Xb, Xl, H, y, var):
        return _GPBase(np.vstack([self.Xb, Xb]), np.vstack([self.Xl, Xl]), np.vstack([self.H, H]),
                       np.r_[self.y, y], np.r_[self.var, var], self.beta0, self.B, self.s_l, self.ell_l, theta=self.theta)

    def pente_posterieure(self):
        """Posterior de β (moyenne, écart-type) : ce que les données disent de la pente du global."""
        # a posteriori exact : (B⁻¹ + Hᵀ K⁻¹ H)⁻¹ avec K = Ky sans le terme H B Hᵀ
        K =self.L @ self.L.T - self.H @ self.B @ self.H.T
        Kinv_H = np.linalg.solve(K + 1e-9 * np.eye(len(K)), self.H)
        prec = np.linalg.inv(self.B) + self.H.T @ Kinv_H
        cov = np.linalg.inv(prec)
        moy = cov @ (np.linalg.solve(self.B, self.beta0) + self.H.T @ np.linalg.solve(K + 1e-9 * np.eye(len(K)), self.y))
        return moy, np.sqrt(np.diag(cov))


class ModeleGPGlobal(ModeleGP):
    """TE = a + b·f_G(lipides) [+ ridge tampon] + résidus ; toxicité = constante + résidus (le global ne prédit pas la toxicité)."""

    def __init__(self, cond: pd.DataFrame, cfg_obj: ConfigObjectif, sd_tech: dict, glob: ModeleGlobal, cfg_glob: ConfigGlobal,
                 cfg_lip: ConfigLipides, graine: int = 0, n_restarts: int = 8):
        self.cond = cond.reset_index(drop=True).copy()
        self.cfg = cfg_obj.valider()
        self.sd_tech, self.glob, self.cfg_glob, self.cfg_lip = sd_tech, glob, cfg_glob, cfg_lip
        self.prior_effets = cfg_glob.modele == "prior_effets"
        self.echelle = cfg_glob.echelle_log10_par_z
        n = self.cond["n_puits"].to_numpy(float)
        self.var_te = self.cfg.sd_lot ** 2 + sd_tech["y"] ** 2 / n
        self.var_tox = self.cfg.sd_lot_tox ** 2 + sd_tech["tox"] ** 2 / n
        ridge = cfg_glob.modele == "rf_ridge"
        self.ridge = ridge
        moy_y = float(self.cond["y"].mean())
        if self.prior_effets:
            # a priori d'effets : TE = a + pentes (lipide ionisable, helper, PEG) × écart à la formulation McGill + résidus.
            # Pentes = méta-analyse des effets par ensembles appariés (LNPDB, z par publication) ; variance a priori = erreur-type²
            # + τ² (hétérogénéité entre publications : on prédit pour un nouveau laboratoire), convertie en log10 par l'échelle.
            import json
            from pathlib import Path
            chemin = Path(cfg_glob.fichier_priors) if cfg_glob.fichier_priors else \
                Path(__file__).resolve().parent.parent / "donnees" / "priors_effets.json"
            pri = json.loads(chemin.read_text(encoding="utf-8"))["TE"]
            noms = ("IL_molratio", "HL_molratio", "PEG_molratio")
            self.pentes_z = np.array([pri[k]["mu"] for k in noms])
            sd_z = np.array([np.hypot(pri[k]["se"], pri[k]["tau"]) for k in noms]) * cfg_glob.incertitude_pente_rel
            self.cal = {"pente_z": float("nan"), "sd_residu_z": cfg_glob.sd_residu_prior_z, "rho_intra": float("nan"),
                        "modele": "prior_effets"}
            self.beta0_te = np.r_[moy_y, self.pentes_z * self.echelle]
            self.B_te = np.diag(np.r_[1.0, (sd_z * self.echelle) ** 2])
            self.f_ref = 0.0
        else:
            cal = glob.calibrer()
            self.cal = cal
            # a priori sur β : [1, f_G(, pH, log mM, acétate)]
            b0 = max(cal["pente_z"], 0.0) * self.echelle
            sd_b = cfg_glob.incertitude_pente_rel * max(b0, 0.05 * self.echelle)
            self.beta0_te = np.array([moy_y, b0] + ([0.0, 0.0, 0.0] if ridge else []))
            self.B_te = np.diag([1.0, sd_b ** 2] + ([0.5 ** 2, 1.0 ** 2, 0.3 ** 2] if ridge else []))
        self.beta0_tx = np.array([float(self.cond["tox"].mean())])
        self.B_tx = np.diag([0.5 ** 2])
        self.s_l_te = cfg_glob.amplitude_residu_rel * self.cal["sd_residu_z"] * self.echelle
        self.s_l_tx = cfg_glob.sd_tox_lipides
        if not self.prior_effets:
            # f_G de référence (centrage) : composition McGill, tampon acétate
            ref = pd.DataFrame([{**cfg_lip.valeurs_fixes}])
            self.f_ref = float(glob.predire(ref)[0])
        Xb, Xl, H_te = self._entrees(self.cond)
        self.te = _GPBase(Xb, Xl, H_te, self.cond["y"], self.var_te, self.beta0_te, self.B_te, self.s_l_te,
                          cfg_glob.longueur_lipides, graine=graine, n_restarts=n_restarts)
        self.tox = _GPBase(Xb, Xl, np.ones((len(Xb), 1)), self.cond["tox"], self.var_tox, self.beta0_tx, self.B_tx,
                           self.s_l_tx, cfg_glob.longueur_lipides, graine=graine, n_restarts=n_restarts)

    # ---- entrées ----------------------------------------------------------------------------------------
    def _entrees(self, d: pd.DataFrame):
        Xb = matrice_X(d)
        Xl = coordonnees_lipides(d, self.cfg_lip)
        if self.prior_effets:
            ref = self.cfg_lip.valeurs_fixes
            ecarts = np.column_stack([(d["pct_IL"].to_numpy(float) - float(ref["pct_IL"])) / 5.0,
                                      (d["pct_HL"].to_numpy(float) - float(ref["pct_HL"])) / 5.0,
                                      (d["pct_PEG"].to_numpy(float) - float(ref["pct_PEG"])) / 1.0])
            return Xb, Xl, np.column_stack([np.ones(len(d)), ecarts])
        f = self.glob.predire(d) - self.f_ref
        H = [np.ones(len(d)), f]
        if self.ridge:
            H += [Xb[:, 0] - 4.5, Xb[:, 1] - np.log10(50.0), Xb[:, 2] - 0.5]
        return Xb, Xl, np.column_stack(H)

    def predire(self, d: pd.DataFrame) -> pd.DataFrame:
        Xb, Xl, H = self._entrees(d)
        mu, sd = self.te.predire(Xb, Xl, H)
        mt, st = self.tox.predire(Xb, Xl, np.ones((len(d), 1)))
        out = d.copy()
        out["mu"], out["sd"], out["mu_tox"], out["sd_tox"] = mu, sd, mt, st
        out["f_global"] = (H[:, 1:] @ self.pentes_z) if self.prior_effets else H[:, 1]
        out["p_faisable"] = norm.cdf((self.cfg.seuil_tox - mt) / np.clip(st, 1e-9, None))
        return out

    def avec_fantomes(self, pts: pd.DataFrame, n_puits: int = 3) -> "ModeleGPGlobal":
        p = self.predire(pts)
        Xb, Xl, H = self._entrees(pts)
        m = object.__new__(ModeleGPGlobal)
        m.__dict__.update(self.__dict__)
        v_te = self.cfg.sd_lot ** 2 + self.sd_tech["y"] ** 2 / n_puits
        v_tx = self.cfg.sd_lot_tox ** 2 + self.sd_tech["tox"] ** 2 / n_puits
        m.te = self.te.avec_points(Xb, Xl, H, p["mu"].to_numpy(), np.full(len(pts), v_te))
        m.tox = self.tox.avec_points(Xb, Xl, np.ones((len(pts), 1)), p["mu_tox"].to_numpy(), np.full(len(pts), v_tx))
        return m

    # ---- diagnostics ----------------------------------------------------------------------------------------
    def hyperparametres(self) -> dict:
        def lire(g, s_l):
            t = np.exp(g.theta)
            return {"amplitude_tampon": float(t[0]), "longueur_pH": float(t[1]), "longueur_log_molarite": float(t[2]),
                    "longueur_espece": float(t[3]), "amplitude_residu_lipides (fixe)": float(s_l)}
        b, sb = self.te.pente_posterieure()
        if self.prior_effets:
            return {"TE": lire(self.te, self.s_l_te), "tox": lire(self.tox, self.s_l_tx),
                    "pente_global_a_priori (log10 par z)": float(self.beta0_te[3]),           # PEG
                    "pente_global_a_posteriori (log10 par z)": float(b[3]), "pente_sd_a_posteriori": float(sb[3]),
                    "pentes_a_priori (IL, helper, PEG ; log10)": [float(v) for v in self.beta0_te[1:]],
                    "pentes_a_posteriori (IL, helper, PEG ; log10)": [float(v) for v in b[1:]],
                    "sd_a_posteriori": [float(v) for v in sb[1:]]}
        return {"TE": lire(self.te, self.s_l_te), "tox": lire(self.tox, self.s_l_tx),
                "pente_global_a_priori (log10 par z)": float(self.beta0_te[1]),
                "pente_global_a_posteriori (log10 par z)": float(b[1]), "pente_sd_a_posteriori": float(sb[1])}

    def validation_croisee(self) -> pd.DataFrame:
        Xb, Xl, H = self._entrees(self.cond)
        lignes = []
        for i in range(len(self.cond)):
            m = np.arange(len(self.cond)) != i
            for nom, gp, y, var, Hm, beta0, B, s_l in (
                    ("TE", self.te, self.cond["y"].to_numpy(), self.var_te, H, self.beta0_te, self.B_te, self.s_l_te),
                    ("tox", self.tox, self.cond["tox"].to_numpy(), self.var_tox, np.ones((len(Xb), 1)), self.beta0_tx,
                     self.B_tx, self.s_l_tx)):
                g = _GPBase(Xb[m], Xl[m], Hm[m], y[m], var[m], beta0, B, s_l, self.cfg_glob.longueur_lipides, theta=gp.theta)
                mu, sd = g.predire(Xb[[i]], Xl[[i]], Hm[[i]])
                lignes.append({"condition": self.cond["condition"].iloc[i], "grandeur": nom, "observe": y[i],
                               "prediction": float(mu[0]), "sd_latent": float(sd[0]),
                               "sd_total": float(np.sqrt(sd[0] ** 2 + var[i])), "moyenne_reste": float(y[m].mean())})
        d = pd.DataFrame(lignes)
        d["z"] = (d["observe"] - d["prediction"]) / d["sd_total"]
        return d
