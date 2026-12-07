"""Modèles entraînés sur la littérature, branchés sur le moteur de l'application.

Ce sont les modèles de l'approche 2 (notebook ``05_bayesian_optimisation_globale``). Un modèle global
(LNPDB + custom dataset) sert de **moyenne a priori** à un processus gaussien local ; il ne voit ni le
pH ni la molarité du tampon : il ne dit que comment les **lipides** (lipide ionisable, rapports
molaires) déplacent l'efficacité de transfection. Trois au choix :

* ``lion_recalage`` — arbres extrêmes sur variables LNPDB + empreintes LiON du lipide ionisable ;
* ``rf_ridge``      — forêt aléatoire (variables LNPDB + chimie) + ridge local sur le tampon ;
* ``prior_effets``  — pentes issues de la méta-analyse par ensembles appariés, sans arbre.

Le code des modèles reste celui de l'étape 05 (``bo2_*``). Ce module ne fait que :

* dire si un projet est **compatible** (seuls pH, molarité, espèce et lipides sont connus du global) ;
* construire un couple (espace, modèle) qui parle la même langue que le moteur générique
  (``candidats``, ``distances``, ``predire``, ``avec_fantomes``…) ;
* garder les modèles globaux en mémoire : charger la LNPDB et entraîner une forêt coûte de longues
  secondes, on ne le fait qu'une fois par processus.
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

import chemins  # noqa: F401
import numpy as np
import pandas as pd

import espace_generique
import parametres as P
from bo2_config import (BORNES_PCT, COLONNES_LIPIDES, LIPIDES_IONISABLES, MODELES_GLOBAUX, REFERENCE,
                        ConfigGlobal, ConfigLipides)
from bo2_gp import ModeleGPGlobal

#: modèle local de l'application (GP seul) : celui des étapes 05 / généralisé
LOCAL = "local"
#: valeur de « modèle de plaque » qui laisse l'application choisir
AUTO = "auto"

LIBELLES = {
    LOCAL: "Local (GP sur les mesures du projet)",
    "lion_recalage": "Littérature — LiON recalé",
    "rf_ridge": "Littérature — forêt + ridge tampon",
    "prior_effets": "Littérature — a priori d'effets",
}
LIBELLES_COURTS = {LOCAL: "Local", "lion_recalage": "LiON recalé", "rf_ridge": "Forêt + ridge",
                   "prior_effets": "A priori d'effets"}
DESCRIPTIONS = {LOCAL: "Processus gaussien sur les seules mesures du projet.",
                **{k: v for k, v in MODELES_GLOBAUX.items()}}

#: paramètres que le modèle global sait traiter
CONNUS = ("espece", "pH", "molarite", "IL", "pct_IL", "pct_HL", "pct_PEG")
#: axes « lipides » : le global est là pour eux
AXES_LIPIDES = ("IL", "pct_IL", "pct_HL", "pct_PEG")

#: 100 arbres + custom au poids 5 : ce sont les calibrations déjà calculées dans ``donnees/``
N_ARBRES = 100
POIDS_CUSTOM = 5.0

#: forêts entraînées, gardées entre deux lancements du serveur
DOSSIER_CACHE = chemins.APPLICATION / "cache_modeles"

_verrou = threading.RLock()
_globaux: dict = {}                 # nom -> ModeleGlobal entraîné (partagé entre sessions)
_indisponible: dict = {}            # nom -> raison, quand le chargement a échoué


def noms() -> list[str]:
    return [LOCAL, *MODELES_GLOBAUX]


# ---------------------------------------------------------------------------------------------------
#  compatibilité
# ---------------------------------------------------------------------------------------------------
def disponibilite(cond: pd.DataFrame, registre: P.Registre) -> dict[str, str]:
    """{modèle littérature -> raison de l'indisponibilité} ; un modèle utilisable est absent du dict."""
    raison = ""
    varies = [n for n in registre.noms if len(registre.valeurs_distinctes(cond, n)) >= 2]
    hors = [registre.par_nom[n].libelle for n in varies if n not in CONNUS]
    if hors:
        raison = ("le modèle de la littérature ne connaît que le tampon et les lipides ; "
                  "ce projet fait aussi varier : " + ", ".join(hors))
    elif any(c not in cond.columns or cond[c].dropna().empty for c in ("espece", "pH", "molarite")):
        raison = "espèce, pH et concentration du tampon doivent être renseignés dans les mesures"
    else:
        ils = {str(v) for v in cond["IL"].dropna().unique()} if "IL" in cond.columns else set()
        if ils - set(LIPIDES_IONISABLES):
            raison = ("lipide ionisable inconnu de la littérature : "
                      + ", ".join(sorted(ils - set(LIPIDES_IONISABLES))))
    sans_donnees = _donnees_absentes()
    out = {}
    for m in MODELES_GLOBAUX:
        r = raison or _indisponible.get(m, "") or (SANS_DONNEES if m in A_ENTRAINER and sans_donnees else "")
        if r:
            out[m] = r
    return out


#: modèles qui s'entraînent sur la LNPDB et le custom dataset (l'a priori d'effets n'en a pas besoin)
A_ENTRAINER = ("lion_recalage", "rf_ridge")
SANS_DONNEES = ("jeux de la littérature absents : à déposer dans donnees/litterature/ (voir le README)")


def _donnees_absentes() -> bool:
    """Vrai si la LNPDB n'est pas sur le disque : ces modèles ne peuvent alors pas s'entraîner."""
    from src import data_litterature as dl

    return not (Path(dl.DEPOT_LNPDB).is_dir() or Path(dl.DEPOT_LNPDB_ORIGINE).is_dir())


# ---------------------------------------------------------------------------------------------------
#  espace
# ---------------------------------------------------------------------------------------------------
class EspaceLitterature(espace_generique.EspaceGenerique):
    """Espace générique, avec les lipides que le global connaît (même sans mesure locale)."""

    def _bornes(self, nom: str) -> tuple[float, float]:
        if nom in BORNES_PCT and nom not in self.bornes:
            return BORNES_PCT[nom]
        return super()._bornes(nom)

    def _valeurs_axe(self, nom: str, n_points: int) -> list:
        if nom == "IL":
            return list(LIPIDES_IONISABLES)
        return super()._valeurs_axe(nom, n_points)

    def _hors_domaine(self, d: pd.DataFrame) -> np.ndarray:
        # un axe lipidique jamais mesuré localement : tout y est extrapolation par le global
        hors = super()._hors_domaine(d)
        for nom in self.axes:
            if nom in AXES_LIPIDES and not self.registre.valeurs_distinctes(self.conditions, nom):
                hors |= True
        return hors

    def candidats(self, n_points: int | None = None) -> pd.DataFrame:
        d = super().candidats(n_points)
        if len(d) and all(c in d.columns for c in ("pct_IL", "pct_HL", "pct_PEG")):
            chol = 100.0 - d[["pct_IL", "pct_HL", "pct_PEG"]].astype(float).sum(axis=1)
            d = d[chol >= ConfigLipides().pct_chol_min].reset_index(drop=True)
        return d


# ---------------------------------------------------------------------------------------------------
#  modèles globaux partagés
# ---------------------------------------------------------------------------------------------------
def _global(nom: str, cond: pd.DataFrame, lignee: str, cfg_glob: ConfigGlobal, cfg_lip: ConfigLipides):
    """Modèle global entraîné ; réentraîné avec les lignes McGill seulement si les lipides ont varié."""
    from bo2_global import ModeleGlobal

    with _verrou:
        g = _globaux.get(nom)
        if g is None:
            g = _relire(nom, cfg_glob)                  # sur disque : sans recharger ni ré-entraîner
            if g is None:
                g = ModeleGlobal(cfg_glob, lignee)      # ~30 s : LNPDB, descripteurs RDKit, custom
                g.calibrer()
                g.entrainer()
                g._etat_app = ("base",)
                _garder(nom, g, cfg_glob)
            _globaux[nom] = g
        g.lignee = lignee
        varie = len(cond[COLONNES_LIPIDES].drop_duplicates()) > 1
        etat = ("mcgill", lignee, len(cond)) if varie else ("base",)
        if g.modele is None or getattr(g, "_etat_app", None) != etat:
            g.extra = []
            if varie:
                g.ajouter_mesures(cond, lignee, cfg_glob.poids_mcgill)
            g.entrainer()                               # quelques secondes : la forêt seule
            g._etat_app = etat
        return g


# ---------------------------------------------------------------------------------------------------
#  modèles entraînés gardés sur disque
# ---------------------------------------------------------------------------------------------------
def _signature(cfg_glob: ConfigGlobal) -> str:
    """Empreinte de ce dont dépend un modèle global : fichiers de données, code, réglages.

    Si l'une change (LNPDB mise à jour, custom modifié, code de l'étape 05 retouché, autre version
    de scikit-learn), le fichier gardé est périmé : on ré-entraîne plutôt que de resservir un modèle
    qui ne correspond plus à ses données. Seules les métadonnées des fichiers (taille, date) sont
    lues : c'est instantané.
    """
    import hashlib

    import sklearn
    from src import baseline_commune as bc
    from src import data_litterature as dl

    src = Path(dl.__file__).parent
    fichiers = [Path(bc.CACHE_CUSTOM), Path(__file__).parent / "modeles_litterature.py"]
    fichiers += [src / f"{m}.py" for m in ("data_litterature", "data_augmentation",
                                           "generalisation_centree", "baseline_commune")]
    fichiers += [Path(sys.modules["bo2_global"].__file__), Path(sys.modules["bo2_config"].__file__)]
    depot = Path(dl.DEPOT_LNPDB_ORIGINE)
    fichiers += [p for p in sorted(depot.rglob("*")) if p.is_file()] if depot.is_dir() else []
    h = hashlib.sha1(repr((cfg_glob, sklearn.__version__)).encode())
    for f in fichiers:
        try:
            s = f.stat()
            h.update(f"{f.name}|{s.st_size}|{int(s.st_mtime)}".encode())
        except OSError:
            h.update(f"{f.name}|absent".encode())
    return h.hexdigest()


def _fichier_cache(nom: str, cfg_glob: ConfigGlobal) -> Path:
    return DOSSIER_CACHE / f"global_{nom}_{cfg_glob.n_arbres}_custom{cfg_glob.poids_custom:g}.joblib"


def _relire(nom: str, cfg_glob: ConfigGlobal):
    """Modèle global relu depuis ``cache_modeles/`` s'il correspond aux données, sinon ``None``."""
    import joblib

    fichier = _fichier_cache(nom, cfg_glob)
    if not fichier.exists():
        return None
    try:
        contenu = joblib.load(fichier)
        if contenu.get("signature") == _signature(cfg_glob):
            return contenu["modele"]
    except Exception:                       # fichier abîmé, ou écrit par une autre version : on refait
        pass
    return None


def _garder(nom: str, g, cfg_glob: ConfigGlobal) -> None:
    """Écrit le modèle global entraîné (état de base : sans lignes McGill) dans ``cache_modeles/``."""
    import joblib

    try:
        DOSSIER_CACHE.mkdir(parents=True, exist_ok=True)
        joblib.dump({"signature": _signature(cfg_glob), "modele": g}, _fichier_cache(nom, cfg_glob),
                    compress=3)
    except OSError:                         # dossier verrouillé (OneDrive…) : le modèle reste en mémoire
        pass


def construire(nom: str, cond: pd.DataFrame, axes: list[str], cfg_obj, sd_tech: dict, graine: int,
               registre: P.Registre, lignee: str):
    """(espace, modèle, moteur) pour un modèle de la littérature."""
    manque = disponibilite(cond, registre).get(nom)
    if manque:
        raise ValueError(f"modèle « {LIBELLES[nom]} » indisponible : {manque}")

    espace = EspaceLitterature(axes, cond, registre=registre)
    ref = {k: (espace.reference.get(k) if espace.reference.get(k) is not None else REFERENCE[k])
           for k in COLONNES_LIPIDES}
    espace.reference.update(ref)
    # les colonnes lipidiques absentes ou vides prennent la formulation habituelle du projet
    c = cond.copy()
    for k in COLONNES_LIPIDES:
        c[k] = c[k].fillna(ref[k]) if k in c.columns else ref[k]
    for k in ("pct_IL", "pct_HL", "pct_PEG"):
        c[k] = pd.to_numeric(c[k], errors="coerce")
    cfg_lip = ConfigLipides(
        parametres_actifs=tuple(a for a in axes if a in AXES_LIPIDES),
        valeurs_fixes={k: ref[k] for k in COLONNES_LIPIDES}).valider()
    cfg_glob = ConfigGlobal(modele=nom, n_arbres=N_ARBRES, utiliser_custom=True,
                            poids_custom=POIDS_CUSTOM, graine=graine)
    glob = None if nom == "prior_effets" else _global(nom, c, lignee, cfg_glob, cfg_lip)
    modele = ModeleGPGlobal(c, cfg_obj, sd_tech, glob, cfg_glob, cfg_lip, graine=graine)
    return espace, modele, f"litterature:{nom}"
