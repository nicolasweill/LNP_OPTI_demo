"""Chargement et mise en variables des deux bases de la littérature.

Deux bases, deux rôles complémentaires :

* **LNP Atlas** (Song, Baek & Seo, *Sci Data* 2026) : taille, PDI, potentiel
  zêta et efficacité d'encapsulation (EE), extraits de 63 publications.
  Aucune efficacité de transfection.
* **LNPDB** (Collins *et al.*, *Nat Commun* 2026) : efficacité de transfection
  (TE) seule, 19 528 formulations de 42 publications, cible standardisée par
  publication et par contexte de livraison.

Les deux bases sont donc disjointes du point de vue des cibles : on ne peut
pas entraîner un modèle multi-cibles, et chaque cible a sa propre base.

Point de vocabulaire : dans tout ce module, un **groupe** est une
publication (`paper_id` dans l'Atlas, `Experiment_ID` dans la LNPDB). C'est
l'unité de découpage qui compte pour une évaluation honnête.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
# jeux de la littérature (LNPDB, LNP Atlas, custom dataset) : NON distribués, à déposer ici (voir README)
DOSSIER_02 = RACINE / "donnees" / "litterature"
DONNEES_02 = DOSSIER_02

#: copie, dans le projet, des fichiers du dépôt `evancollins1/LNPDB` dont
#: l'étape 02 a besoin : la base mise en forme pour LiON et les prédictions
#: des modèles LiON sur les publications tenues à l'écart.
DEPOT_LNPDB = DONNEES_02 / "lnpdb_lion"

#: dépôt d'origine, hors projet : utilisé en repli si la copie est absente
DEPOT_LNPDB_ORIGINE = DONNEES_02 / "LNPDB_for_LiON"


def _depot(depot: Path | None) -> Path:
    if depot is not None:
        return depot
    return DEPOT_LNPDB if DEPOT_LNPDB.is_dir() else DEPOT_LNPDB_ORIGINE

# --- cibles ---------------------------------------------------------------

#: cibles disponibles dans l'Atlas, avec leur nom lisible et leur unité
CIBLES_ATLAS = {
    "particle_size_nm": ("Taille", "nm"),
    "pdi": ("PDI", ""),
    "encapsulation_efficiency_percent": ("EE", "%"),
    "zeta_potential_mv": ("Potentiel zêta", "mV"),
}

#: cible de la LNPDB (efficacité de transfection standardisée par étude)
CIBLE_LNPDB = "Experiment_value"

#: colonnes qui identifient la publication : jamais en entrée d'un modèle
#: prédictif, seulement dans le test d'identifiabilité de la section 3.
IDENTIFIANTS_ATLAS = ["paper_id", "paper_journal", "paper_year", "lnp_id"]


# =========================================================================
#  LNP Atlas
# =========================================================================

def charger_atlas(chemin: Path | None = None) -> pd.DataFrame:
    """Charge l'Atlas nettoyé (`LNP_atlas_cleaned_splitted.xlsx`).

    Le nettoyage lui-même a été fait en amont (correction de l'ordre des
    ratios, N/P recalculé, décomposition des champs de texte libre) ; on se
    contente ici de typer les colonnes et de vérifier les invariants.
    """
    chemin = chemin or (DONNEES_02 / "LNP_atlas_cleaned_splitted.xlsx")
    d = pd.read_excel(chemin)

    # bornes physiques : une valeur hors borne est une erreur d'extraction
    bornes = {
        "particle_size_nm": (10, 1000),
        "pdi": (0, 1),
        "encapsulation_efficiency_percent": (0, 100),
        "zeta_potential_mv": (-100, 100),
    }
    for col, (bas, haut) in bornes.items():
        hors = d[col].notna() & ((d[col] < bas) | (d[col] > haut))
        if hors.any():
            d.loc[hors, col] = np.nan

    d["ratio_estimated"] = d["ratio_estimated"].astype(float)
    return d


def charger_atlas_enrichi(chemin: Path | None = None) -> pd.DataFrame:
    """Charge les deux feuilles du classeur enrichi (étape 03).

    Renvoie la feuille « std » fusionnée avec la feuille des descripteurs
    chimiques sur `lnp_id`. N'est pas utilisée par la baseline de l'étape 02 ;
    elle sert aux comparaisons de l'étape 03.
    """
    chemin = chemin or (DONNEES_02 / "LNP_Atlas_additional_features_corrected.xlsx")
    std = pd.read_excel(chemin, sheet_name="bdd_finale_std")
    chem = pd.read_excel(chemin, sheet_name="bdd_finale_add_chem_features")
    communes = [c for c in chem.columns if c in std.columns and c != "lnp_id"]
    return std.merge(chem.drop(columns=communes), on="lnp_id", how="left")


#: variables de **formulation** : ce que l'on choisit en concevant la LNP
FORMULATION_ATLAS = [
    "ionizable_lipid", "helper_lipid", "sterol_lipid", "peg_lipid",
    "helper_family", "peg_family", "peg_mw_da",
    "ratio_ionizable", "ratio_helper", "ratio_sterol", "ratio_peg",
    "ratio_estimated", "ratio_order",
    "np_ratio", "np_ratio_source",
    "target_type", "cargo_class", "cargo_is_multiple",
    "nucleic_acid_conc_ug_per_ml",
]

#: variables de **contexte expérimental** : le protocole et l'appareil, pas
#: la formulation. C'est ce jeu que l'on isole pour le test
#: d'identifiabilité de la publication.
CONTEXTE_ATLAS = [
    "method_family", "method_is_multiple", "device_family",
    "total_flow_rate_ml_min", "flow_rate_ratio_aq_over_org", "mixing_time_sec",
    "aq_buffer_type", "aq_buffer_mM", "aq_ph", "org_ethanol_percent",
    "storage_buffer_type", "storage_ph", "storage_temp_c", "process_temp_c",
    "post_dialysis", "post_filtration", "post_ultrafiltration",
    "filter_pore_um",
    "route", "species", "mouse_strain", "animal_is_multiple",
    "cell_line_main", "cell_is_multiple", "dose_mg_per_kg",
]

#: colonnes SMILES exploitées pour la chimie
SMILES_ATLAS = [
    "ionizable_lipid_smiles", "helper_lipid_smiles",
    "sterol_lipid_smiles", "peg_lipid_smiles",
]

#: contexte « minimal » : les trois descripteurs de protocole qu'une
#: publication donne toujours. Sert de point bas au test d'identifiabilité.
CONTEXTE_MINIMAL_ATLAS = ["method_family", "aq_buffer_type", "target_type"]

#: les trois jeux de variables comparés dans tout l'étape 02
JEUX_ATLAS = {
    "formulation": FORMULATION_ATLAS,
    "formulation+contexte": FORMULATION_ATLAS + CONTEXTE_ATLAS,
    "formulation+contexte+chimie": FORMULATION_ATLAS + CONTEXTE_ATLAS,
}


# =========================================================================
#  Descripteurs moléculaires
# =========================================================================

#: les 9 descripteurs retenus par Iancu et al. 2026, pour comparabilité
_DESCRIPTEURS = (
    "MW", "cLogP", "TPSA", "HBD", "HBA", "RotB", "FormalCharge",
    "FractionCSP3", "Missing",
)


def descripteurs_smiles(smiles: str | float) -> dict[str, float]:
    """Neuf descripteurs RDKit d'un SMILES, et un indicateur de structure
    manquante (pas d'imputation silencieuse)."""
    from rdkit import Chem, RDLogger
    from rdkit.Chem import Crippen, Descriptors, rdMolDescriptors

    RDLogger.DisableLog("rdApp.*")
    vide = {n: 0.0 for n in _DESCRIPTEURS}
    if not isinstance(smiles, str) or not smiles.strip():
        vide["Missing"] = 1.0
        return vide
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        vide["Missing"] = 1.0
        return vide
    return {
        "MW": Descriptors.MolWt(mol),
        "cLogP": Crippen.MolLogP(mol),
        "TPSA": rdMolDescriptors.CalcTPSA(mol),
        "HBD": rdMolDescriptors.CalcNumHBD(mol),
        "HBA": rdMolDescriptors.CalcNumHBA(mol),
        "RotB": rdMolDescriptors.CalcNumRotatableBonds(mol),
        "FormalCharge": Chem.GetFormalCharge(mol),
        "FractionCSP3": rdMolDescriptors.CalcFractionCSP3(mol),
        "Missing": 0.0,
    }


def morgan_bits(smiles_serie: pd.Series, n_bits: int = 512, rayon: int = 2,
                prefixe: str = "mfp") -> pd.DataFrame:
    """Empreintes de Morgan pliées sur `n_bits`, en table dense.

    Les SMILES sont mis en cache : l'Atlas ne compte que 270 lipides
    ionisables distincts pour 1 135 lignes, la LNPDB 12 228 pour 18 858.
    """
    from rdkit import Chem, RDLogger
    from rdkit.Chem import rdFingerprintGenerator

    RDLogger.DisableLog("rdApp.*")
    gen = rdFingerprintGenerator.GetMorganGenerator(radius=rayon, fpSize=n_bits)

    cache: dict[str, np.ndarray] = {}
    zero = np.zeros(n_bits, dtype=np.uint8)

    def vecteur(s):
        if not isinstance(s, str) or not s.strip():
            return zero
        if s not in cache:
            mol = Chem.MolFromSmiles(s)
            cache[s] = (zero if mol is None
                        else np.asarray(gen.GetFingerprintAsNumPy(mol),
                                        dtype=np.uint8))
        return cache[s]

    mat = np.vstack([vecteur(s) for s in smiles_serie])
    cols = [f"{prefixe}_{i}" for i in range(n_bits)]
    return pd.DataFrame(mat, columns=cols, index=smiles_serie.index)


def chimie_atlas(d: pd.DataFrame, n_bits: int = 512,
                 freq_min: float = 0.01) -> pd.DataFrame:
    """Bloc chimique de l'Atlas : descripteurs des quatre lipides, plus les
    empreintes de Morgan du lipide ionisable.

    Les bits constants ou quasi constants sont retirés (`freq_min`) : sans
    cela on ajoute 450 colonnes de zéros, qui ne font que diluer les
    importances par permutation.
    """
    blocs = []
    for col in SMILES_ATLAS:
        court = col.replace("_lipid_smiles", "").replace("ionizable", "IL") \
                   .replace("helper", "HL").replace("sterol", "CHL") \
                   .replace("peg", "PEG")
        desc = pd.DataFrame([descripteurs_smiles(s) for s in d[col]],
                            index=d.index)
        desc.columns = [f"{court}_{c}" for c in desc.columns]
        blocs.append(desc)

    fp = morgan_bits(d["ionizable_lipid_smiles"], n_bits=n_bits, prefixe="IL_mfp")
    freq = fp.mean(axis=0)
    fp = fp.loc[:, (freq >= freq_min) & (freq <= 1 - freq_min)]
    blocs.append(fp)

    bloc = pd.concat(blocs, axis=1)
    return bloc.loc[:, bloc.nunique() > 1]


# =========================================================================
#  Mise en matrice
# =========================================================================

def construire_X(d: pd.DataFrame, colonnes: list[str],
                 chimie: pd.DataFrame | None = None) -> pd.DataFrame:
    """Matrice de variables : numériques telles quelles, catégorielles en
    codage disjonctif, valeurs manquantes signalées par un indicateur.

    On n'impute pas en amont : l'imputation (médiane d'entraînement) est
    faite dans le pipeline d'évaluation, pli par pli, pour ne rien faire
    fuiter du test vers l'entraînement. Ici on se contente d'ajouter, pour
    chaque colonne numérique trouée, une colonne `<nom>_manquant` — la
    manquance est en soi un indice de protocole, et c'est une information
    que la littérature porte réellement.
    """
    morceaux = []
    for col in colonnes:
        s = d[col]
        if pd.api.types.is_bool_dtype(s):
            morceaux.append(s.astype(float).rename(col))
        elif pd.api.types.is_numeric_dtype(s):
            morceaux.append(s.astype(float).rename(col))
            if s.isna().any():
                morceaux.append(s.isna().astype(float).rename(f"{col}_manquant"))
        else:
            t = s.astype("string").fillna("__absent__")
            muet = pd.get_dummies(t, prefix=col, dtype=float)
            morceaux.append(muet)

    X = pd.concat(morceaux, axis=1)
    if chimie is not None:
        X = pd.concat([X, chimie], axis=1)
    # colonnes constantes : sans information, et elles faussent les
    # importances par permutation
    return X.loc[:, X.nunique(dropna=False) > 1]


def jeux_identifiabilite_atlas(d: pd.DataFrame,
                               cache: dict | None = None) -> dict[str, pd.DataFrame]:
    """Les cinq blocs de prédicteurs du test d'identifiabilité.

    Mêmes découpages que Iancu et al. 2026, pour que les exactitudes soient
    comparables aux leurs : chimie du lipide ionisable seule, formulation
    complète, contexte minimal, contexte expérimental complet, et tout.
    """
    if cache is not None and "atlas" in cache:
        chimie = cache["atlas"]
    else:
        chimie = chimie_atlas(d)
        if cache is not None:
            cache["atlas"] = chimie
    chimie_il = chimie.loc[:, chimie.columns.str.startswith("IL_")]

    formulation = construire_X(d, FORMULATION_ATLAS)
    contexte = construire_X(d, CONTEXTE_ATLAS)
    minimal = construire_X(d, CONTEXTE_MINIMAL_ATLAS)
    return {
        "chimie du lipide ionisable": chimie_il,
        "formulation complète": pd.concat([formulation, chimie], axis=1),
        "contexte minimal": minimal,
        "contexte expérimental": contexte,
        "tout combiné": pd.concat([formulation, contexte, chimie], axis=1),
    }


def jeu_atlas(d: pd.DataFrame, nom_jeu: str,
              cache_chimie: dict | None = None) -> pd.DataFrame:
    """Construit la matrice d'un des trois jeux de variables de l'Atlas."""
    if nom_jeu not in JEUX_ATLAS:
        raise KeyError(f"jeu inconnu : {nom_jeu}")
    chimie = None
    if nom_jeu.endswith("chimie"):
        if cache_chimie is not None and "atlas" in cache_chimie:
            chimie = cache_chimie["atlas"]
        else:
            chimie = chimie_atlas(d)
            if cache_chimie is not None:
                cache_chimie["atlas"] = chimie
    return construire_X(d, JEUX_ATLAS[nom_jeu], chimie=chimie)


# =========================================================================
#  LNPDB
# =========================================================================

def charger_lnpdb(depot: Path | None = None) -> pd.DataFrame:
    """Charge la LNPDB telle que LiON la consomme.

    Le dépôt des auteurs fournit la base déjà mise en forme pour LiON :
    `all_data_metadata.csv` (identifiants, SMILES, cible),
    `all_data_extra_x.csv` (92 variables de formulation et de contexte, déjà
    en codage disjonctif). C'est ce jeu exact qui a servi à entraîner les
    modèles LiON dont on lit les prédictions plus bas : utiliser le même
    évite toute différence de préparation dans la comparaison.

    La cible est déjà standardisée par publication (moyenne 0, écart-type 1
    dans chacune des 40 études). Conséquence directe : **la variance entre
    publications a été retirée de la cible par construction**, et prédire 0
    partout est la meilleure prédiction sans information. Tout Q² négatif en
    découpage par publication signifie donc « pire que ne rien prédire ».
    """
    depot = _depot(depot)
    meta = pd.read_csv(depot / "all_data_metadata.csv")
    extra = pd.read_csv(depot / "all_data_extra_x.csv")
    if len(meta) != len(extra):
        raise ValueError("metadata et extra_x de longueurs différentes")
    d = pd.concat([meta.reset_index(drop=True), extra.reset_index(drop=True)],
                  axis=1)
    d["groupe"] = d["Experiment_ID"]
    return d


def jeux_lnpdb(d: pd.DataFrame, n_bits: int = 512,
               freq_min: float = 0.005) -> dict[str, pd.DataFrame]:
    """Les trois mêmes jeux de variables que pour l'Atlas, côté LNPDB.

    `formulation` = ratios et identités des composants ;
    `formulation+contexte` = tout le bloc `extra_x` des auteurs ;
    `+chimie` = plus les descripteurs et empreintes du lipide ionisable.
    """
    extra = [c for c in d.columns
             if c not in ("LNP_ID", "Experiment_ID", "IL_name",
                          "IL_head_name", "IL_SMILES", CIBLE_LNPDB, "groupe")]

    prefixes_contexte = (
        "Model_type_", "Model_target_", "Route_of_administration_",
        "Cargo_", "Cargo_type_", "Experiment_batching_",
        "Mixing_method_", "Aqueous_buffer_", "Dialysis_buffer_",
        "Dose_ug_nucleicacid",
    )
    contexte = [c for c in extra if c.startswith(prefixes_contexte)]
    formulation = [c for c in extra if c not in contexte]

    base = d[formulation].astype(float)
    tout = d[extra].astype(float)

    desc = pd.DataFrame([descripteurs_smiles(s) for s in d["IL_SMILES"]],
                        index=d.index)
    desc.columns = [f"IL_{c}" for c in desc.columns]
    fp = morgan_bits(d["IL_SMILES"], n_bits=n_bits, prefixe="IL_mfp")
    freq = fp.mean(axis=0)
    fp = fp.loc[:, (freq >= freq_min) & (freq <= 1 - freq_min)]
    chimie = pd.concat([desc, fp], axis=1)

    jeux = {
        "formulation": base,
        "formulation+contexte": tout,
        "formulation+contexte+chimie": pd.concat([tout, chimie], axis=1),
        # jeu supplémentaire, utilisé par le test d'identifiabilité
        "contexte": d[contexte].astype(float),
        "chimie": chimie,
    }
    return {k: v.loc[:, v.nunique() > 1] for k, v in jeux.items()}


def jeux_identifiabilite_lnpdb(d: pd.DataFrame,
                               jeux: dict[str, pd.DataFrame] | None = None
                               ) -> dict[str, pd.DataFrame]:
    """Les cinq mêmes blocs de prédicteurs, côté LNPDB."""
    jeux = jeux or jeux_lnpdb(d)
    minimal = [c for c in jeux["contexte"].columns
               if c.startswith(("Mixing_method_", "Aqueous_buffer_", "Cargo_"))]
    return {
        "chimie du lipide ionisable": jeux["chimie"],
        "formulation complète": pd.concat(
            [jeux["formulation"], jeux["chimie"]], axis=1),
        "contexte minimal": jeux["contexte"][minimal],
        "contexte expérimental": jeux["contexte"],
        "tout combiné": jeux["formulation+contexte+chimie"],
    }


# =========================================================================
#  Prédictions LiON déjà entraînées sur la LNPDB
# =========================================================================

#: les quatre publications que les auteurs de la LNPDB ont entièrement
#: tenues à l'écart (`heldout_*`), chacune avec 5 modèles LiON
ETUDES_HELDOUT_LION = ["BL_2023", "LM_2019", "SL_2020", "ZC_2023"]


def predictions_lion_heldout(depot: Path | None = None) -> pd.DataFrame:
    """Prédictions des modèles LiON sur les publications jamais vues.

    Le dépôt `evancollins1/LNPDB` livre, pour chacune des quatre études
    tenues à l'écart, cinq modèles LiON entraînés sur tout le reste de la
    base, et leurs prédictions sur l'étude écartée
    (`cv_splits/cv_*/heldout_data_results.csv`). Ces fichiers sont donc des
    prédictions **hors échantillon au niveau de la publication** : exactement
    le protocole qu'on veut mesurer, produit par les auteurs eux-mêmes.

    Renvoie une table longue : étude, pli, SMILES, observé, prédit.
    """
    depot = _depot(depot)
    lignes = []
    for etude in ETUDES_HELDOUT_LION:
        dossier = depot / "heldout" / f"heldout_{etude}"
        verite = pd.read_csv(dossier / "heldout_data.csv")
        for cv in range(5):
            f = dossier / "cv_splits" / f"cv_{cv}" / "heldout_data_results.csv"
            if not f.is_file():
                continue
            pred = pd.read_csv(f)
            if len(pred) != len(verite) or not (
                    pred["IL_SMILES"].values == verite["IL_SMILES"].values).all():
                raise ValueError(f"désalignement des prédictions pour {etude}/cv{cv}")
            lignes.append(pd.DataFrame({
                "etude": etude,
                "pli": cv,
                "IL_SMILES": verite["IL_SMILES"],
                "observe": verite[CIBLE_LNPDB].astype(float),
                "predit": pred[CIBLE_LNPDB].astype(float),
            }))
    if not lignes:
        raise FileNotFoundError(f"aucune prédiction LiON trouvée sous {depot}")
    return pd.concat(lignes, ignore_index=True)


# =========================================================================
#  Journal de nettoyage de l'Atlas
# =========================================================================

def resume_nettoyage_atlas(chemin: Path | None = None) -> pd.DataFrame:
    """Résume le journal des corrections appliquées à l'Atlas.

    Le classeur enrichi conserve un onglet `corrections_log` : une ligne par
    cellule corrigée, avec la raison. On en tire le décompte par colonne et
    par motif, qui sert de section « nettoyage » du rapport.
    """
    chemin = chemin or (DONNEES_02 / "LNP_Atlas_additional_features_corrected.xlsx")
    log = pd.read_excel(chemin, sheet_name="corrections_log")
    res = (log.groupby(["colonne", "raison"])
              .agg(corrections=("lnp_id", "size"),
                   publications=("paper_id", "nunique"))
              .reset_index()
              .sort_values("corrections", ascending=False))
    return res


def _nettoyer_nom(s: str) -> str:
    """Nom de fichier sûr à partir d'un libellé."""
    return re.sub(r"[^0-9A-Za-z]+", "_", s).strip("_").lower()
