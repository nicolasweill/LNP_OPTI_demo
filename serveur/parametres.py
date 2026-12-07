"""Registre des paramètres décrivant une condition expérimentale.

Une **condition** est une formulation produite une fois : des lipides, un tampon, des réglages de
production, et tout ce que l'utilisateur ajoute lui-même. Chaque paramètre est déclaré ici une seule
fois ; le reste de l'application s'en déduit — le modèle Excel de formulation de base, sa relecture,
le choix des axes, l'espace de conception, le noyau du processus gaussien et les tableaux.

Trois types :

* ``"categoriel"`` — un choix dans une liste (espèce de tampon, lipide ionisable, mélangeur) ;
* ``"continu"``   — une grandeur réelle (pH, mol %, TFR) ;
* ``"log"``       — une grandeur réelle traitée en log10 (concentration du tampon : passer de 25 à
  50 mM n'a pas le même sens que de 75 à 100).

Les noms internes ``espece``, ``pH`` et ``molarite`` sont ceux des modules ``bo_*`` de l'étape 05 et
des données de l'étape 01.1 : ils ne doivent pas changer.

**Registre par projet.** Un projet peut déclarer ses propres paramètres, dans le bloc libre du modèle
Excel : « Ionic strength (mM) », « Incubation temperature (°C) »… Ils deviennent des paramètres de
plein droit — affichables, et optimisables dès qu'ils varient. C'est le rôle de :class:`Registre` :
le registre de base plus ce que le projet a déclaré. Rien n'est global, deux projets ne se
contaminent pas.

Un paramètre ne devient un **axe d'optimisation** que lorsque les données du projet lui donnent au
moins deux valeurs distinctes (voir :meth:`Registre.axes_possibles`) : sans variation mesurée, le
modèle n'a rien à apprendre de cet axe.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

#: groupes du formulaire : clé interne -> (libellé français, libellé du modèle Excel)
GROUPES = {
    "lipides": "Lipides",
    "tampon": "Tampon",
    "production": "Production",
    "autre": "Autres paramètres",
}
GROUPES_EN = {
    "lipides": "Lipids",
    "tampon": "Buffer",
    "production": "Process",
    "autre": "Other parameters",
}


@dataclass(frozen=True)
class Parametre:
    nom: str                       # nom interne (colonne de la table des conditions)
    libelle: str                   # libellé affiché dans l'interface
    groupe: str                    # clé de GROUPES
    type: str = "continu"          # "categoriel" | "continu" | "log"
    unite: str = ""
    choix: tuple = ()              # valeurs proposées (type catégoriel ; liste ouverte si vide)
    bornes: tuple | None = None    # (min, max) indicatifs pour le formulaire et la grille candidate
    defaut: object = None          # valeur pré-remplie
    pas: float = 0.1               # pas du formulaire
    echelle: float = 1.0           # échelle de distance « deux conditions se ressemblent »
    aide: str = ""
    entete: str = ""               # en-tête de colonne dans le modèle Excel (anglais, avec l'unité)
    personnalise: bool = False     # déclaré par l'utilisateur plutôt que livré avec l'application

    @property
    def numerique(self) -> bool:
        return self.type in ("continu", "log")

    @property
    def entete_modele(self) -> str:
        """En-tête de colonne du modèle Excel, unité comprise."""
        if self.entete:
            return self.entete
        return self.libelle + (f"\n({self.unite})" if self.unite else "")


# ---------------------------------------------------------------------------------------------------
#  valeurs proposées
# ---------------------------------------------------------------------------------------------------
LIPIDES_IONISABLES = ("SM-102", "DLin-MC3-DMA", "ALC-0315")
HELPERS = ("DSPC", "DOPE", "DOPC")
STEROLS = ("Cholesterol", "β-Sitosterol")
PEGS = ("DMG-PEG2000", "DSPE-PEG2000", "ALC-0159")
ESPECES_TAMPON = ("acetate", "citrate", "phosphate", "Tris-HCl", "H2O")
MELANGEURS = ("Herringbone (SHM)", "T-mixer", "Hydrodynamic focusing", "Manual pipetting")

#: Libellés lisibles de quelques valeurs internes
LIBELLES_VALEURS = {"acetate": "acétate", "citrate": "citrate", "phosphate": "phosphate",
                    "Tris-HCl": "Tris-HCl", "H2O": "H₂O"}

#: Paramètres livrés avec l'application. L'ordre est celui des colonnes du modèle Excel.
PARAMETRES: tuple[Parametre, ...] = (
    # ---- lipides ---------------------------------------------------------------------------------
    Parametre("IL", "Lipide ionisable", "lipides", "categoriel", choix=LIPIDES_IONISABLES,
              defaut="SM-102", echelle=1.0, entete="Ionizable lipid",
              aide="Le lipide ionisable porte la charge qui complexe l'ARNm et pilote l'échappement endosomal."),
    Parametre("helper", "Lipide helper", "lipides", "categoriel", choix=HELPERS, defaut="DSPC",
              entete="Helper lipid"),
    Parametre("sterol", "Stérol", "lipides", "categoriel", choix=STEROLS, defaut="Cholesterol",
              entete="Sterol"),
    Parametre("peg", "PEG-lipide", "lipides", "categoriel", choix=PEGS, defaut="DMG-PEG2000",
              entete="PEG-lipid"),
    Parametre("pct_IL", "Ratio — lipide ionisable", "lipides", "continu", "mol %",
              bornes=(20.0, 70.0), defaut=50.0, pas=0.5, echelle=5.0,
              entete="Ionizable lipid\nratio\n(mol %)"),
    Parametre("pct_HL", "Ratio — helper", "lipides", "continu", "mol %",
              bornes=(0.0, 30.0), defaut=10.0, pas=0.5, echelle=3.0,
              entete="Helper lipid\nratio\n(mol %)"),
    Parametre("pct_CHOL", "Ratio — stérol", "lipides", "continu", "mol %",
              bornes=(10.0, 60.0), defaut=38.5, pas=0.5, echelle=5.0,
              entete="Sterol\nratio\n(mol %)"),
    Parametre("pct_PEG", "Ratio — PEG-lipide", "lipides", "continu", "mol %",
              bornes=(0.0, 5.0), defaut=1.5, pas=0.1, echelle=0.5,
              entete="PEG-lipid\nratio\n(mol %)"),
    Parametre("lipid_total", "Concentration lipidique totale", "lipides", "log", "mM",
              bornes=(1.0, 100.0), defaut=None, pas=0.5, echelle=0.15,
              entete="Total lipid\nconcentration\n(mM)"),
    # ---- tampon ----------------------------------------------------------------------------------
    Parametre("espece", "Espèce", "tampon", "categoriel", choix=ESPECES_TAMPON, defaut="acetate",
              echelle=1.0, entete="Buffer species",
              aide="Espèce chimique du tampon de formulation."),
    Parametre("molarite", "Concentration", "tampon", "log", "mM",
              bornes=(5.0, 150.0), defaut=25.0, pas=1.0, echelle=0.12,
              entete="Buffer\nconcentration\n(mM)",
              aide="Molarité du tampon. Traitée en log10 : l'écart 25 → 50 mM compte comme 50 → 100."),
    Parametre("pH", "pH", "tampon", "continu", "", bornes=(3.0, 8.0), defaut=4.0, pas=0.25,
              echelle=0.5, entete="Formulation pH\n(pH units)",
              aide="pH de formulation, mesuré dans la phase aqueuse avant mélange."),
    # ---- production ------------------------------------------------------------------------------
    Parametre("melangeur", "Type de mélangeur", "production", "categoriel", choix=MELANGEURS,
              defaut="Herringbone (SHM)", echelle=1.0, entete="Mixer type"),
    Parametre("TFR", "TFR", "production", "continu", "mL/min", bornes=(0.5, 30.0), defaut=12.0,
              pas=0.5, echelle=2.0, entete="TFR\n(mL/min)",
              aide="Débit total à travers la puce."),
    Parametre("FRR", "FRR", "production", "continu", ": 1", bornes=(1.0, 10.0), defaut=3.0,
              pas=0.5, echelle=0.5, entete="FRR\n(aqueous : organic)",
              aide="Rapport des débits aqueux : organique."),
    Parametre("NP", "Ratio N/P", "production", "continu", "", bornes=(1.0, 20.0), defaut=6.0,
              pas=0.5, echelle=1.0, entete="N/P ratio\n(mol/mol)",
              aide="Azotes ionisables par phosphate d'ARNm."),
)

#: paramètres que les modules bo_* de l'étape 05 savent déjà traiter nativement
AXES_ETAPE_05 = ("espece", "pH", "molarite")

#: préfixe des noms internes des paramètres déclarés par l'utilisateur
PREFIXE_PERSONNALISE = "x_"


# ---------------------------------------------------------------------------------------------------
#  paramètres déclarés par l'utilisateur
# ---------------------------------------------------------------------------------------------------
_UNITE = re.compile(r"^(?P<libelle>.+?)\s*[\(\[]\s*(?P<unite>[^)\]]*)\s*[\)\]]\s*$", re.S)


def _slug(texte: str) -> str:
    sans_accent = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", sans_accent.lower()).strip("_") or "parametre"


def depuis_entete(entete: str, exemple=None) -> Parametre:
    """Construit un paramètre à partir d'un en-tête saisi par l'utilisateur.

    ``"Ionic strength (mM)"`` donne le libellé « Ionic strength » et l'unité « mM ». Le type est
    déduit d'une valeur d'exemple : numérique si elle se convertit en nombre, catégoriel sinon.
    """
    brut = " ".join(str(entete).split())
    m = _UNITE.match(brut)
    libelle = (m.group("libelle") if m else brut).strip()
    unite = (m.group("unite") if m else "").strip()
    numerique = False
    if exemple is not None and str(exemple).strip() != "":
        try:
            float(str(exemple).replace(",", "."))
            numerique = True
        except ValueError:
            numerique = False
    return Parametre(
        nom=PREFIXE_PERSONNALISE + _slug(libelle),
        libelle=libelle or brut, groupe="autre",
        type="continu" if numerique else "categoriel",
        unite=unite, defaut=None, pas=0.1, echelle=1.0,
        entete=brut, personnalise=True,
        aide="Paramètre déclaré dans le modèle de formulation de base.")


# ---------------------------------------------------------------------------------------------------
#  registre
# ---------------------------------------------------------------------------------------------------
class Registre:
    """Les paramètres connus d'un projet : ceux de l'application, plus les siens."""

    def __init__(self, parametres=PARAMETRES):
        self.parametres: tuple[Parametre, ...] = tuple(parametres)
        self.par_nom: dict[str, Parametre] = {p.nom: p for p in self.parametres}
        self.noms: tuple[str, ...] = tuple(p.nom for p in self.parametres)

    # ---- construction ---------------------------------------------------------------------------
    def avec(self, supplementaires) -> "Registre":
        """Nouveau registre enrichi ; un paramètre de même nom est remplacé, l'ordre est gardé."""
        par_nom = {p.nom: p for p in self.parametres}
        ordre = list(self.noms)
        for p in supplementaires:
            p = p if isinstance(p, Parametre) else Parametre(**p)
            if p.nom not in par_nom:
                ordre.append(p.nom)
            par_nom[p.nom] = p
        return Registre([par_nom[n] for n in ordre])

    def personnalises(self) -> list[Parametre]:
        return [p for p in self.parametres if p.personnalise]

    def par_entete(self, entete: str) -> Parametre | None:
        """Retrouve un paramètre depuis l'en-tête de colonne du modèle Excel."""
        cible = " ".join(str(entete).split()).lower()
        for p in self.parametres:
            if " ".join(p.entete_modele.split()).lower() == cible:
                return p
        return None

    # ---- description ----------------------------------------------------------------------------
    def descriptions(self) -> list[dict]:
        """Registre sérialisable, pour les formulaires et les listes de l'interface."""
        return [{
            "nom": p.nom, "libelle": p.libelle, "groupe": p.groupe,
            "groupe_libelle": GROUPES.get(p.groupe, p.groupe),
            "type": p.type, "unite": p.unite, "choix": list(p.choix),
            "bornes": list(p.bornes) if p.bornes else None, "defaut": p.defaut, "pas": p.pas,
            "aide": p.aide, "numerique": p.numerique, "personnalise": p.personnalise,
            "entete": p.entete_modele,
        } for p in self.parametres]

    def libelle_valeur(self, nom: str, valeur) -> str:
        if valeur is None or (isinstance(valeur, float) and not np.isfinite(valeur)):
            return "—"
        p = self.par_nom.get(nom)
        if p is None:
            return str(valeur)
        if p.type == "categoriel":
            return LIBELLES_VALEURS.get(str(valeur), str(valeur))
        try:
            v = float(valeur)
        except (TypeError, ValueError):
            return str(valeur)
        d = 2 if p.pas < 0.5 else (1 if p.pas < 1 else 0)
        return f"{v:.{d}f}" + (f" {p.unite}" if p.unite and not p.unite.startswith(":") else "")

    # ---- données --------------------------------------------------------------------------------
    def normaliser(self, condition: dict) -> dict:
        """Complète et convertit une condition : une valeur par paramètre connu."""
        out = {}
        for p in self.parametres:
            v = condition.get(p.nom, None)
            if v in ("", None):
                out[p.nom] = None
                continue
            if p.numerique:
                try:
                    out[p.nom] = float(str(v).replace(",", "."))
                except (TypeError, ValueError):
                    out[p.nom] = None
            else:
                out[p.nom] = str(v)
        return out

    def valeurs_distinctes(self, conditions: pd.DataFrame, nom: str) -> list:
        if conditions is None or len(conditions) == 0 or nom not in conditions.columns:
            return []
        s = conditions[nom].dropna()
        p = self.par_nom.get(nom)
        if p is not None and p.numerique:
            s = pd.to_numeric(s, errors="coerce").dropna().round(6)
        return sorted(s.unique().tolist(), key=lambda v: (isinstance(v, str), v))

    def axes_possibles(self, conditions: pd.DataFrame) -> list[dict]:
        """Paramètres utilisables comme axes d'optimisation, et pourquoi."""
        out = []
        for p in self.parametres:
            vals = self.valeurs_distinctes(conditions, p.nom)
            n = len(vals)
            out.append({
                "nom": p.nom, "libelle": p.libelle, "groupe": p.groupe,
                "personnalise": p.personnalise,
                "n_valeurs": n, "valeurs": vals[:12], "utilisable": n >= 2,
                "raison": "" if n >= 2 else
                          ("jamais renseigné dans les mesures du projet" if n == 0 else
                           f"une seule valeur mesurée ({self.libelle_valeur(p.nom, vals[0])}) : "
                           "le modèle ne peut rien en apprendre"),
            })
        return out

    def resume_condition(self, ligne, axes: tuple = ()) -> str:
        noms = list(axes) if axes else [n for n in self.noms if ligne.get(n) not in (None, "")]
        bouts = []
        for n in noms:
            v = ligne.get(n)
            if v is None or (isinstance(v, float) and not np.isfinite(v)):
                continue
            p = self.par_nom.get(n)
            bouts.append(f"{p.libelle if p else n} {self.libelle_valeur(n, v)}")
        return " · ".join(bouts) if bouts else "condition sans paramètre renseigné"


