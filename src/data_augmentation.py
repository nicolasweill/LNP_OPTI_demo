"""Données de l'étape 03 — augmentation de la littérature.

Trois apports par rapport à l'étape 02 :

1. **Colonnes de conditions expérimentales et de mesure** ajoutées à l'Atlas
   (classeur ``LNP_Atlas_additional_features_corrected.xlsx``). Elles portent
   l'hypothèse de la stratégie 1 : si l'écart entre publications vient de la
   façon de mesurer, le dire au modèle devrait le réduire.
2. **Le custom dataset** (``custom_dataset_final.xlsx``) : 392 formulations
   de 10 publications, centrées sur le SM-102 et les changements de tampon,
   annotées beaucoup plus finement que l'Atlas.
3. **Le texte libre des conditions de mesure**, transformé en variables
   structurées (appareil, métrique de taille, milieu de dilution). Le milieu
   dans lequel un potentiel zêta est mesuré — eau ou PBS — change le signe
   et l'ordre de grandeur du résultat : c'est le candidat le plus crédible
   pour expliquer l'écart entre laboratoires.

Les deux bases sont ramenées à un schéma commun pour pouvoir être empilées
(:func:`charger_combine`), l'Atlas restant utilisable seul.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

from . import data_litterature as dl

RACINE = Path(__file__).resolve().parent.parent
DONNEES_03 = RACINE / "donnees" / "litterature"
CLASSEUR_CUSTOM = DONNEES_03 / "custom_dataset_final.xlsx"

#: cibles de l'étape 03 — la TE est traitée à part (section 3.2.1)
CIBLES_03 = dl.CIBLES_ATLAS


# =========================================================================
#  Nettoyage des sentinelles
# =========================================================================

#: toutes les façons dont les deux bases écrivent « non rapporté »
_SENTINELLES = {
    "", "nr", "n/a", "na", "nan", "none", "null", "-", "--",
    "non precise", "non precisee", "non precises", "non precisees",
    "non mesure", "non mesuree", "non rapporte", "non rapportee",
    "non rapportes", "non rapportees", "non montree", "inconnu",
}


def _sans_accent(x: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", x)
                   if unicodedata.category(c) != "Mn")


def nettoyer_sentinelles(s: pd.Series) -> pd.Series:
    """Remplace par NaN toutes les écritures de « non rapporté ».

    Les deux classeurs utilisent une dizaine d'orthographes différentes ; les
    laisser passer fabriquerait une modalité « NR » qui, en pratique, est un
    identifiant de publication déguisé. On préfère un vrai manquant, que
    :func:`data_litterature.construire_X` signalera par un indicateur
    explicite.
    """
    t = s.astype("string")
    cle = t.str.strip().str.lower().map(lambda v: _sans_accent(v) if isinstance(v, str) else v)
    return t.where(~cle.isin(_SENTINELLES), other=pd.NA)


def num_sentinelles(s: pd.Series) -> pd.Series:
    """Variante numérique de :func:`nettoyer_sentinelles`."""
    return pd.to_numeric(nettoyer_sentinelles(s), errors="coerce")


# =========================================================================
#  Texte libre des conditions de mesure -> variables structurées
# =========================================================================

#: appareil de granulométrie, dans l'ordre de spécificité décroissante
_APPAREILS_DLS = [
    ("zetasizer_advance", r"zetasizer\s+(advance|ultra|zsp)"),
    ("zetasizer_nano", r"zetasizer\s*(nano|zen|zs90|nano-?zs|zs)"),
    ("zetasizer_autre", r"zetasizer|malvern"),
    ("zetapals", r"zetapals|brookhaven"),
    ("dynapro", r"dynapro|wyatt"),
    ("cryo_met", r"cryo-?met|cryo-?tem"),
    ("tda", r"taylor dispersion|\btda\b"),
]

#: métrique de taille rapportée — un Z-average et une moyenne en nombre sur
#: la même suspension peuvent différer de plusieurs dizaines de nanomètres
_METRIQUES_DLS = [
    ("z_average", r"z-?average|cumulant"),
    ("moyenne_nombre", r"moyenne en nombre|pondere en nombre|en nombre"),
    ("pic_intensite", r"pic le plus intense|intensite du pic|pic .*intensite"),
    ("moyenne_intensite", r"intensite|hydrodynamique"),
]

#: milieu de dilution, pour la taille comme pour le zêta
_MILIEUX = [
    ("pbs", r"\bp?d?bs\b|phosphate"),
    ("eau", r"\beaux?\b|deionisee|desionisee|ultrapure|depc|milli-?q"),
    ("kcl", r"\bkcl\b"),
    ("citrate", r"citrate"),
    ("acetate", r"acetate"),
    ("tampon_final", r"buffer final|tampon final|saline|tris"),
]


def _premier_motif(texte: str, motifs: list[tuple[str, str]],
                   defaut: float | str = np.nan) -> float | str:
    for nom, rx in motifs:
        if re.search(rx, texte):
            return nom
    return defaut


def _prepare(serie: pd.Series) -> pd.Series:
    """Minuscules sans accent ; les sentinelles deviennent la chaîne vide."""
    t = nettoyer_sentinelles(serie).fillna("")
    return t.map(lambda v: _sans_accent(str(v)).lower())


def parser_dls(serie: pd.Series) -> pd.DataFrame:
    """Décompose ``DLS_conditions`` en variables exploitables.

    Renvoie l'appareil, la métrique de taille, le milieu de dilution, et
    trois indicateurs disant si la dilution, l'angle et la température ont
    été rapportés. Un champ « rapporté » est en soi une information : les
    équipes qui documentent leur angle ne sont pas les mêmes que celles qui
    ne le font pas.
    """
    t = _prepare(serie)
    vide = t.eq("")

    def _nr(motif: str, col: str) -> pd.Series:
        """Vrai si l'élément est présent ET pas déclaré « NR » juste après."""
        present = t.str.contains(motif, regex=True)
        declare_nr = t.str.contains(rf"{motif}[^;]*\bnr\b|{motif}[^;]*non rapporte",
                                    regex=True)
        return (present & ~declare_nr).astype(float).mask(vide).rename(col)

    out = pd.DataFrame({
        "dls_appareil": t.map(lambda v: _premier_motif(v, _APPAREILS_DLS, "autre")
                              if v else np.nan),
        "dls_metrique": t.map(lambda v: _premier_motif(v, _METRIQUES_DLS)
                              if v else np.nan),
        "dls_milieu": t.map(lambda v: _premier_motif(v, _MILIEUX) if v else np.nan),
    }, index=serie.index)
    out["dls_dilution_rapportee"] = _nr(r"dilution|dilue", "x")
    out["dls_angle_rapporte"] = _nr(r"angle", "x")
    out["dls_temp_rapportee"] = _nr(r"temperature|deg\s?c|\bc\b", "x")
    # l'angle chiffré quand il est donné (173, 90, 165 degrés...)
    out["dls_angle_deg"] = (t.str.extract(r"angle[^0-9]{0,18}(\d{2,3})", expand=False)
                            .astype(float))
    out["dls_renseigne"] = (~vide).astype(float)
    return out


