"""Espace de conception et processus gaussien pour un nombre quelconque de paramètres.

Les modules ``bo_*`` de l'étape 05 ne connaissent que trois entrées : pH, log10 de la molarité et
« est-ce de l'acétate ». C'est exactement ce qu'il faut pour le projet McGill de l'étape 01.1, et
l'application **utilise ce code tel quel** dans ce cas (voir :func:`construire`), pour que les
résultats restent identiques à ceux du notebook.

Dès qu'un projet fait varier autre chose — rapports lipidiques, lipide ionisable, TFR, FRR, N/P… —
il faut un espace et un noyau génériques. C'est ce que fournit ce module, en reprenant les mêmes
principes :

* chaque paramètre est encodé sur une échelle où « 1 » vaut un écart notable (``Parametre.echelle``) :
  un paramètre catégoriel devient un bloc indicateur, un paramètre « log » passe par log10 ;
* le noyau est un Matérn 5/2 ARD sur ces coordonnées ;
* le bruit d'observation reste **connu** et fixé : ``sd_lot² + sd_tech² / n_puits`` ;
* l'acquisition (``bo_acquisition.proposer``), les points fantômes et le plan de plaque sont ceux de
  l'étape 05 : ce module n'expose que l'interface qu'ils attendent (``colonnes``, ``candidats``,
  ``distances``, ``cfg.distance_min``).
"""
from __future__ import annotations

import warnings

import chemins  # noqa: F401
import numpy as np
import pandas as pd
from scipy.stats import norm
from sklearn.gaussian_process.kernels import ConstantKernel, Matern

import parametres as P
from bo_config import ConfigEspace, ConfigObjectif
from bo_espace import EspaceConception
from bo_gp import ModeleGP, _GP

#: nombre de points par axe continu selon le nombre d'axes (la grille candidate reste raisonnable)
POINTS_PAR_AXE = {1: 81, 2: 21, 3: 11, 4: 7}
MAX_CANDIDATS = 6000


# ---------------------------------------------------------------------------------------------------
#  encodage
# ---------------------------------------------------------------------------------------------------
class Encodeur:
    """Conditions -> coordonnées numériques, une échelle par paramètre.

    L'encodage porte sur **tous** les paramètres qui varient dans les données du projet, pas seulement
    sur les axes choisis : le modèle apprend de toutes les mesures disponibles, même celles d'un
    paramètre que l'utilisateur a décidé de figer pour la prochaine plaque.
    """

    def __init__(self, noms: list[str], conditions: pd.DataFrame, registre: P.Registre | None = None):
        self.registre = registre or P.BASE
        self.noms = list(noms)
        self.categories: dict[str, list] = {}
        for n in self.noms:
            if not self.registre.par_nom[n].numerique:
                self.categories[n] = [str(v) for v in
                                      self.registre.valeurs_distinctes(conditions, n)] or ["?"]

    @property
    def dimensions(self) -> list[str]:
        d = []
        for n in self.noms:
            if n in self.categories:
                d += [f"{n}={c}" for c in self.categories[n]]
            else:
                d.append(n)
        return d

    def __call__(self, d: pd.DataFrame) -> np.ndarray:
        cols = []
        for n in self.noms:
            p = self.registre.par_nom[n]
            if n in self.categories:
                v = d[n].astype(object).where(d[n].notna(), "?").astype(str).to_numpy()
                # bloc indicateur : deux catégories différentes sont à distance `echelle`
                bloc = np.column_stack([(v == c).astype(float) for c in self.categories[n]])
                cols.append(bloc / (np.sqrt(2.0) * p.echelle))
            else:
                x = pd.to_numeric(d[n], errors="coerce").to_numpy(float)
                if p.type == "log":
                    x = np.log10(np.clip(x, 1e-9, None))
                milieu = np.nanmedian(x) if np.isfinite(x).any() else 0.0
                x = np.where(np.isfinite(x), x, milieu)
                cols.append((x / p.echelle).reshape(-1, 1))
        return np.hstack(cols) if cols else np.zeros((len(d), 1))


