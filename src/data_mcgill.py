"""Chargement et mise en forme du jeu de données expérimental McGill.

Le fichier source est `lnp_tidy_complete.csv` (celui que lit l'application
LNP Characteristics Predictor). Structure établie par profilage :

* Plan factoriel : 4 conditions (H2O/empty, H2O/mRNA, Acetate/mRNA,
  Citrate/mRNA) x 6 concentrations lipidiques x 5 réplicats = 120
  échantillons physiques, tous en « non diluted ».
* La condition H2O/mRNA porte 3 à 6 lignes par échantillon : ce sont des
  lectures DLS répétées du *même* échantillon (la concentration
  particulaire est constante à l'intérieur de l'échantillon). Les autres
  conditions n'ont qu'une lecture. Agréger par échantillon évite à la fois
  la pseudo-réplication et un poids 5,5x plus fort pour H2O/mRNA.
* `stddev` n'est renseigné que pour l'expérience d'origine (H2O, empty et
  mRNA), sur une seule lecture par échantillon.

Fuite de données à connaître : PDI = (stddev / mean_size)^2 **exactement**
dans ce jeu (corrélation 1,0, écart < 5e-4 dû aux arrondis). `stddev` et
`mean_size` ne doivent donc jamais servir de variables d'entrée pour
prédire le PDI, ni l'inverse. Voir `TARGET_LEAKS`.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

# --- emplacements ---------------------------------------------------------

DONNEES = Path(__file__).resolve().parents[1] / "donnees"
STEP01 = DONNEES                                  # jeu de l'étape 01 : non distribué avec l'application
DEFAULT_CSV = STEP01 / "lnp_tidy_complete.csv"

# --- vocabulaire ----------------------------------------------------------

#: clé d'un échantillon physique (un flacon mesuré une ou plusieurs fois)
SAMPLE_KEY = ["buffer", "lnp_type", "concentration_mM", "replicate"]

#: clé d'une condition expérimentale (une courbe dans l'application)
CONDITION_KEY = ["buffer", "lnp_type"]

#: cibles disponibles aujourd'hui (EE et TE viendront s'ajouter ici)
TARGETS = ["peak_size", "mean_size", "pdi", "zeta_potential"]

#: cibles prévues mais pas encore mesurées sur les échantillons de l'étape 01
TARGETS_A_VENIR = ["ee", "te"]

#: L'efficacité de transfection existe désormais (étape 01.1), mais elle n'est
#: **pas** une cible du jeu de l'étape 01 : les 24 formulations de l'étape 01.1
#: font varier le tampon à lipides fixes, alors que les 120 échantillons de
#: l'étape 01 font varier la concentration lipidique à tampon quasi fixe. Les
#: deux plans ne partagent que les **15 puits de contrôle** où les LNP de
#: l'étape 01 ont été relues sur les plaques Incucyte. `te` reste donc dans
#: TARGETS_A_VENIR : l'ajouter à TARGETS laisserait croire que les 120
#: échantillons portent une mesure de transfection, ce qui est faux.
#:
#: Le pont entre les deux étapes est la table d'ancrage, qui joint ces 15
#: contrôles à leurs taille / PDI / zêta :
TE_ANCRAGE_CSV = DONNEES / "ancrage_physico.csv"

#: transfection au niveau du puits pour les 24 formulations de l'étape 01.1
TE_PUITS_CSV = DONNEES / "te_puits.csv"

#: colonnes qui déterminent mathématiquement une cible et ne doivent jamais
#: entrer comme variable d'entrée pour cette cible
TARGET_LEAKS = {
    "pdi": ["stddev", "mean_size"],
    "mean_size": ["stddev", "pdi"],
    "stddev": ["pdi", "mean_size"],
    "peak_size": [],
    "zeta_potential": [],
}

LABELS_FR = {
    "peak_size": "Taille au pic (nm)",
    "mean_size": "Taille moyenne (nm)",
    "pdi": "PDI",
    "zeta_potential": "Potentiel zêta (mV)",
    "stddev": "Écart-type de taille (nm)",
    "particle_concentration": "Concentration particulaire (/mL)",
    "concentration_mM": "Concentration lipidique (mM)",
}


# --- chargement -----------------------------------------------------------


def load_raw(csv: Path | str = DEFAULT_CSV) -> pd.DataFrame:
    """Lit le CSV tidy complet, sans aucun filtrage."""
    d = pd.read_csv(csv, encoding="utf-8")
    d["buffer"] = d["buffer"].str.strip()
    d["lnp_type"] = d["lnp_type"].str.strip()
    d["diluted"] = d["diluted"].str.strip()
    return d


def load_samples(
    csv: Path | str = DEFAULT_CSV,
    non_diluted_only: bool = True,
    aggregate: bool = True,
) -> pd.DataFrame:
    """Jeu de données à l'échelle de l'échantillon physique.

    `aggregate=True` remplace les lectures répétées d'un même échantillon
    par leur médiane (robuste aux lectures aberrantes) et ajoute, pour
    chaque cible, le nombre de lectures et leur étendue.
    """
    d = load_raw(csv)
    if non_diluted_only:
        d = d[d["diluted"] == "non diluted"].copy()
    if not aggregate:
        return d.reset_index(drop=True)

    mesures = TARGETS + ["stddev", "particle_concentration"]
    g = d.groupby(SAMPLE_KEY, sort=False)
    agg = g[mesures].median()
    agg["n_lectures"] = g.size()
    for t in TARGETS:
        agg[f"{t}_etendue_lectures"] = g[t].agg(
            lambda s: np.nan if s.notna().sum() < 2 else s.max() - s.min()
        )
    agg = agg.reset_index()

    agg["concentration_label"] = agg["concentration_mM"].map(_label_concentration)
    agg["condition"] = agg["buffer"] + " / " + agg["lnp_type"]
    return agg.reset_index(drop=True)


def _label_concentration(mm: float) -> str:
    return f"{mm:g} mM" if mm >= 1 else f"{int(round(mm * 1000))} µM"


# --- variables d'entrée ---------------------------------------------------

#: descripteurs physico-chimiques du milieu aqueux, à 25 °C.
#: pKa : acide acétique 4,76 ; acide citrique 3,13 / 4,76 / 6,40 (pKa1 retenu).
#: Les tampons du laboratoire sont utilisés à 25 mM, pH 4 (citrate, acétate).
BUFFER_CHEM = {
    "H20": dict(
        buffer_pH=7.0,
        buffer_mM=0.0,
        # pas d'espèce tampon dans l'eau : 0 est une valeur sentinelle, que
        # `buffer_est_tampon` permet au modèle de distinguer d'un vrai pKa
        buffer_pKa=0.0,
        buffer_charge_formelle=0.0,
        buffer_n_carboxyles=0,
        buffer_masse_molaire=18.02,
        buffer_est_tampon=0,
    ),
    "Acetate": dict(
        buffer_pH=4.0,
        buffer_mM=25.0,
        buffer_pKa=4.76,
        buffer_charge_formelle=-1.0,
        buffer_n_carboxyles=1,
        buffer_masse_molaire=60.05,
        buffer_est_tampon=1,
    ),
    "Citrate": dict(
        buffer_pH=4.0,
        buffer_mM=25.0,
        buffer_pKa=3.13,
        buffer_charge_formelle=-3.0,
        buffer_n_carboxyles=3,
        buffer_masse_molaire=192.12,
        buffer_est_tampon=1,
    ),
}

#: SMILES des espèces du milieu, pour les empreintes de Morgan
BUFFER_SMILES = {
    "H20": "O",
    "Acetate": "CC(=O)[O-]",
    "Citrate": "C(C(=O)[O-])C(CC(=O)[O-])(C(=O)[O-])O",
}


def add_base_features(d: pd.DataFrame) -> pd.DataFrame:
    """Jeu de variables « original » : ce que l'expérience fait varier."""
    out = d.copy()
    out["log_concentration"] = np.log10(out["concentration_mM"])
    out["cargo_mRNA"] = (out["lnp_type"] == "mRNA").astype(int)
    for b in BUFFER_CHEM:
        out[f"buffer_{b}"] = (out["buffer"] == b).astype(int)
    return out