def parser_zeta(serie: pd.Series) -> pd.DataFrame:
    """Décompose ``zeta_conditions``.

    Le milieu est la variable qui compte : un zêta mesuré dans l'eau est
    typiquement très négatif, le même échantillon dans du PBS est proche de
    zéro par écrantage. Une base qui mélange les deux sans le dire produit
    mécaniquement un effet d'article.
    """
    t = _prepare(serie)
    vide = t.eq("")
    non_mesure = t.str.contains(r"non mesure|pas de mesure", regex=True)

    out = pd.DataFrame({
        "zeta_appareil": t.map(lambda v: _premier_motif(v, _APPAREILS_DLS, "autre")
                               if v else np.nan),
        "zeta_milieu": t.map(lambda v: _premier_motif(v, _MILIEUX) if v else np.nan),
    }, index=serie.index)
    out.loc[non_mesure, ["zeta_appareil", "zeta_milieu"]] = np.nan
    out["zeta_milieu_rapporte"] = out["zeta_milieu"].notna().astype(float)
    out["zeta_renseigne"] = (~vide & ~non_mesure).astype(float)
    return out


# =========================================================================
#  LNP Atlas enrichi
# =========================================================================

#: colonnes de conditions ajoutées par le classeur corrigé, hors annotations
COLONNES_AJOUTEES_ATLAS = [
    "lipid_RNA_w_w", "IL_RNA_w_w", "payload_nt",
    "lipid_conc_organic_mg_mL", "lipid_conc_organic_mM", "lipid_conc_final_mg_mL",
    "final_buffer_species", "final_buffer_mM", "final_pH", "final_NaCl_mM",
    "sucrose_mM", "final_ionic_strength_mM",
    "EE_assay_kit_code", "EE_lysis_triton_pct", "measurement_stage",
    "zeta_conditions", "DLS_conditions",
]