# ---------------------------------------------------------------------------------------------------
#  espace
# ---------------------------------------------------------------------------------------------------
class EspaceGenerique:
    """Grille de conditions candidates sur les axes choisis, les autres paramètres étant figés."""

    def __init__(self, axes: list[str], conditions: pd.DataFrame, reference: dict | None = None,
                 bornes: dict | None = None, distance_min: float = 0.5,
                 registre: P.Registre | None = None):
        self.registre = registre or P.BASE
        noms = self.registre.noms
        self.axes = [a for a in axes if a in self.registre.par_nom]
        self.conditions = conditions
        self.varies = [n for n in noms if len(self.registre.valeurs_distinctes(conditions, n)) >= 2]
        # le modèle encode les paramètres variés + les axes demandés (un axe peut être figé dans les données)
        self.noms_modele = sorted(set(self.varies) | set(self.axes), key=noms.index) or list(self.axes)
        self.encodeur = Encodeur(self.noms_modele, conditions, self.registre)
        self.reference = dict(reference or self._reference_auto())
        self.bornes = dict(bornes or {})
        self.colonnes = [n for n in noms if n in set(self.noms_modele) | set(self.reference)]
        self.cfg = ConfigEspace()
        self.cfg.distance_min = distance_min

    # ---- valeurs figées -------------------------------------------------------------------------
    def _reference_auto(self) -> dict:
        """Valeur la plus fréquente de chaque paramètre : la formulation « habituelle ».

        **Tous** les paramètres y figurent, axes compris. Les axes sont évidemment remplacés par la
        grille dans :meth:`candidats`, mais une carte ne fait varier que deux axes à la fois : les
        autres ont besoin d'une valeur, sans quoi le modèle recevrait des NaN.
        """
        ref = {}
        for n in self.registre.noms:
            vals = self.registre.valeurs_distinctes(self.conditions, n)
            if not vals:
                ref[n] = self.registre.par_nom[n].defaut
            else:
                s = self.conditions[n].dropna()
                ref[n] = s.mode().iloc[0] if len(s) else vals[0]
        return ref

    def _bornes(self, nom: str) -> tuple[float, float]:
        if nom in self.bornes:
            return tuple(self.bornes[nom])
        vals = [float(v) for v in self.registre.valeurs_distinctes(self.conditions, nom)]
        if len(vals) >= 2:
            return min(vals), max(vals)
        p = self.registre.par_nom[nom]
        return tuple(p.bornes) if p.bornes else (0.0, 1.0)

    def _valeurs_axe(self, nom: str, n_points: int) -> list:
        p = self.registre.par_nom[nom]
        if not p.numerique:
            vals = [str(v) for v in self.registre.valeurs_distinctes(self.conditions, nom)]
            return vals or ([str(x) for x in p.choix] if p.choix else ["?"])
        lo, hi = self._bornes(nom)
        if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
            return [lo]
        if p.type == "log":
            return list(np.geomspace(max(lo, 1e-6), hi, n_points))
        return list(np.linspace(lo, hi, n_points))

    def especes(self) -> list[str]:
        """Compatibilité avec les figures de l'étape 05 (une ligne de cartes par espèce)."""
        v = [str(x) for x in self.registre.valeurs_distinctes(self.conditions, "espece")]
        return v or [str(self.reference.get("espece", "acetate"))]

    def axes_continus(self) -> list[str]:
        return [a for a in self.axes if self.registre.par_nom[a].numerique]

    def axes_categoriels(self) -> list[str]:
        return [a for a in self.axes if not self.registre.par_nom[a].numerique]

    def n_continus(self) -> int:
        return len(self.axes_continus())

    # ---- candidats ------------------------------------------------------------------------------
    def candidats(self, n_points: int | None = None) -> pd.DataFrame:
        continus = self.axes_continus()
        n = n_points or POINTS_PAR_AXE.get(len(continus), 5)
        while True:
            grilles = [self._valeurs_axe(a, n) for a in self.axes]
            total = int(np.prod([len(g) for g in grilles])) if grilles else 0
            if total <= MAX_CANDIDATS or n <= 3 or not continus:
                break
            n -= 2
        if not grilles:
            return pd.DataFrame(columns=self.colonnes + ["hors_domaine"])
        maille = np.meshgrid(*[np.arange(len(g)) for g in grilles], indexing="ij")
        lignes = {a: [grilles[k][i] for i in maille[k].ravel()] for k, a in enumerate(self.axes)}
        d = pd.DataFrame(lignes)
        for nom in self.colonnes:
            if nom not in d.columns:
                d[nom] = self.reference.get(nom, self.registre.par_nom[nom].defaut)
        d["hors_domaine"] = self._hors_domaine(d)
        return d[self.colonnes + ["hors_domaine"]].reset_index(drop=True)

    def _hors_domaine(self, d: pd.DataFrame) -> np.ndarray:
        """Hors de l'enveloppe des valeurs déjà mesurées : le modèle y extrapole."""
        hors = np.zeros(len(d), bool)
        for nom in self.axes:
            vals = self.registre.valeurs_distinctes(self.conditions, nom)
            if not vals:
                hors |= True
                continue
            if self.registre.par_nom[nom].numerique:
                lo, hi = min(map(float, vals)), max(map(float, vals))
                x = pd.to_numeric(d[nom], errors="coerce").to_numpy(float)
                hors |= (x < lo - 1e-9) | (x > hi + 1e-9)
            else:
                hors |= ~d[nom].astype(str).isin([str(v) for v in vals]).to_numpy()
        return hors

    # ---- distances ------------------------------------------------------------------------------
    def distances(self, a: pd.DataFrame, b: pd.DataFrame) -> np.ndarray:
        if len(a) == 0 or len(b) == 0:
            return np.full((len(a), len(b)), np.inf)
        xa, xb = self.encodeur(a), self.encodeur(b)
        return np.sqrt(np.clip(((xa[:, None, :] - xb[None, :, :]) ** 2).sum(axis=2), 0, None))

    # ---- description ----------------------------------------------------------------------------
    def decrire(self) -> str:
        bouts = []
        for a in self.axes:
            p = self.registre.par_nom[a]
            if p.numerique:
                lo, hi = self._bornes(a)
                bouts.append(f"{p.libelle} : {lo:g}–{hi:g}" + (f" {p.unite}" if p.unite else ""))
            else:
                bouts.append(f"{p.libelle} : " + " / ".join(self.registre.libelle_valeur(a, v) for v in self._valeurs_axe(a, 0)))
        figes = [f"{self.registre.par_nom[n].libelle} FIXE = {self.registre.libelle_valeur(n, self.reference[n])}"
                 for n in self.noms_modele if n not in self.axes and self.reference.get(n) is not None]
        return " | ".join(bouts + figes) if (bouts or figes) else "aucun axe"