BASE_FEATURES = [
    "concentration_mM",
    "log_concentration",
    "cargo_mRNA",
    "buffer_H20",
    "buffer_Acetate",
    "buffer_Citrate",
]


def add_chem_features(d: pd.DataFrame, n_bits: int = 64, radius: int = 2) -> pd.DataFrame:
    """Jeu de variables augmenté : descripteurs du milieu + Morgan.

    Note importante : dans ce jeu de données la composition lipidique est
    **constante** (mêmes lipides, mêmes ratios). L'augmentation moléculaire
    ne peut donc porter que sur le milieu aqueux et sur la présence d'ARNm ;
    les empreintes des lipides seraient de variance nulle.
    """
    out = add_base_features(d)
    chem = out["buffer"].map(BUFFER_CHEM).apply(pd.Series)
    out = pd.concat([out, chem], axis=1)

    bits = _morgan_bits(out["buffer"], n_bits=n_bits, radius=radius)
    return pd.concat([out, bits], axis=1)


def _morgan_bits(buffers: pd.Series, n_bits: int, radius: int) -> pd.DataFrame:
    """Empreintes de Morgan des espèces du milieu (colonnes constantes ôtées)."""
    from rdkit import Chem, RDLogger
    from rdkit.Chem import rdFingerprintGenerator

    RDLogger.DisableLog("rdApp.*")
    gen = rdFingerprintGenerator.GetMorganGenerator(radius=radius, fpSize=n_bits)

    par_buffer = {}
    for nom, smiles in BUFFER_SMILES.items():
        mol = Chem.MolFromSmiles(smiles)
        fp = gen.GetFingerprint(mol)
        par_buffer[nom] = np.array(fp, dtype=int)

    mat = np.vstack([par_buffer[b] for b in buffers])
    cols = [f"morgan_buffer_{i}" for i in range(mat.shape[1])]
    bits = pd.DataFrame(mat, columns=cols, index=buffers.index)
    return bits.loc[:, bits.nunique() > 1]


#: descripteurs du milieu ajoutés par `add_chem_features`
BUFFER_DESC = sorted(next(iter(BUFFER_CHEM.values())).keys())


def chem_features(d: pd.DataFrame) -> list[str]:
    """Noms des colonnes du jeu augmenté présentes dans `d`."""
    noms = list(BASE_FEATURES)
    noms += [c for c in BUFFER_DESC if c in d.columns]
    noms += [c for c in d.columns if c.startswith("morgan_")]
    return [c for c in dict.fromkeys(noms) if c in d.columns]