#: celles qui sont numériques une fois les sentinelles retirées
_NUMERIQUES_AJOUTEES = {
    "lipid_RNA_w_w", "IL_RNA_w_w", "payload_nt", "lipid_conc_organic_mg_mL",
    "lipid_conc_organic_mM", "lipid_conc_final_mg_mL", "final_buffer_mM",
    "final_pH", "final_NaCl_mM", "sucrose_mM", "final_ionic_strength_mM",
    "EE_lysis_triton_pct",
}


def charger_atlas_03(chemin_base: Path | None = None,
                     chemin_enrichi: Path | None = None) -> pd.DataFrame:
    """Atlas de l'étape 02, augmenté des colonnes de conditions de l'étape 03.

    Les deux classeurs décrivent les mêmes 1135 lignes dans le même ordre
    (``lnp_id`` identique) ; la fusion est donc une simple jointure. On
    conserve la version de l'étape 02 pour les colonnes communes, afin que
    les baselines restent strictement comparables à celles déjà publiées
    dans le rapport.
    """
    base = dl.charger_atlas(chemin_base)
    enrichi = pd.read_excel(
        chemin_enrichi or (dl.DONNEES_02 / "LNP_Atlas_additional_features_corrected.xlsx"),
        sheet_name="bdd_finale_std")

    if not base["lnp_id"].equals(enrichi["lnp_id"]):
        raise ValueError("les deux classeurs de l'Atlas ne sont plus alignés")

    ajout = enrichi[COLONNES_AJOUTEES_ATLAS].copy()
    for col in COLONNES_AJOUTEES_ATLAS:
        ajout[col] = (num_sentinelles(ajout[col]) if col in _NUMERIQUES_AJOUTEES
                      else nettoyer_sentinelles(ajout[col]))

    d = pd.concat([base, ajout], axis=1)
    d = pd.concat([d, parser_dls(d["DLS_conditions"]),
                   parser_zeta(d["zeta_conditions"])], axis=1)
    d["base"] = "LNP Atlas"
    return d


# =========================================================================
#  Custom dataset
# =========================================================================

#: custom -> schéma de l'Atlas
_RENOMMAGE_CUSTOM = {
    "doi": "paper_id",
    "EE_pct": "encapsulation_efficiency_percent",
    "cqa_size_nm": "particle_size_nm",
    "cqa_PDI": "pdi",
    "cqa_zeta_mV": "zeta_potential_mv",
    "IL_name": "ionizable_lipid",
    "helper_name": "helper_lipid",
    "sterol_name": "sterol_lipid",
    "PEG_name": "peg_lipid",
    "mol_pct_IL": "ratio_ionizable",
    "mol_pct_helper": "ratio_helper",
    "mol_pct_chol": "ratio_sterol",
    "mol_pct_PEG": "ratio_peg",
    "TFR_mL_min": "total_flow_rate_ml_min",
    "FRR_aq_org": "flow_rate_ratio_aq_over_org",
    "aq_buffer_species": "aq_buffer_type",
    "aq_pH": "aq_ph",
}

#: cargo du custom -> couple (target_type, cargo_class) du schéma Atlas
_CARGO_CUSTOM = {
    "Fluc_mRNA_m1psi": ("mRNA", "luciferase"),
    "Fluc_mRNA_moU": ("mRNA", "luciferase"),
    "Fluc_mRNA": ("mRNA", "luciferase"),
    "Fluc_mRNA_DiR": ("mRNA", "luciferase"),
    "Cy5_Fluc_mRNA": ("mRNA", "luciferase"),
    "saRNA_luc": ("mRNA", "luciferase"),
    "GrL_mRNA": ("mRNA", "other"),
    "EGFP_mRNA_moU": ("mRNA", "gfp"),
    "polyA": ("polyA", "other"),
    "ASO": ("ASO", "aso"),
    "siRNA": ("siRNA", "sirna_gene"),
    "aptamer": ("aptamer", "other"),
    "aucun": ("empty", "empty"),
}