def en_dict(p: Parametre) -> dict:
    """Paramètre -> dictionnaire JSON, pour l'enregistrer dans le projet."""
    return {"nom": p.nom, "libelle": p.libelle, "groupe": p.groupe, "type": p.type,
            "unite": p.unite, "choix": list(p.choix), "bornes": list(p.bornes) if p.bornes else None,
            "defaut": p.defaut, "pas": p.pas, "echelle": p.echelle, "aide": p.aide,
            "entete": p.entete, "personnalise": p.personnalise}


def depuis_dict(d: dict) -> Parametre:
    """Dictionnaire enregistré -> paramètre."""
    champs = set(Parametre.__dataclass_fields__)
    propre = {k: v for k, v in dict(d).items() if k in champs}
    propre["choix"] = tuple(propre.get("choix") or ())
    bornes = propre.get("bornes")
    propre["bornes"] = tuple(bornes) if bornes else None
    propre.setdefault("personnalise", True)
    return Parametre(**propre)


#: registre livré avec l'application, sans paramètre personnalisé
BASE = Registre()

#: compatibilité : les modules qui n'ont pas besoin des paramètres d'un projet
PAR_NOM = BASE.par_nom
NOMS = BASE.noms


def descriptions() -> list[dict]:
    return BASE.descriptions()


