"""Moteur de l'application : un projet, une lignée, des axes, une plaque proposée.

L'application ne réimplémente pas le modèle. Elle appelle :

* ``bo_gp.ModeleGP`` (ou son équivalent générique, :mod:`espace_generique`) pour les deux processus
  gaussiens — efficacité de transfection et toxicité, bruit d'observation connu ;
* ``bo_acquisition.proposer`` pour le choix séquentiel des conditions (EI contrainte, incertitude,
  re-productions de lot, points fantômes) ;
* ``bo_plaque.generer_plaque`` pour le plan de la plaque de 96 puits.

Quand le projet ne fait varier que l'espèce, le pH et la molarité du tampon — c'est le cas du projet
McGill livré par défaut — le code de l'étape 05 est utilisé **tel quel** et les résultats sont ceux du
notebook. Sinon, l'espace et le noyau génériques prennent le relais.
"""
from __future__ import annotations

import datetime as dt
import threading
import uuid
from collections import OrderedDict

import chemins  # noqa: F401
import numpy as np
import pandas as pd

import bilan
import cartes_generiques
import espace_generique
import modeles_litterature as ML
import parametres as P
import projets
from bo_acquisition import proposer as acquisition
from bo_config import METRIQUES, ConfigEspace, ConfigObjectif, ConfigPlaque
from bo_espace import matrice_X
from bo_plaque import generer_plaque

#: en dessous, un processus gaussien n'a pas assez de points pour dire quoi que ce soit
MIN_CONDITIONS = 4

#: valeur de « lignee_affichage » qui demande toutes les lignées du projet
TOUTES_LIGNEES = "toutes"

#: pseudo-paramètre d'affichage : permet de séparer les panneaux par lignée quand on les montre
#: toutes. Il ne fait pas partie du registre du projet et n'est jamais un axe d'optimisation.
PARAM_LIGNEE = P.Parametre("lignee", "Lignée cellulaire", "autre", "categoriel",
                           aide="Sert uniquement à séparer les panneaux de l'onglet 02.")

#: les deux modèles Excel proposés au téléchargement (onglet 01)
MODELES = {
    "base": {"fichier": "01_base_formulation.xlsx",
             "titre": "Formulation de base",
             "resume": "Une ligne : la valeur par défaut de chaque paramètre quand il n'est pas "
                       "un axe actif. Le bloc libre permet de déclarer vos propres paramètres."},
    "plaque": {"fichier": "02_incucyte_data_template.xlsx",
               "titre": "Résultats Incucyte et design de plate",
               "resume": "Les deux feuilles de l'export Incucyte, la grille 8 × 12 des codes de "
                         "puits et les tables de correspondance."},
}


# ---------------------------------------------------------------------------------------------------
#  conversion JSON
# ---------------------------------------------------------------------------------------------------
def propre(v):
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return None if not np.isfinite(f) else f
    if v is None or v is pd.NaT:
        return None
    if isinstance(v, (np.str_, str)):
        return str(v)
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


def table(d: pd.DataFrame, colonnes: list[str] | None = None) -> list[dict]:
    if d is None or len(d) == 0:
        return []
    if colonnes:
        d = d[[c for c in colonnes if c in d.columns]]
    return [{k: propre(v) for k, v in ligne.items()} for ligne in d.to_dict("records")]


# ---------------------------------------------------------------------------------------------------
#  réglages
# ---------------------------------------------------------------------------------------------------
DEFAUTS = {
    "projet": projets.ID_DEFAUT,
    "lignee": None,
    "axes": None,                       # None = tous les paramètres utilisables
    "axes_affichage": None,             # paramètres portés sur la figure des mesures (onglet 02)
    #: lignée dont l'onglet 02 montre les mesures : un nom, ou TOUTES_LIGNEES. Le modèle, lui,
    #: reste ajusté sur une seule lignée — on ne mélange pas des cellules différentes.
    "lignee_affichage": "toutes",
    "metrique": "auc_norm",
    #: modèle dont l'onglet 02 évalue la qualité, et modèle qui sert à dessiner la plate
    #: (« local » par défaut ; « auto » prend celui de meilleur Q² LOO sur l'efficacité de transfection)
    "modele_evaluation": "local",
    "modele_plaque": "local",
    "seuil_tox": 0.2,
    #: écart-type de lot : la variation attendue entre deux productions identiques. C'est
    #: l'hypothèse la plus lourde du modèle — elle dit quelle part de l'écart entre conditions est
    #: du bruit. 0,22 est la valeur mesurée à l'étape 01.1 ; un autre projet a la sienne.
    "sd_lot": 0.22,
    "poids_exploration": 0.40,
    "poids_optimisation": 0.35,
    "poids_controles": 0.25,
    "n_controles": None,
    "n_replicats_puits": 3,
    "n_replications_lot": 2,
    "disposition": "blocs",
    "graine": 0,
}