def charger_custom(chemin: Path | None = None) -> pd.DataFrame:
    """Custom dataset ramené au schéma de l'Atlas.

    392 formulations, 10 publications, aucune en commun avec l'Atlas. Le
    SM-102 y pèse 141 lignes, contre 11 dans tout l'Atlas : c'est l'apport
    principal pour les données de McGill, qui emploient ce lipide.
    """
    chemin = chemin or CLASSEUR_CUSTOM
    std = pd.read_excel(chemin, sheet_name="bdd_finale_std")
    d = std.rename(columns=_RENOMMAGE_CUSTOM)

    for col, cible in [("NP_ratio_any", "np_ratio")]:
        d[cible] = num_sentinelles(d[col])
    d["np_ratio_source"] = nettoyer_sentinelles(std["np_ratio_source"])

    # cargo : deux colonnes du schéma Atlas tirées d'un seul code
    paire = std["cargo_code"].map(lambda v: _CARGO_CUSTOM.get(str(v).strip(),
                                                              ("other", "other")))
    d["target_type"] = [p[0] for p in paire]
    d["cargo_class"] = [p[1] for p in paire]

    # [ARN] : le custom est en mg/mL, l'Atlas en µg/mL
    d["nucleic_acid_conc_ug_per_ml"] = num_sentinelles(std["payload_conc_mg_mL"]) * 1000

    for col in ["lipid_RNA_w_w", "IL_RNA_w_w", "payload_nt", "mixing_time_sec",
                "process_temp_c", "storage_temp_c", "storage_ph", "filter_pore_um",
                "lipid_conc_organic_mg_mL", "lipid_conc_organic_mM",
                "lipid_conc_final_mg_mL", "final_buffer_mM", "final_pH",
                "final_NaCl_mM", "sucrose_mM", "final_ionic_strength_mM",
                "EE_lysis_triton_pct", "aq_buffer_mM", "aq_ph",
                "post_dialysis", "post_ultrafiltration", "post_filtration",
                "org_ethanol_percent", "total_flow_rate_ml_min",
                "flow_rate_ratio_aq_over_org", "dose_mg_per_kg"]:
        if col in d:
            d[col] = num_sentinelles(d[col])
        else:
            d[col] = np.nan

    for col in ["storage_buffer_type", "final_buffer_species", "EE_assay_kit_code",
                "measurement_stage", "DLS_conditions", "zeta_conditions",
                "method_family", "device_family", "aq_buffer_type"]:
        d[col] = nettoyer_sentinelles(d[col]) if col in d else pd.NA

    # SMILES : absents de la feuille std, présents dans la feuille chimique
    chem = pd.read_excel(chemin, sheet_name="bdd_finale_add_chem_features")
    for source, cible in [("IL_SMILES", "ionizable_lipid_smiles"),
                          ("helper_SMILES", "helper_lipid_smiles"),
                          ("sterol_SMILES", "sterol_lipid_smiles"),
                          ("PEG_SMILES", "peg_lipid_smiles")]:
        d[cible] = nettoyer_sentinelles(chem[source]).values
    d["peg_family"] = nettoyer_sentinelles(chem["peg_family"]).values
    d["helper_family"] = nettoyer_sentinelles(chem["helper_family"]).values
    d["peg_mw_da"] = num_sentinelles(chem["PEG_block_Da"]).values

    # colonnes du schéma Atlas que le custom ne porte pas
    for col in ["ratio_order", "route", "species", "mouse_strain",
                "cell_line_main", "cargo_is_multiple", "method_is_multiple",
                "animal_is_multiple", "cell_is_multiple", "paper_journal"]:
        if col not in d:
            d[col] = np.nan

    d["lnp_id"] = std["id"]
    d["ratio_estimated"] = num_sentinelles(std["ratio_estimated"]).fillna(0.0)
    d = pd.concat([d, parser_dls(d["DLS_conditions"]),
                   parser_zeta(d["zeta_conditions"])], axis=1)
    d["base"] = "Custom"

    # mêmes bornes physiques que l'Atlas
    for col, (bas, haut) in {"particle_size_nm": (10, 1000), "pdi": (0, 1),
                             "encapsulation_efficiency_percent": (0, 100),
                             "zeta_potential_mv": (-100, 100)}.items():
        v = pd.to_numeric(d[col], errors="coerce")
        d[col] = v.where(v.between(bas, haut))
    return d


def charger_custom_chimie(chemin: Path | None = None) -> pd.DataFrame:
    """Feuille des descripteurs chimiques du custom, indexée comme la feuille std."""
    chem = pd.read_excel(chemin or CLASSEUR_CUSTOM,
                         sheet_name="bdd_finale_add_chem_features")
    return chem.set_index("id")


