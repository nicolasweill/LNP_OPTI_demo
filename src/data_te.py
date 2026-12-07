"""Étape 01.1 — lecture des cinétiques Incucyte de transfection (effet du tampon).

Le classeur `20261117_TE_data (1).xlsx` contient, par lignée cellulaire et par
métrique, une feuille faite de blocs répétés :

    Time Stamp: | <date> | Elapsed: | <heures> | hours
    (ligne vide)
            | 1 | 2 | ... | 12
    A       | ...
    ...
    H       | ...

Deux métriques sont lues :

* `GCU`  — *Total Green Object Integrated Intensity* : expression du transgène ;
* `Confluence` — *Phase Object Confluence (%)* : prolifération / survie.

Les feuilles dont le nom contient « 1029 » suivent un autre protocole et sont
exclues (consigne).

Le plan expérimental vient de `design de plates.xlsx` (feuille `Incucyte`) :
24 formulations codées `<espèce><pH><molarité>` où

* `A` = acétate, `C` = citrate ;
* le chiffre est le pH de formulation (acétate 4–5, citrate 3–6) ;
* la lettre finale donne la molarité du tampon : A=25, B=50, C=75, D=100 mM.

ATTENTION : les étiquettes de ligne du classeur ne sont pas fiables
(`HELA_confluence` porte deux lignes « D », coquille pour « E »). Les grilles
sont donc indexées par position, pas par étiquette.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

# --- constantes du plan experimental ---------------------------------------

#: code de l'espece tampon -> nom
ESPECES = {"A": "acetate", "C": "citrate"}

#: lettre finale du code -> molarite du tampon (mM)
MOLARITES = {"A": 25.0, "B": 50.0, "C": 75.0, "D": 100.0}

LIGNES = "ABCDEFGH"

#: feuilles retenues : lignee -> (feuille GCU, feuille confluence)
FEUILLES = {
    "HeLa": ("HELA_GCU", "HELA_confluence"),
    "MDA-MB-231": ("MDA_GCU", "MDA_Confluence"),
    "IHH": ("IHH_GCU", "IHH_Confluence"),
}

#: cartes de plaque : une rangee de 9 etiquettes par ligne physique A->H pour
#: les colonnes 1-9, qui portent les 24 formulations (3 puits techniques).
_BLOC_FORMULATIONS = [
    ["A4A"] * 3 + ["C3A"] * 3 + ["C5A"] * 3,
    ["A4B"] * 3 + ["C3B"] * 3 + ["C5B"] * 3,
    ["A4C"] * 3 + ["C3C"] * 3 + ["C5C"] * 3,
    ["A4D"] * 3 + ["C3D"] * 3 + ["C5D"] * 3,
    ["A5A"] * 3 + ["C4A"] * 3 + ["C6A"] * 3,
    ["A5B"] * 3 + ["C4B"] * 3 + ["C6B"] * 3,
    ["A5C"] * 3 + ["C4C"] * 3 + ["C6C"] * 3,
    ["A5D"] * 3 + ["C4D"] * 3 + ["C6D"] * 3,
]

#: colonnes 10-12 : les controles, qui diffèrent d'une lignee a l'autre.
#: `LNP01 ...` = les LNP de l'etape 01 (tampon H2O / acetate / citrate), a deux
#: concentrations lipidiques (20 mM et 300 uM).
#: ATTENTION : l'etiquette `H2O` seule (HeLa, rang A) n'est PAS de l'eau seule :
#: c'est une LNP formulee dans l'eau (feuille `Ribo` : echantillon dialyse avec
#: ARNm ; expression bien au-dessus du plancher). Il n'y a aucun temoin d'eau
#: seule dans la plaque 01.1 ; l'eau seule n'existe qu'a l'etape 01.2.
_CONTROLES = {
    "HeLa": [
        ["H2O", "H2O", "H2O"],
        ["Media", "Media", "Media"],
        ["mRNA libre"] * 3,
        ["LNP01 20mM H2O", "LNP01 20mM citrate", "LNP01 20mM acetate"],
        ["LNP01 20mM H2O", "LNP01 20mM citrate", "LNP01 20mM acetate"],
        ["LNP01 20mM H2O", "LNP01 20mM citrate", "LNP01 20mM acetate"],
        ["LNP01 20mM H2O", "LNP01 20mM citrate", "LNP01 20mM acetate"],
        [None, None, None],
    ],
    "MDA-MB-231": [
        ["LNP01 300uM H2O"] * 3,
        ["Media", "Media", "Media"],
        ["mRNA libre"] * 3,
        ["LNP01 20mM H2O", "LNP01 20mM citrate", "LNP01 20mM acetate"],
        ["LNP01 20mM H2O", "LNP01 20mM citrate", "LNP01 20mM acetate"],
        ["LNP01 20mM H2O", "LNP01 20mM citrate", "LNP01 20mM acetate"],
        ["LNP01 20mM H2O", "LNP01 20mM citrate", "LNP01 20mM acetate"],
        ["LNP01 300uM H2O", "LNP01 300uM citrate", "LNP01 300uM acetate"],
    ],
    "IHH": [
        ["LNP01 20mM H2O"] * 3,
        ["Media", "Media", "Media"],
        ["mRNA libre"] * 3,
        ["LNP01 300uM H2O", "LNP01 20mM citrate", "LNP01 20mM acetate"],
        ["LNP01 300uM H2O", "LNP01 20mM citrate", "LNP01 20mM acetate"],
        ["LNP01 300uM H2O", "LNP01 20mM citrate", "LNP01 20mM acetate"],
        ["LNP01 300uM H2O", "LNP01 20mM citrate", "LNP01 20mM acetate"],
        ["LNP01 20mM H2O", "LNP01 300uM citrate", "LNP01 300uM acetate"],
    ],
}


def carte_plaque(lignee: str) -> dict:
    """{(ligne, colonne) -> etiquette de condition} pour une lignee."""
    carte = {}
    for i, lettre in enumerate(LIGNES):
        rangee = list(_BLOC_FORMULATIONS[i]) + list(_CONTROLES[lignee][i])
        for j, etiquette in enumerate(rangee, start=1):
            carte[(lettre, j)] = etiquette
    return carte


def decoder(code) -> dict:
    """`A4A` -> espece, pH, molarite. Renvoie des NaN pour un controle."""
    if (
        not isinstance(code, str)
        or len(code) != 3
        or code[0] not in ESPECES
        or not code[1].isdigit()
        or code[2] not in MOLARITES
    ):
        return {"espece": None, "pH": np.nan, "molarite": np.nan, "lnp_plan": False}
    return {
        "espece": ESPECES[code[0]],
        "pH": float(code[1]),
        "molarite": MOLARITES[code[2]],
        "lnp_plan": True,
    }


# --- lecture du classeur ---------------------------------------------------


def _blocs(lignes: list) -> dict:
    """Decoupe une feuille en {heures ecoulees -> grille 8x12}."""
    blocs = {}
    i = 0
    while i < len(lignes):
        ligne = lignes[i]
        if ligne and ligne[0] == "Time Stamp:":
            heures = float(ligne[3])
            # l'en-tete de grille est la premiere ligne dont la 2e cellule vaut 1
            j = i + 1
            while j < len(lignes) and not (lignes[j] and lignes[j][1] == 1):
                j += 1
            grille = np.array(
                [
                    [np.nan if v is None else float(v) for v in lignes[k][1:13]]
                    for k in range(j + 1, j + 9)
                ],
                dtype=float,
            )
            blocs[heures] = grille
            i = j + 9
        else:
            i += 1
    return blocs


def charger_long(chemin_xlsx) -> pd.DataFrame:
    """Table longue : un enregistrement par (lignee, puits, temps)."""
    import openpyxl

    wb = openpyxl.load_workbook(chemin_xlsx, read_only=True, data_only=True)
    morceaux = []
    for lignee, (f_gcu, f_conf) in FEUILLES.items():
        lignes_gcu = [list(r) for r in wb[f_gcu].iter_rows(values_only=True)]
        lignes_conf = [list(r) for r in wb[f_conf].iter_rows(values_only=True)]
        gcu, conf = _blocs(lignes_gcu), _blocs(lignes_conf)
        temps = sorted(set(gcu) & set(conf))
        if len(temps) != len(gcu) or len(temps) != len(conf):
            raise ValueError(f"{lignee} : pas de temps desaccordes GCU/confluence")
        carte = carte_plaque(lignee)
        for t in temps:
            for i, lettre in enumerate(LIGNES):
                for j in range(1, 13):
                    etiquette = carte[(lettre, j)]
                    if etiquette is None:
                        continue
                    morceaux.append(
                        (
                            lignee,
                            lettre + format(j, "02d"),
                            lettre,
                            j,
                            etiquette,
                            t,
                            gcu[t][i, j - 1],
                            conf[t][i, j - 1],
                        )
                    )
    df = pd.DataFrame(
        morceaux,
        columns=[
            "lignee",
            "puits",
            "ligne",
            "colonne",
            "condition",
            "heures",
            "gcu",
            "confluence",
        ],
    )
    decode = df["condition"].map(decoder).apply(pd.Series)
    return pd.concat([df, decode], axis=1)


def sauver(df: pd.DataFrame, dossier, nom="te_long.csv") -> Path:
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / nom
    df.to_csv(chemin, index=False)
    return chemin


# --- controle qualite ------------------------------------------------------


def controle_qualite(df: pd.DataFrame) -> dict:
    """Verifications structurelles, a executer avant toute modelisation."""
    plan = df[df["lnp_plan"]]
    attendues = sorted(
        e + p + m
        for e, phs in (("A", "45"), ("C", "3456"))
        for p in phs
        for m in MOLARITES
    )
    return {
        "n_lignees": int(df["lignee"].nunique()),
        "n_conditions_plan": int(plan["condition"].nunique()),
        "n_puits_par_lignee": df.groupby("lignee")["puits"].nunique().to_dict(),
        "pas_de_temps": df.groupby("lignee")["heures"].nunique().to_dict(),
        "duree_h": df.groupby("lignee")["heures"].max().to_dict(),
        "manquants_gcu": int(df["gcu"].isna().sum()),
        "manquants_confluence": int(df["confluence"].isna().sum()),
        "puits_par_condition": sorted(
            plan.groupby(["lignee", "condition"])["puits"].nunique().unique().tolist()
        ),
        "conditions_manquantes": sorted(set(attendues) - set(plan["condition"])),
        "conditions_inattendues": sorted(set(plan["condition"]) - set(attendues)),
        "controles": sorted(df.loc[~df["lnp_plan"], "condition"].unique()),
    }