def choix() -> dict:
    """Ce dont l'interface a besoin pour construire ses listes et ses formulaires."""
    return {
        "parametres": P.descriptions(),
        "groupes": P.GROUPES,
        "modeles": MODELES,
        "metriques": {k: v[1] for k, v in METRIQUES.items()},
        "dispositions": ["randomisee", "blocs"],
        "controles": list(projets.CONTROLES_CONNUS),
        "controle_reference": projets.CONTROLE_REFERENCE,
        "defauts": DEFAUTS,
        "min_conditions": MIN_CONDITIONS,
    }


def _cfg_plaque(q: dict) -> ConfigPlaque:
    n_ctrl = q.get("n_controles")
    return ConfigPlaque(
        poids_exploration=float(q["poids_exploration"]),
        poids_optimisation=float(q["poids_optimisation"]),
        poids_controles=float(q["poids_controles"]),
        n_controles=None if n_ctrl in (None, "", "auto") else int(n_ctrl),
        n_replicats_puits=int(q["n_replicats_puits"]),
        n_replications_lot=int(q["n_replications_lot"]),
        disposition=q["disposition"],
        graine=int(q["graine"]),
    ).valider()


# ---------------------------------------------------------------------------------------------------
#  session
# ---------------------------------------------------------------------------------------------------
class Session:
    """Un projet ouvert : ses mesures, son modèle, sa dernière proposition de plaque."""

    def __init__(self, parametres: dict | None = None):
        self.verrou = threading.RLock()
        self.id = uuid.uuid4().hex[:12]
        self.prop = None
        self.plan = None
        self.avertissements: list[str] = []
        self.journal: list[dict] = []
        self.classeurs: dict[str, bytes] = {}       # classeurs déposés, en attente de réglage
        self.configurer(parametres)

    # ---- configuration --------------------------------------------------------------------------
    def configurer(self, parametres: dict | None = None) -> None:
        q = {**DEFAUTS, **(getattr(self, "parametres", None) or {}), **(parametres or {})}
        self.projet = projets.ouvrir(q["projet"])
        q["metrique"] = q.get("metrique") or self.projet.meta.get("metrique", "auc_norm")
        if q["metrique"] not in METRIQUES:
            raise ValueError(f"métrique inconnue : {q['metrique']}")

        lignees = self.projet.lignees()
        if q.get("lignee") not in lignees:
            q["lignee"] = lignees[0] if lignees else None
        self.parametres = q
        self.cfg_obj = ConfigObjectif(metrique=q["metrique"], seuil_tox=float(q["seuil_tox"]),
                                      sd_lot=max(float(q["sd_lot"]), 1e-3)).valider()
        self.cfg_plaque = _cfg_plaque(q)
        self.prop = None
        self.plan = None
        self.avertissements = []
        self._ajuster()

    def _ajuster(self) -> None:
        """Charge les mesures de la lignée et (ré)ajuste les processus gaussiens."""
        self.registre = self.projet.registre
        self.cond, self.sd_tech = self.projet.conditions(self.cfg_obj.metrique, self.parametres["lignee"])
        self.axes_info = self.registre.axes_possibles(self.cond)
        utilisables = [a["nom"] for a in self.axes_info if a["utilisable"]]

        # Les modèles de la littérature connaissent les lipides même quand aucune mesure locale ne
        # les fait varier : ces axes deviennent alors proposables, tant que le modèle de plaque
        # n'est pas explicitement « local ».
        self.indispo_litterature = ML.disponibilite(self.cond, self.registre)
        self.litterature_possible = (len(self.indispo_litterature) < len(ML.MODELES_GLOBAUX)
                                     and self.parametres.get("modele_plaque") != ML.LOCAL)
        permis = list(utilisables)
        if self.litterature_possible:
            permis += [a for a in ML.AXES_LIPIDES if a in self.registre.par_nom and a not in permis]
        for a in self.axes_info:
            a["utilisable_litterature"] = a["nom"] in ML.AXES_LIPIDES and not a["utilisable"]
        demandes = self.parametres.get("axes")
        self.axes = [a for a in (demandes if demandes is not None else utilisables) if a in permis]
        if not self.axes:
            self.axes = utilisables[:3]
        self.parametres["axes"] = list(self.axes)
        # le modèle local n'apprend que de ce qui varie dans les mesures
        self.axes_locaux = [a for a in self.axes if a in utilisables] or utilisables[:3]

        if len(self.cond) < MIN_CONDITIONS or not self.axes:
            self.espace = self.modele = None
            self.moteur = None
            self._modeles, self._validations, self._cle_modeles = {}, {}, None
            self.modele_plaque_utilise = None
            return
        # Rien de ce qui détermine les modèles n'a changé (on a bougé un curseur de plaque) :
        # on garde les modèles déjà ajustés, littérature comprise — ils coûtent cher.
        cle = (self.parametres["lignee"], self.projet.signature(), self.cfg_obj.metrique,
               self.cfg_obj.sd_lot, self.cfg_obj.seuil_tox, tuple(self.axes), self.cfg_plaque.graine)
        if getattr(self, "_cle_modeles", None) != cle:
            # Ajuster un processus gaussien coûte 0,3 à 0,7 s : on garde les derniers jeux de modèles,
            # revenir à une lignée ou à des axes déjà vus ne refait donc aucun ajustement.
            lru = self.__dict__.setdefault("_lru", OrderedDict())
            if cle in lru:
                self._modeles, self._validations = lru[cle]
                lru.move_to_end(cle)
            else:
                self._validations = {}
                self._modeles = {}
                self._modeles[ML.LOCAL] = espace_generique.construire(
                    self.cond, self.axes_locaux, self.cfg_obj, self.sd_tech,
                    ConfigEspace(), graine=self.cfg_plaque.graine, registre=self.registre)
                lru[cle] = (self._modeles, self._validations)
                while len(lru) > 8:
                    lru.popitem(last=False)
            self._cle_modeles = cle
        self.espace, self.modele, self.moteur = self._modeles[ML.LOCAL]
        self.modele_plaque_utilise = None

    # ---- modèles : local et littérature -----------------------------------------------------------
    def modele_de(self, nom: str) -> tuple:
        """(espace, modèle, moteur) d'un modèle, construit à la demande puis gardé."""
        self._exiger_modele()
        if nom not in ML.noms():
            raise ValueError(f"modèle inconnu : {nom} (parmi {', '.join(ML.noms())})")
        if nom not in self._modeles:
            try:
                self._modeles[nom] = ML.construire(
                    nom, self.cond, self.axes, self.cfg_obj, self.sd_tech, self.cfg_plaque.graine,
                    self.registre, self.parametres["lignee"])
            except ValueError:
                raise
            except Exception as e:           # chargement de la LNPDB, fichiers manquants…
                ML._indisponible[nom] = f"chargement impossible : {e}"
                raise ValueError(f"modèle « {ML.LIBELLES[nom]} » : chargement impossible ({e})") from e
        return self._modeles[nom]

    def modeles_disponibles(self) -> list[str]:
        # indispo_litterature est calculé à chaque ajustement ; seuls les échecs de chargement
        # survenus depuis (LNPDB absente…) sont à relire.
        return [ML.LOCAL] + [m for m in ML.MODELES_GLOBAUX
                             if m not in self.indispo_litterature and not ML._indisponible.get(m)]

    # ---- mémoïsation ----------------------------------------------------------------------------
    def _memo(self, cle, calcul, objet=None):
        """Valeur calculée une fois par ``cle``. Avec ``objet``, elle n'est valable que pour CET objet
        (un modèle, une proposition) : on garde une référence, donc son identité ne peut pas être réutilisée."""
        m = self.__dict__.setdefault("_memos", {})
        e = m.get(cle)
        if e is not None and e[0] is objet:
            return e[1]
        v = calcul()
        if len(m) > 400:
            m.clear()
        m[cle] = (objet, v)
        return v

    def validation_de(self, nom: str | None = None) -> tuple:
        """Validation croisée d'un modèle (par défaut, celui qu'on évalue à l'onglet 02)."""
        nom = nom or self.parametres.get("modele_evaluation") or ML.LOCAL
        if nom not in self._validations:
            modele = self.modele_de(nom)[1]
            self._validations[nom] = (modele.validation_croisee(), modele.resume_validation())
        return self._validations[nom]

    def q2_te(self, nom: str) -> float:
        rs = self.validation_de(nom)[1].set_index("grandeur")
        return float(rs.loc["TE", "Q2_LOO"])

    def meilleur_modele(self) -> tuple[str, dict]:
        """Le modèle de plus fort Q² LOO sur l'efficacité de transfection, et le score de chacun.

        À égalité (ou presque), le modèle local l'emporte : il est le plus simple.
        """
        scores = {}
        for m in self.modeles_disponibles():
            try:
                scores[m] = self.q2_te(m)
            except ValueError:
                continue
        meilleur = ML.LOCAL
        for m, q in scores.items():
            if q > scores.get(meilleur, -np.inf) + 0.01:
                meilleur = m
        return meilleur, scores

    def appliquer_modele_plaque(self) -> list[str]:
        """Installe le modèle qui servira à la plate (celui demandé, ou le meilleur en mode auto)."""
        choix = self.parametres.get("modele_plaque") or ML.LOCAL
        notes = []
        if choix == ML.AUTO:
            choix, scores = self.meilleur_modele()
            detail = " ; ".join(f"{ML.LIBELLES_COURTS[m]} {q:+.2f}" for m, q in scores.items())
            notes.append(f"Modèle choisi automatiquement : {ML.LIBELLES[choix]} (Q² LOO du TE — {detail}).")
        elif choix not in self.modeles_disponibles():
            raise ValueError(f"le modèle « {ML.LIBELLES.get(choix, choix)} » n'est pas utilisable ici : "
                             + (ML.disponibilite(self.cond, self.registre).get(choix) or "inconnu"))
        self.espace, self.modele, self.moteur = self.modele_de(choix)
        self.modele_plaque_utilise = choix
        if choix == ML.LOCAL:
            ignores = [a for a in self.axes if a not in self.axes_locaux]
            if ignores:
                notes.append("Le modèle local ne connaît pas : "
                             + ", ".join(self.registre.par_nom[a].libelle for a in ignores)
                             + " — ces axes ne sont pas explorés.")
        return notes

    @property
    def pret(self) -> bool:
        return self.modele is not None

    def validation(self) -> tuple:
        """Validation croisée « une condition laissée de côté », calculée une seule fois.

        Elle coûte 2 × n ajustements de processus gaussien : la recalculer à chaque affichage
        rendait l'interface poussive.
        """
        return self.validation_de()

    def _exiger_modele(self) -> None:
        if self.pret:
            return
        n = len(self.cond)
        if n < MIN_CONDITIONS:
            raise ValueError(
                f"{n} condition(s) mesurée(s) pour cette lignée : il en faut au moins {MIN_CONDITIONS} "
                "pour ajuster un processus gaussien. Importez des résultats à l'onglet 01.")
        raise ValueError("aucun paramètre ne varie dans les mesures : le modèle n'a aucun axe sur "
                         "lequel apprendre.")

    def _bilans_legers(self) -> list[dict]:
        """Les bilans sans leurs grilles de cartes ; refait seulement quand le fichier a changé."""
        liste = self.projet.bilans()
        return self._memo(("bilans", id(liste)),
                          lambda: [{**{k: v for k, v in b.items() if k != "cartes"}, "a_cartes": bool(b.get("cartes"))}
                                   for b in liste], liste)

    # ---- état -----------------------------------------------------------------------------------
    def etat(self) -> dict:
        p = self.parametres
        base = {
            "sid": self.id,
            "parametres": p,
            "projet": self._memo(("resume", self.projet.signature()), self.projet.resume),
            "conditions_definies": self.projet.conditions_definies,
            "design": self.projet.design,
            "design_resume": self._memo(("design", self.projet.signature()), self.projet.conditions_du_design),
            "lignees": self.projet.lignees(),
            # le registre du projet (paramètres personnalisés compris) ; à ne pas confondre avec
            # « parametres », qui porte les réglages de la session
            "registre": self.registre.descriptions(),
            "formulation_base": self.projet.formulation_base,
            "axes_possibles": self.axes_info,
            "axes": list(self.axes),
            "axes_affichage": self.axes_affichage(),
            "lignee_affichage": self.lignee_affichage,
            "axes_possibles_affichage": self.axes_possibles_affichage(),
            "colonnes_affichage": self.colonnes_affichage(),
            "n_conditions_affichage": int(len(self.conditions_affichage())),
            "n_conditions": int(len(self.cond)),
            "metrique_libelle": METRIQUES[self.cfg_obj.metrique][1],
            "repartition": self.cfg_plaque.repartition(),
            "journal": self.journal,
            "pret": self.pret,
            # les grilles des cartes avant / après pèsent lourd : elles restent sur disque, l'écran
            # ne reçoit qu'un indicateur et redemande l'image au serveur
            "bilans": self._bilans_legers(),
            "moteur": self.moteur,
            "min_conditions": MIN_CONDITIONS,
        }
        if not self.pret:
            base["message"] = (
                f"{len(self.cond)} condition(s) mesurée(s) pour cette lignée — il en faut au moins "
                f"{MIN_CONDITIONS}." if len(self.cond) < MIN_CONDITIONS else
                "aucun paramètre ne varie dans les mesures de cette lignée.")
            return base

        meilleur, ref, conditions_predites = self._memo(
            ("modele", id(self.modele)),
            lambda: (*self.modele.meilleur_faisable(), table(self.modele.predire(self.cond).round(4))),
            self.modele)
        evaluation = self.parametres.get("modele_evaluation") or ML.LOCAL
        if evaluation not in self.modeles_disponibles():
            evaluation = ML.LOCAL
            self.parametres["modele_evaluation"] = evaluation
        erreur_modele = None
        try:
            self.validation_de(evaluation)
        except ValueError as e:              # chargement impossible : on retombe sur le local
            erreur_modele = str(e)
            evaluation = self.parametres["modele_evaluation"] = ML.LOCAL
        modele_eval = self.modele_de(evaluation)[1]
        hyper = self._memo(("hyper", evaluation), modele_eval.hyperparametres, modele_eval)
        base.update({
            "erreur_modele": erreur_modele,
            "modeles": [{
                "nom": m, "libelle": ML.LIBELLES[m], "court": ML.LIBELLES_COURTS[m],
                "description": ML.DESCRIPTIONS[m],
                "disponible": m == ML.LOCAL or m not in self.indispo_litterature,
                "raison": self.indispo_litterature.get(m, ""),
                "q2_te": propre(float(self._validations[m][1].set_index("grandeur").loc["TE", "Q2_LOO"]))
                if m in self._validations else None,
            } for m in ML.noms()],
            "modele_evaluation": evaluation,
            "modele_plaque": self.parametres.get("modele_plaque") or ML.LOCAL,
            "modele_plaque_utilise": self.modele_plaque_utilise,
            "litterature_possible": self.litterature_possible,
            "espace": self.espace.decrire() if hasattr(self.espace, "decrire") else "",
            "resume": {
                "lignee": p["lignee"],
                "metrique": METRIQUES[self.cfg_obj.metrique][1],
                "conditions": int(len(self.cond)),
                "lots": sorted({str(x) for x in self.cond["lot"].dropna().unique()}),
                "sd_technique": propre(self.sd_tech["y"]),
                "sd_lot": self.cfg_obj.sd_lot,
                "seuil_tox": self.cfg_obj.seuil_tox,
            },
            "validation": self._memo(("validation", evaluation),
                                     lambda: table(self.validation()[1].round(3)), modele_eval),
            "hyperparametres": {g: {k: propre(v) for k, v in d.items()}
                                for g, d in hyper.items() if isinstance(d, dict)},
            # pente du modèle global (modèles de la littérature) : ce que les mesures en disent
            "hyperparametres_global": {k: propre(v) if not isinstance(v, list) else [propre(x) for x in v]
                                       for k, v in hyper.items() if not isinstance(v, dict)},
            "meilleur_faisable": {
                "mu": propre(meilleur),
                "condition": propre(ref.get("condition", "")),
                "p_faisable": propre(ref.get("p_faisable", None)),
                "resume": self.registre.resume_condition(ref, tuple(self.axes)),
            },
            "conditions": conditions_predites,
        })
        return base

    # ---- proposition ----------------------------------------------------------------------------
    def proposer(self) -> dict:
        self._exiger_modele()
        avert = self.appliquer_modele_plaque()
        prop = acquisition(self.modele, self.espace, self.cfg_plaque)
        if len(prop) and prop["hors_domaine"].any():
            avert.append(f"{int(prop['hors_domaine'].sum())} condition(s) proposée(s) hors du domaine "
                         "déjà mesuré : le modèle y extrapole, l'incertitude est grande.")
        ref = self.modele.meilleur_faisable()[1]
        plan, avert = generer_plaque(prop, self.cfg_plaque, condition_reference=ref, avertissements=avert)
        self.prop, self.plan, self.avertissements = prop, plan, avert
        # Gardée sur disque : à l'import de la plaque mesurée, on la compare à ce qui a été mesuré
        # (voir bilan.py). L'import efface self.prop ; ce fichier, lui, survit.
        try:
            self.projet.sauver_proposition(bilan.nettoyer({
                "date": dt.datetime.now().isoformat(timespec="seconds"),
                "lignee": self.parametres.get("lignee"), "modele": self.modele_plaque_utilise,
                "axes": list(self.axes), "metrique": self.cfg_obj.metrique,
                "seuil_tox": self.cfg_obj.seuil_tox,
                "prop": table(prop.round(6)),
            }))
        except OSError:
            pass
        return self.resultat_proposition()

    def proposition_enregistree(self) -> dict | None:
        """La dernière plaque proposée pour ce projet, relue sur disque."""
        p = self.projet.proposition()
        return p if p and p.get("prop") else None

    def resultat_proposition(self) -> dict:
        if self.prop is None:
            return {"propositions": [], "puits": [], "avertissements": [], "resume_plaque": []}
        def lourd():
            resume = (self.plan.groupby(["role", "etiquette"], dropna=False).size()
                      .rename("puits").reset_index())
            noms = self.registre.noms
            cols = ["id", "role"] + [c for c in noms if c in self.prop.columns] + \
                   ["hors_domaine", "mu", "sd", "mu_tox", "sd_tox", "p_faisable", "ei", "cei", "score_exploration"]
            return {
                "colonnes_conditions": [c for c in noms if c in self.prop.columns],
                "propositions": table(self.prop.round(4), cols),
                "puits": table(self.plan.round(4)),
                "resume_plaque": table(resume),
                "n_conditions_proposees": int(len(self.prop)),
            }
        return {
            **self._memo(("prop", id(self.prop)), lourd, self.prop),
            "repartition": self.cfg_plaque.repartition(),
            "avertissements": list(self.avertissements),
        }

    # ---- apprentissage --------------------------------------------------------------------------
    def enregistrer_mesures(self, nouvelles: pd.DataFrame, puits: pd.DataFrame | None = None,
                            avertissements: list[str] | None = None, nom_fichier: str | None = None) -> dict:
        """Ajoute des conditions mesurées au projet et ré-ajuste le modèle.

        Avec ``puits`` (table des puits de la plaque), un **bilan** est aussi calculé : prédit contre
        mesuré, contrôle qualité, apport au modèle. La photo « avant » est prise ici, avant d'ajouter
        les mesures ; si le bilan échoue, l'import reste valide.
        """
        avant = self.modele.meilleur_faisable()[0] if self.pret else None
        photo = None
        if puits is not None:
            try:
                photo = bilan.instantane(self)
            except Exception:
                photo = None
        n0 = len(self.cond)
        self.projet.ajouter_mesures(nouvelles)
        lignees = self.projet.lignees()
        if self.parametres.get("lignee") not in lignees and lignees:
            self.parametres["lignee"] = lignees[0]
        self._ajuster()
        self.prop = self.plan = None
        entree = {
            "lot": propre(nouvelles["lot"].iloc[0]) if len(nouvelles) else None,
            "source": propre(nouvelles["source"].iloc[0]) if len(nouvelles) else None,
            "n_ajoutees": int(len(nouvelles)),
            "n_avant": int(n0), "n_apres": int(len(self.cond)),
            "meilleur_avant": propre(avant),
            "meilleur_apres": propre(self.modele.meilleur_faisable()[0]) if self.pret else None,
            "enregistre": True,
        }
        self.journal.append(entree)
        if puits is not None:
            try:
                b = bilan.calculer(self, photo, nouvelles, puits, avertissements or [], str(entree["lot"]),
                                   str(entree["source"]), nom_fichier)
                self.projet.ajouter_bilan(b)
                entree["bilan"] = b["id"]
            except Exception as e:                 # un bilan raté ne doit jamais bloquer un import
                entree["bilan_erreur"] = f"{type(e).__name__}: {e}"
        return entree

    # ---- bac à sable ----------------------------------------------------------------------------
    def _X(self, d: pd.DataFrame) -> np.ndarray:
        return (self.modele.encodeur(d) if hasattr(self.modele, "encodeur") else matrice_X(d))

    def simuler(self, graine: int = 1) -> dict:
        """Illustration de la boucle avec des résultats FICTIFS (jamais enregistrés)."""
        self._exiger_modele()
        if self.prop is None:
            self.proposer()
        rng = np.random.default_rng(int(graine))
        X = self._X(self.prop)
        m = self.modele
        f = m.te.gp.sample_y(X, 1, random_state=int(rng.integers(1e9)))[:, 0] * m.te.s0 + m.te.mu0
        g = m.tox.gp.sample_y(X, 1, random_state=int(rng.integers(1e9)))[:, 0] * m.tox.s0 + m.tox.mu0
        n = self.cfg_plaque.n_replicats_puits
        sim = self.prop[[c for c in self.registre.noms if c in self.prop.columns]].copy().reset_index(drop=True)
        sim["condition"] = self.prop["id"].to_numpy()
        sim["y"] = f + rng.normal(0, self.cfg_obj.sd_lot, len(f)) + rng.normal(0, self.sd_tech["y"] / np.sqrt(n), len(f))
        sim["y_sd_tech"] = self.sd_tech["y"]
        sim["n_puits"] = n
        sim["tox"] = g + rng.normal(0, self.cfg_obj.sd_lot_tox, len(g)) + rng.normal(0, self.sd_tech["tox"] / np.sqrt(n), len(g))
        sim["tox_sd_tech"] = self.sd_tech["tox"]
        sim["source"] = "SIMULATION (bac à sable)"
        sim["lot"] = "SIMULATION"

        avant = self.modele.meilleur_faisable()[0]
        n0 = len(self.cond)
        prop_avant, plan_avant = self.prop, self.plan
        self.cond = pd.concat([self.cond, sim], ignore_index=True)
        self.espace, self.modele, self.moteur = espace_generique.construire(
            self.cond, self.axes, self.cfg_obj, self.sd_tech, ConfigEspace(),
            graine=self.cfg_plaque.graine, registre=self.registre)
        self.prop, self.plan = prop_avant, plan_avant
        entree = {"lot": "SIMULATION", "source": "SIMULATION (bac à sable)",
                  "n_ajoutees": int(len(sim)), "n_avant": int(n0), "n_apres": int(len(self.cond)),
                  "meilleur_avant": propre(avant),
                  "meilleur_apres": propre(self.modele.meilleur_faisable()[0]), "enregistre": False}
        self.journal.append(entree)
        entree["conditions"] = table(sim.round(4))
        return entree

    # ---- figures --------------------------------------------------------------------------------
    # ---- onglet 02 : ce qu'on affiche, qui peut dépasser la lignée du modèle -----------------
    @property
    def lignee_affichage(self) -> str:
        """Lignée dont l'onglet 02 montre les mesures, ou :data:`TOUTES_LIGNEES`."""
        v = self.parametres.get("lignee_affichage") or TOUTES_LIGNEES
        lignees = self.projet.lignees()
        return v if (v == TOUTES_LIGNEES or v in lignees) else TOUTES_LIGNEES

    def conditions_affichage(self, lignee: str | None = None):
        """Mesures montrées à l'onglet 02 : celles d'une lignée, ou celles de tout le projet.

        Le modèle, lui, reste ajusté sur une seule lignée : des cellules différentes ne répondent
        pas de la même façon et les mélanger fabriquerait un modèle qui ne décrit personne. Mais
        pour *regarder* ce qu'on a déjà mesuré, voir tout le projet d'un coup est légitime — et
        c'est le seul moyen de retrouver les paramètres qu'une autre plaque a fait varier.
        """
        choisie = lignee or self.lignee_affichage
        if choisie != TOUTES_LIGNEES and choisie not in self.projet.lignees():
            choisie = TOUTES_LIGNEES
        cond = self._memo(("ca", choisie, self.projet.signature(), self.cfg_obj.metrique),
                          lambda: self.projet.conditions(self.cfg_obj.metrique,
                                                         None if choisie == TOUTES_LIGNEES else choisie)[0])
        return cond.copy()                          # l'appelant peut modifier sa copie sans abîmer la mémoire

    @property
    def registre_affichage(self) -> P.Registre:
        """Registre du projet, plus la lignée comme paramètre d'affichage."""
        return self.registre.avec([PARAM_LIGNEE])

    def _cle_affichage(self, *plus) -> tuple:
        return (self.lignee_affichage, self.projet.signature(), self.cfg_obj.metrique, *plus)

    def axes_possibles_affichage(self) -> list[dict]:
        return self._memo(("apa", *self._cle_affichage()),
                          lambda: self.registre_affichage.axes_possibles(self.conditions_affichage()))

    def colonnes_affichage(self) -> list[dict]:
        """Réglages de départ des deux colonnes de la planche de l'onglet 02."""
        def calcul():
            cond = self.conditions_affichage()
            return [cartes_generiques.colonne_par_defaut(cond, self.registre_affichage, k) for k in range(2)]
        return self._memo(("col", *self._cle_affichage()), calcul)

    def axes_affichage(self) -> list[str]:
        """Paramètres portés sur la figure des mesures (onglet 02).

        À défaut de choix explicite, ce sont les **axes d'optimisation** : c'est ce que montre
        l'interface comme sélectionné, et c'est ce qui rend l'onglet 02 comparable à l'onglet 04.
        On ne retombe sur « tout ce qui varie » que si aucun axe n'est exploitable.
        """
        def calcul():
            cond = self.conditions_affichage()
            dispo = cartes_generiques.axes_affichables(cond, self.registre_affichage)
            demandes = self.parametres.get("axes_affichage")
            choisis = [a for a in (demandes or []) if a in dispo]
            if choisis:
                return choisis
            defaut = [a for a in self.axes if a in dispo] or dispo[:3]
            # Quand on regarde tout le projet, séparer les panneaux par lignée évite d'empiler des
            # plaques qui n'ont rien à voir au même endroit du graphique.
            if (self.lignee_affichage == TOUTES_LIGNEES and "lignee" in dispo
                    and "lignee" not in defaut):
                defaut = defaut + ["lignee"]
            return defaut
        return self._memo(("aa", *self._cle_affichage(tuple(self.axes),
                                                      tuple(self.parametres.get("axes_affichage") or ()))), calcul)


# ---------------------------------------------------------------------------------------------------
#  registre des sessions
# ---------------------------------------------------------------------------------------------------
_sessions: dict[str, Session] = {}
_verrou = threading.Lock()


def ouvrir(parametres: dict | None = None) -> Session:
    s = Session(parametres)
    with _verrou:
        _sessions[s.id] = s
        if len(_sessions) > 24:
            for k in list(_sessions)[:-24]:
                _sessions.pop(k, None)
    return s


def session(sid: str) -> Session:
    s = _sessions.get(sid or "")
    if s is None:
        raise KeyError("session inconnue ou expirée : rechargez la page")
    return s