def charger_custom_te(chemin: Path | None = None) -> pd.DataFrame:
    """Feuille de transfection du custom (563 mesures, 7 publications).

    Les valeurs ne sont pas commensurables d'une publication à l'autre
    (RLU lus sur un graphique, repliement par rapport à un contrôle, ...) ;
    la colonne ``normalisation`` dit ce que chaque valeur représente. Cette
    feuille n'entre pas dans les baselines de la section 3.1 ; elle sert à
    la section 3.2.1.
    """
    te = pd.read_excel(chemin or CLASSEUR_CUSTOM, sheet_name="transfection_efficiency")
    te["value"] = pd.to_numeric(te["value"], errors="coerce")
    return te


def charger_combine(**kw) -> pd.DataFrame:
    """Atlas enrichi et custom empilés sur le schéma commun (73 publications)."""
    a, c = charger_atlas_03(**kw), charger_custom()
    communes = [col for col in a.columns if col in c.columns]
    d = pd.concat([a[communes], c[communes]], ignore_index=True)
    d["lnp_id"] = d["lnp_id"].astype(str)
    return d


# =========================================================================
#  Blocs de variables
# =========================================================================

#: conditions de formulation ajoutées (phase organique, tampon final…)
BLOC_CONDITIONS = [
    "lipid_RNA_w_w", "IL_RNA_w_w", "payload_nt",
    "lipid_conc_organic_mg_mL", "lipid_conc_organic_mM", "lipid_conc_final_mg_mL",
    "final_buffer_species", "final_buffer_mM", "final_pH", "final_NaCl_mM",
    "sucrose_mM", "final_ionic_strength_mM",
]

#: conditions de **mesure** : c'est le bloc que la stratégie 1 teste vraiment
BLOC_MESURE = [
    "measurement_stage", "EE_assay_kit_code", "EE_lysis_triton_pct",
    "dls_appareil", "dls_metrique", "dls_milieu", "dls_dilution_rapportee",
    "dls_angle_rapporte", "dls_temp_rapportee", "dls_angle_deg", "dls_renseigne",
    "zeta_appareil", "zeta_milieu", "zeta_milieu_rapporte", "zeta_renseigne",
]

#: jeux comparés à la section 3.1, du plus pauvre au plus riche
JEUX_03 = {
    "base (étape 02)": dl.FORMULATION_ATLAS + dl.CONTEXTE_ATLAS,
    "+ conditions": dl.FORMULATION_ATLAS + dl.CONTEXTE_ATLAS + BLOC_CONDITIONS,
    "+ mesure": dl.FORMULATION_ATLAS + dl.CONTEXTE_ATLAS + BLOC_MESURE,
    "+ conditions + mesure": (dl.FORMULATION_ATLAS + dl.CONTEXTE_ATLAS
                              + BLOC_CONDITIONS + BLOC_MESURE),
}


def jeu_03(d: pd.DataFrame, nom: str, chimie: pd.DataFrame | None = None) -> pd.DataFrame:
    """Matrice de variables d'un des jeux de la section 3.1.

    Les colonnes absentes de ``d`` (le custom ne porte pas tout le schéma de
    l'Atlas) sont simplement ignorées, ce qui permet d'appeler la même
    fonction sur l'Atlas seul, le custom seul ou les deux empilés.
    """
    if nom not in JEUX_03:
        raise KeyError(f"jeu inconnu : {nom}")
    colonnes = [c for c in JEUX_03[nom] if c in d.columns]
    return dl.construire_X(d, colonnes, chimie=chimie)


def couverture(d: pd.DataFrame, colonnes: list[str],
               groupes: pd.Series | None = None) -> pd.DataFrame:
    """Taux de renseignement d'un bloc de colonnes, par ligne et par publication.

    Sert à qualifier honnêtement l'apport de la stratégie 1 : une variable
    renseignée dans trois publications sur soixante-trois ne peut pas
    expliquer l'écart entre laboratoires, quelle que soit sa pertinence
    physique.
    """
    groupes = groupes if groupes is not None else d["paper_id"].astype(str)
    lignes = []
    for col in colonnes:
        if col not in d.columns:
            continue
        rempli = d[col].notna()
        lignes.append({
            "variable": col,
            "lignes": int(rempli.sum()),
            "part_lignes": float(rempli.mean()),
            "publications": int(groupes[rempli].nunique()),
            "part_publications": float(groupes[rempli].nunique() / groupes.nunique()),
            "modalites": int(d.loc[rempli, col].nunique()),
        })
    return (pd.DataFrame(lignes)
            .sort_values("part_publications", ascending=False)
            .reset_index(drop=True))