def libelle_valeur(nom: str, valeur) -> str:
    return BASE.libelle_valeur(nom, valeur)


def normaliser(condition: dict) -> dict:
    return BASE.normaliser(condition)


def valeurs_distinctes(conditions: pd.DataFrame, nom: str) -> list:
    return BASE.valeurs_distinctes(conditions, nom)


def axes_possibles(conditions: pd.DataFrame) -> list[dict]:
    return BASE.axes_possibles(conditions)


def resume_condition(ligne, axes: tuple = ()) -> str:
    return BASE.resume_condition(ligne, axes)


# ---------------------------------------------------------------------------------------------------
#  formulation de référence proposée dans le modèle Excel
# ---------------------------------------------------------------------------------------------------
#: On ne pré-remplit que ce qui est **publié**. Un champ laissé à ``None`` n'est pas une valeur par
#: défaut déguisée : c'est une information que le fabricant ne donne pas.
SPIKEVAX = {
    "nom": "Moderna Spikevax (mRNA-1273)",
    "valeurs": {
        "IL": "SM-102", "helper": "DSPC", "sterol": "Cholesterol", "peg": "DMG-PEG2000",
        "pct_IL": 50.0, "pct_HL": 10.0, "pct_CHOL": 38.5, "pct_PEG": 1.5, "NP": 6.0,
    },
    "remarque": (
        "Moderna Spikevax (mRNA-1273). Lipid identities and molar ratios: FDA and EMA dossiers. "
        "N/P = 6: review literature only, no primary source. The formulation buffer and the process "
        "settings are NOT published by Moderna — the red cells are yours to fill in."
    ),
    "sources": [
        {"titre": "FDA — BLA 125752, description et composition du produit",
         "url": "https://phmpt.org/wp-content/uploads/2025/05/125752_S2_M3_32p1_description-and-composition.pdf"},
        {"titre": "EMA — Spikevax, rapport d'évaluation",
         "url": "https://www.ema.europa.eu/en/documents/variation-report/spikevax-previously-covid-19-vaccine-moderna-h-c-005791-ii-0111-g-epar-assessment-report-variation_en.pdf"},
        {"titre": "Revue — rapports molaires et N/P des LNP d'ARNm approuvés",
         "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC9474432/table/t0005"},
    ],
}
