"""Paramètres que l'utilisateur règle dans le notebook (étape 05, approche locale).

Trois objets, tous modifiables :

* :class:`ConfigEspace`   - quels paramètres on optimise, où et avec quelle finesse ;
* :class:`ConfigObjectif` - quelle métrique d'efficacité de transfection, quelle contrainte de survie ;
* :class:`ConfigPlaque`   - comment remplir la plaque Incucyte (poids exploration / optimisation /
  contrôles, nombre de réplicats, disposition).

Les axes de conception sont ceux des mesures locales de l'étape 01.1 : espèce du tampon (acétate ou
citrate), pH de formulation et molarité du tampon. Rien d'autre n'a de donnée de transfection chez McGill.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

LIGNEES = ("HeLa", "IHH", "MDA-MB-231")
PARAMETRES = ("espece", "pH", "molarite")
ESPECES = ("acetate", "citrate")

#: domaine couvert par le plan d'expériences de démonstration (acétate pH 3,5-5,5, citrate pH 3-6,5, 10 à 100 mM)
DOMAINE_MESURE = {
    "acetate": {"pH": (3.5, 5.5)},
    "citrate": {"pH": (3.0, 6.5)},
    "molarite": (10.0, 100.0),
}

#: métriques d'efficacité de transfection disponibles (colonne de la table des puits, libellé)
METRIQUES = {
    "auc_norm": ("log_auc_norm", "AUC de la courbe d'expression, normalisée par la confluence (log10)"),
    "gcu_max_norm": ("log_gcu_max_norm", "GCU maximal normalisé par la confluence (log10)"),
    "gcu_max": ("log_gcu_max", "GCU maximal brut (log10)"),
}


@dataclass
class ConfigEspace:
    """Espace de conception : quels paramètres varient, et dans quelles bornes."""

    #: sous-ensemble de ("espece", "pH", "molarite") que l'optimisation fait varier
    parametres_actifs: tuple = ("espece", "pH", "molarite")
    #: valeur des paramètres NON actifs (maintenus constants pour toutes les conditions proposées)
    valeurs_fixes: dict = field(default_factory=lambda: {"espece": "acetate", "pH": 5.0, "molarite": 50.0})
    #: bornes autorisées ; élargir au-delà du domaine mesuré = extrapolation (signalée sur les cartes)
    domaine: dict = field(default_factory=lambda: copy.deepcopy(DOMAINE_MESURE))
    #: finesse de la grille candidate
    pas_pH: float = 0.25
    n_molarite: int = 25
    #: distance minimale (normalisée) entre deux conditions proposées ou avec une condition déjà mesurée
    distance_min: float = 0.5
    echelle_pH: float = 0.5
    echelle_log_molarite: float = 0.12

    def valider(self) -> "ConfigEspace":
        for p in self.parametres_actifs:
            if p not in PARAMETRES:
                raise ValueError(f"paramètre inconnu : {p} (choisir parmi {PARAMETRES})")
        if not self.parametres_actifs:
            raise ValueError("au moins un paramètre doit être actif")
        for p in PARAMETRES:
            if p not in self.parametres_actifs and p not in self.valeurs_fixes:
                raise ValueError(f"le paramètre non actif « {p} » n'a pas de valeur fixe")
        if "espece" in self.valeurs_fixes and self.valeurs_fixes["espece"] not in ESPECES:
            raise ValueError(f"espèce fixe inconnue : {self.valeurs_fixes['espece']}")
        return self

    def hors_domaine_mesure(self, espece: str, pH: float, molarite: float) -> bool:
        b_pH = DOMAINE_MESURE[espece]["pH"]
        b_m = DOMAINE_MESURE["molarite"]
        return not (b_pH[0] - 1e-9 <= pH <= b_pH[1] + 1e-9 and b_m[0] - 1e-9 <= molarite <= b_m[1] + 1e-9)


@dataclass
class ConfigObjectif:
    """Objectif : maximiser l'efficacité de transfection sous contrainte de survie."""

    metrique: str = "auc_norm"
    #: toxicité maximale admise (tox = 1 − croissance / croissance du témoin Media) ; 0,2 = 20 % de croissance perdue
    seuil_tox: float = 0.2
    #: écart-type de lot sur la métrique (log10) : variation entre deux productions identiques (étape 01.1 : 0,22)
    sd_lot: float = 0.22
    #: écart-type de lot sur la toxicité (non mesuré à l'étape 01.1 : valeur prudente)
    sd_lot_tox: float = 0.10
    #: marge d'amélioration de l'expected improvement
    xi: float = 0.01

    def valider(self) -> "ConfigObjectif":
        if self.metrique not in METRIQUES:
            raise ValueError(f"métrique inconnue : {self.metrique} (choisir parmi {tuple(METRIQUES)})")
        return self