# ---------------------------------------------------------------------------------------------------
#  processus gaussien générique
# ---------------------------------------------------------------------------------------------------
def _noyau(n_dim: int):
    return ConstantKernel(1.0, (1e-2, 1e2)) * Matern(
        length_scale=np.ones(n_dim), length_scale_bounds=[(0.15, 25.0)] * n_dim, nu=2.5)


class ModeleGPGenerique(ModeleGP):
    """Même modèle que ``bo_gp.ModeleGP``, mais sur les coordonnées de :class:`Encodeur`.

    Deux processus gaussiens (efficacité de transfection, toxicité), bruit d'observation connu par
    condition, hyperparamètres estimés par maximum de vraisemblance.
    """

    def __init__(self, cond: pd.DataFrame, cfg_obj: ConfigObjectif, sd_tech: dict, encodeur: Encodeur,
                 graine: int = 0, n_restarts: int = 8):
        self.encodeur = encodeur
        self.cond = cond.reset_index(drop=True).copy()
        self.cfg = cfg_obj.valider()
        self.sd_tech = sd_tech
        X = self.encodeur(self.cond)
        n = self.cond["n_puits"].to_numpy(float)
        self.var_te = self.cfg.sd_lot ** 2 + sd_tech["y"] ** 2 / n
        self.var_tox = self.cfg.sd_lot_tox ** 2 + sd_tech["tox"] ** 2 / n
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.te = _GP(X, self.cond["y"], self.var_te, graine, n_restarts, noyau=_noyau(X.shape[1]))
            self.tox = _GP(X, self.cond["tox"], self.var_tox, graine, n_restarts, noyau=_noyau(X.shape[1]))

    # les méthodes de ModeleGP appellent matrice_X : on redirige vers l'encodeur
    def predire(self, d: pd.DataFrame) -> pd.DataFrame:
        X = self.encodeur(d)
        mu, sd = self.te.predire(X)
        mt, st = self.tox.predire(X)
        out = d.copy()
        out["mu"], out["sd"], out["mu_tox"], out["sd_tox"] = mu, sd, mt, st
        out["p_faisable"] = norm.cdf((self.cfg.seuil_tox - mt) / np.clip(st, 1e-9, None))
        return out

    def avec_fantomes(self, pts: pd.DataFrame, n_puits: int = 3) -> "ModeleGPGenerique":
        p = self.predire(pts)
        X = self.encodeur(pts)
        m = object.__new__(ModeleGPGenerique)
        m.cond, m.cfg, m.sd_tech, m.encodeur = self.cond, self.cfg, self.sd_tech, self.encodeur
        m.var_te, m.var_tox = self.var_te, self.var_tox
        v_te = self.cfg.sd_lot ** 2 + self.sd_tech["y"] ** 2 / n_puits
        v_tx = self.cfg.sd_lot_tox ** 2 + self.sd_tech["tox"] ** 2 / n_puits
        m.te = self.te.avec_points(X, p["mu"].to_numpy(), np.full(len(pts), v_te))
        m.tox = self.tox.avec_points(X, p["mu_tox"].to_numpy(), np.full(len(pts), v_tx))
        return m

    def hyperparametres(self) -> dict:
        dims = self.encodeur.dimensions

        def lire(g):
            k = g.gp.kernel_
            ls = np.atleast_1d(k.k2.length_scale)
            d = {"variance_signal": float(k.k1.constant_value * g.s0 ** 2)}
            d.update({f"longueur_{nom}": float(v) for nom, v in zip(dims, ls)})
            return d
        return {"TE": lire(self.te), "tox": lire(self.tox)}

    def validation_croisee(self) -> pd.DataFrame:
        X = self.encodeur(self.cond)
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


