"""Configuration de l'approche 2 : espace élargi aux lipides, modèle global comme moyenne a priori.

Principe (voir :mod:`bo2_gp`) : le modèle global (littérature, LNPDB) ne connaît ni le pH ni la molarité du tampon
(aucune ligne de la littérature ne les varie). Il ne sert donc qu'à *extrapoler sur les lipides* (lipide ionisable,
rapports molaires), qui n'ont jamais varié à McGill. Le tampon reste du ressort du GP local.
"""
from __future__ import annotations

from dataclasses import dataclass, field

#: lipides ionisables que le modèle global connaît bien (SM-102 : McGill ; MC3 : 2194 lignes, 6 publications ; ALC-0315 : 96 lignes)
LIPIDES_IONISABLES = ("SM-102", "DLin-MC3-DMA", "ALC-0315")
PARAMETRES_LIPIDES = ("IL", "pct_IL", "pct_HL", "pct_PEG")
COLONNES_LIPIDES = ["IL", "pct_IL", "pct_HL", "pct_PEG"]
#: formulation de l'étape 01.1 : SM-102 / DSPC / cholestérol / DMG-PEG2000 = 50 : 10 : 38,5 : 1,5
REFERENCE = {"IL": "SM-102", "pct_IL": 50.0, "pct_HL": 10.0, "pct_PEG": 1.5}
BORNES_PCT = {"pct_IL": (35.0, 60.0), "pct_HL": (5.0, 20.0), "pct_PEG": (0.5, 3.0)}
#: modèles globaux au choix de l'utilisateur
MODELES_GLOBAUX = {
    "lion_recalage": "LiON : arbres extrêmes sur variables LNPDB + empreintes LiON, recalés (a + b·f) sur les mesures locales",
    "rf_ridge": "Forêt globale (variables LNPDB + chimie) + ridge local sur le tampon, recalés sur les mesures locales",
    "prior_effets": "A priori d'effets : pentes des rapports (lipide ionisable, helper, PEG) issues de la méta-analyse par ensembles "
                    "appariés (LNPDB), sans arbre ; recalées par les mesures",
}


@dataclass
class ConfigLipides:
    """Axes de conception « lipides » et leurs bornes."""

    #: sous-ensemble de ("IL", "pct_IL", "pct_HL", "pct_PEG") que l'optimisation fait varier ; vide = lipides figés
    parametres_actifs: tuple = ("IL", "pct_IL", "pct_HL", "pct_PEG")
    #: valeurs des paramètres non actifs (par défaut : la formulation de McGill)
    valeurs_fixes: dict = field(default_factory=lambda: dict(REFERENCE))
    #: lipides ionisables autorisés quand « IL » est actif
    lipides_ionisables: tuple = LIPIDES_IONISABLES
    bornes: dict = field(default_factory=lambda: {k: tuple(v) for k, v in BORNES_PCT.items()})
    #: cholestérol = 100 − somme des autres ; plancher imposé (mol %)
    pct_chol_min: float = 20.0
    #: nombre de compositions lipidiques candidates par lipide ionisable (séquence de Sobol)
    n_compositions: int = 30
    #: échelles de distance (mol %) pour « deux conditions sont trop proches » et pour le noyau
    echelle_pct: tuple = (5.0, 3.0, 0.5)
    #: distance ajoutée entre deux lipides ionisables différents (même unité)
    distance_IL: float = 3.0

    def valider(self) -> "ConfigLipides":
        for p in self.parametres_actifs:
            if p not in PARAMETRES_LIPIDES:
                raise ValueError(f"paramètre lipidique inconnu : {p} (choisir parmi {PARAMETRES_LIPIDES})")
        for p in PARAMETRES_LIPIDES:
            if p not in self.parametres_actifs and p not in self.valeurs_fixes:
                raise ValueError(f"le paramètre lipidique non actif « {p} » n'a pas de valeur fixe")
        if self.valeurs_fixes.get("IL", "SM-102") not in LIPIDES_IONISABLES:
            raise ValueError(f"lipide ionisable fixe inconnu : {self.valeurs_fixes['IL']} (choisir parmi {LIPIDES_IONISABLES})")
        for il in self.lipides_ionisables:
            if il not in LIPIDES_IONISABLES:
                raise ValueError(f"lipide ionisable non pris en charge : {il}")
        return self


@dataclass
class ConfigGlobal:
    """Comment le modèle global entre dans le GP."""

    modele: str = "lion_recalage"
    #: pente de la moyenne a priori : 1 unité z (écart-type intra-publication de la LNPDB) vaut `echelle` log10.
    #: Hypothèse NON identifiable avant d'avoir mesuré des lipides différents ; les données la corrigent ensuite.
    echelle_log10_par_z: float = 0.5
    #: incertitude relative sur la pente a priori (1 = ± 100 %)
    incertitude_pente_rel: float = 1.0
    #: noyau « résidu lipidique » : longueur (unités de distance de ConfigLipides) et amplitude relative au résidu calibré
    longueur_lipides: float = 3.0
    amplitude_residu_rel: float = 1.0
    #: écart-type a priori de la toxicité sur les lipides (échelle 0-1) : le global ne prédit pas la toxicité
    sd_tox_lipides: float = 0.12
    #: forêt / arbres
    n_arbres: int = 120
    #: poids des lignes McGill lors du ré-entraînement du modèle global (étapes 03 : 1 ou 20)
    poids_mcgill: float = 20.0
    #: ajoute au jeu d'entraînement du global les lignes in vitro du custom dataset (SM-102, ALC-0315 ; cible z par groupe)
    utiliser_custom: bool = True
    poids_custom: float = 5.0
    #: modèle « prior_effets » : fichier des pentes (par défaut donnees/priors_effets.json, écrit par paires_apparies/) et
    #: écart-type du résidu lipidique en z (identité du lipide ionisable : la LNPDB standardise à 1 par publication)
    fichier_priors: str | None = None
    sd_residu_prior_z: float = 1.0
    graine: int = 0

    def valider(self) -> "ConfigGlobal":
        if self.modele not in MODELES_GLOBAUX:
            raise ValueError(f"modèle global inconnu : {self.modele} (choisir parmi {list(MODELES_GLOBAUX)})")
        return self