#: composition par défaut des contrôles (nombre de puits par type pour 24 puits de contrôle)
CONTROLES_PAR_DEFAUT = {
    "Media": 3,                       # indispensable : référence de croissance pour la toxicité
    "mRNA libre": 3,                  # indispensable : plancher d'expression sans particule
    "LNP référence (pont)": 6,        # meilleure condition connue, reproduite sur chaque plaque : effet plaque / lot
    "LNP01 20mM acetate": 0,
    "LNP01 20mM citrate": 0,
    "LNP01 20mM H2O": 0,
    "vide": 0,                        # jamais de puits vide : les puits restants vont à la référence (pont)
}
ORDRE_PRIORITE_CONTROLES = ["Media", "mRNA libre", "LNP référence (pont)", "LNP01 20mM acetate",
                            "LNP01 20mM citrate", "LNP01 20mM H2O", "vide"]


@dataclass
class ConfigPlaque:
    """Remplissage d'une plaque Incucyte de 96 puits (8 rangées A-H × 12 colonnes)."""

    #: poids relatifs des trois usages des puits (normalisés par la somme)
    poids_exploration: float = 0.40
    poids_optimisation: float = 0.35
    poids_controles: float = 0.25
    #: si renseigné, fixe directement le nombre de puits de contrôle (les poids exploration/optimisation se répartissent le reste)
    n_controles: int | None = None
    #: puits techniques par condition (3 dans le plan de l'étape 01.1)
    n_replicats_puits: int = 3
    #: parmi les conditions d'optimisation, nombre de re-productions de conditions déjà mesurées (nouveau lot)
    n_replications_lot: int = 0
    n_puits: int = 96
    #: "randomisee" (répliquats dispersés, recommandé) ou "blocs" (répliquats côte à côte, comme à l'étape 01.1)
    disposition: str = "randomisee"
    #: composition des contrôles ; None = défaut mis à l'échelle de n_controles
    composition_controles: dict | None = None
    graine: int = 0

    def valider(self) -> "ConfigPlaque":
        if min(self.poids_exploration, self.poids_optimisation, self.poids_controles) < 0:
            raise ValueError("les poids doivent être positifs")
        if self.poids_exploration + self.poids_optimisation + self.poids_controles <= 0:
            raise ValueError("au moins un poids doit être strictement positif")
        if self.disposition not in ("randomisee", "blocs"):
            raise ValueError("disposition : « randomisee » ou « blocs »")
        if self.n_replicats_puits < 1:
            raise ValueError("au moins 1 puits par condition")
        return self

    def repartition(self) -> dict:
        """Nombre de puits de contrôle et de conditions d'exploration / d'optimisation."""
        w = self.poids_exploration + self.poids_optimisation + self.poids_controles
        n_ctrl = (self.n_controles if self.n_controles is not None
                  else int(round(self.n_puits * self.poids_controles / w)))
        n_ctrl = max(0, min(n_ctrl, self.n_puits))
        libres = self.n_puits - n_ctrl
        n_cond = libres // self.n_replicats_puits
        w2 = self.poids_exploration + self.poids_optimisation
        part_expl = self.poids_exploration / w2 if w2 > 0 else 0.0
        n_expl = int(round(n_cond * part_expl))
        n_opt = n_cond - n_expl
        return {"n_controles": n_ctrl, "n_conditions": n_cond, "n_exploration": n_expl,
                "n_optimisation": n_opt, "puits_vides": libres - n_cond * self.n_replicats_puits}