# ---------------------------------------------------------------------------------------------------
#  choix du moteur
# ---------------------------------------------------------------------------------------------------
def cas_etape_05(conditions: pd.DataFrame, registre: P.Registre) -> bool:
    """Vrai si le projet ne fait varier que ce que les modules ``bo_*`` savent traiter nativement.

    Dans ce cas on utilise le code de l'étape 05 sans rien changer, et les résultats de l'application
    sont exactement ceux du notebook.
    """
    varies = {n for n in registre.noms if len(registre.valeurs_distinctes(conditions, n)) >= 2}
    if not varies <= set(P.AXES_ETAPE_05):
        return False
    especes = {str(v) for v in registre.valeurs_distinctes(conditions, "espece")}
    return especes <= {"acetate", "citrate"} and len(registre.valeurs_distinctes(conditions, "molarite")) >= 1


def construire(conditions: pd.DataFrame, axes: list[str], cfg_obj: ConfigObjectif, sd_tech: dict,
               cfg_espace: ConfigEspace | None = None, graine: int = 0,
               registre: P.Registre | None = None) -> tuple:
    """(espace, modèle, moteur) adaptés aux données du projet.

    ``moteur`` vaut ``"etape05"`` (code du notebook, inchangé) ou ``"generique"``.
    """
    registre = registre or P.BASE
    if cas_etape_05(conditions, registre):
        cfg = cfg_espace or ConfigEspace()
        cfg.parametres_actifs = tuple(a for a in P.AXES_ETAPE_05 if a in axes) or P.AXES_ETAPE_05
        espace = EspaceConception(cfg.valider())
        modele = ModeleGP(conditions, cfg_obj, sd_tech, graine=graine)
        return espace, modele, "etape05"

    espace = EspaceGenerique(axes, conditions, registre=registre)
    modele = ModeleGPGenerique(conditions, cfg_obj, sd_tech, espace.encodeur, graine=graine)
    return espace, modele, "generique"
