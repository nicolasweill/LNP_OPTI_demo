"""Pont entre la litterature et les mesures de McGill (etape 04).

L'etape 04 preentraine sur la litterature et teste sur McGill. Pour que
cela ait un sens, les deux jeux doivent parler le meme langage : les six
variables de l'etape 01 -- concentration, son logarithme, le cargo et les
trois tampons -- doivent etre reconstituees cote litterature, et les trois
cibles renommees.

**Le perimetre.** On filtre sur le lipide ionisable SM-102, celui de
Moderna et celui des donnees de McGill. Cela donne 152 lignes dans le jeu
combine Atlas + custom dataset. Le filtre sur la formulation Moderna
exacte -- SM-102 / DSPC / cholesterol / DMG-PEG2000 a 50:10:38,5:1,5 --
n'en laisserait que 84 ; il est disponible via ``strict=True`` et sert
d'analyse de sensibilite.

**Ce qui n'est pas repris.** Les conditions experimentales autres que la
concentration et les conditions de mesure sont exclues : McGill n'en
dispose pas encore, et un modele qui les utiliserait ne pourrait pas etre
applique a ses donnees. La concentration, elle, entre : McGill la mesure,
donc ce n'est pas une condition manquante.

**Ce que la litterature ne couvre pas.** Il faut le savoir avant de lire
le moindre resultat. Sur les 152 lignes : aucune en H2O, une seule
particule vide, et la concentration n'est renseignee que 76 fois, dans une
bande de 1,45 a 3,50 mM quand McGill va de 0,3 a 20 mM. Les trois tests de
l'etape 01 sont donc inegalement soutenus, et ``couverture`` le chiffre.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import data_augmentation as da
from . import data_mcgill as dm

#: masses molaires des quatre lipides, g/mol
MASSES_MOLAIRES = {
    "SM-102": 710.2,
    "DSPC": 790.1,
    "cholesterol": 386.7,
    "DMG-PEG2000": 2509.0,
}

#: ratios molaires de la formulation Moderna, dans l'ordre ci-dessus
RATIOS_MODERNA = {"SM-102": 0.500, "DSPC": 0.100,
                  "cholesterol": 0.385, "DMG-PEG2000": 0.015}

#: masse molaire moyenne du melange, g/mol -- environ 620,6
MASSE_MOLAIRE_MELANGE = sum(MASSES_MOLAIRES[k] * RATIOS_MODERNA[k]
                            for k in RATIOS_MODERNA)

#: correspondance des cibles : litterature -> McGill. ``particle_size_nm``
#: est une taille moyenne en intensite, donc l'homologue de ``mean_size``
#: et non de ``peak_size``.
CIBLES = {
    "particle_size_nm": "mean_size",
    "pdi": "pdi",
    "zeta_potential_mv": "zeta_potential",
}

#: la formulation Moderna exacte, pour ``strict=True``
FORMULATION_MODERNA = {
    "helper_lipid": "DSPC",
    "sterol_lipid": "cholesterol",
    "peg_lipid": "DMG-PEG2000",
}
RATIOS_EXACTS = {"ratio_ionizable": 50.0, "ratio_helper": 10.0,
                 "ratio_sterol": 38.5, "ratio_peg": 1.5}


def mg_par_ml_en_mm(x: pd.Series) -> pd.Series:
    """Concentration lipidique totale, de mg/mL vers mM.

    La masse molaire moyenne du melange Moderna vaut environ 620,6 g/mol,
    donc 1 mg/mL vaut environ 1,611 mM. La conversion suppose que la
    concentration rapportee est bien celle des lipides totaux, ce que les
    publications du custom dataset precisent ; les lignes de l'Atlas qui ne
    le precisent pas sont de toute facon sans concentration renseignee.
    """
    return x.astype(float) * 1000.0 / MASSE_MOLAIRE_MELANGE


def charger_litterature(strict: bool = False,
                        polya_charge: bool = True) -> pd.DataFrame:
    """Les lignes SM-102 de la litterature, dans le langage de McGill.

    ``strict`` restreint a la formulation Moderna exacte, 84 lignes au lieu
    de 152. ``polya_charge`` decide du sort des 49 lignes de polyA : par
    defaut elles comptent comme chargees, parce que le contraste de McGill
    est charge contre vide et que les trois cibles sont physiques -- ce qui
    compte est la presence d'un polyanion encapsule, non sa sequence. Les
    passer a ``False`` les ecarte, et c'est l'analyse de sensibilite.
    """
    d = da.charger_combine()
    m = d["ionizable_lipid"].astype(str).str.strip() == "SM-102"
    if strict:
        for colonne, valeur in FORMULATION_MODERNA.items():
            m &= d[colonne].astype(str).str.strip() == valeur
        for colonne, valeur in RATIOS_EXACTS.items():
            m &= d[colonne].round(1) == valeur
    d = d[m].copy()

    cible_type = d["target_type"].astype(str).str.strip()
    if not polya_charge:
        d = d[cible_type != "polyA"].copy()
        cible_type = cible_type[cible_type != "polyA"]

    out = pd.DataFrame(index=d.index)
    out["cargo_mRNA"] = (cible_type != "empty").astype(int)

    tampon = d["aq_buffer_type"].astype(str).str.strip().str.lower()
    for nom, motif in (("H20", "__jamais__"), ("Acetate", "acetate"),
                       ("Citrate", "citrate")):
        out[f"buffer_{nom}"] = (tampon == motif).astype(int)
    # le nom de tampon lisible, pour la chimie du milieu et les diagnostics
    out["buffer"] = np.select(
        [out["buffer_Acetate"] == 1, out["buffer_Citrate"] == 1],
        ["Acetate", "Citrate"], default="inconnu")

    out["concentration_mM"] = mg_par_ml_en_mm(d["lipid_conc_final_mg_mL"])
    out["log_concentration"] = np.log10(out["concentration_mM"])

    for source, arrivee in CIBLES.items():
        out[arrivee] = pd.to_numeric(d[source], errors="coerce")

    out["source"] = "litterature"
    return out.reset_index(drop=True)


def charger_mcgill() -> pd.DataFrame:
    """Les mesures de McGill, variables de base ajoutees."""
    d = dm.add_base_features(dm.load_samples())
    d["source"] = "mcgill"
    return d


def couverture(lit: pd.DataFrame, mcg: pd.DataFrame) -> pd.DataFrame:
    """Ce que la litterature couvre de la grille de McGill.

    A lire avant les resultats : un test de transfert vers un niveau que la
    litterature ne contient pas ne mesure pas le preentrainement, il mesure
    ce que le modele fait quand on lui demande d'extrapoler.
    """
    lignes = []
    for nom, colonne in (("cargo mRNA", "cargo_mRNA"),
                         ("tampon H2O", "buffer_H20"),
                         ("tampon acetate", "buffer_Acetate"),
                         ("tampon citrate", "buffer_Citrate")):
        lignes.append({
            "axe": nom,
            "litterature": int(lit[colonne].sum()),
            "mcgill": int(mcg[colonne].sum()),
        })
    lignes.append({
        "axe": "cargo vide",
        "litterature": int((lit["cargo_mRNA"] == 0).sum()),
        "mcgill": int((mcg["cargo_mRNA"] == 0).sum()),
    })
    lignes.append({
        "axe": "concentration renseignee",
        "litterature": int(lit["concentration_mM"].notna().sum()),
        "mcgill": int(mcg["concentration_mM"].notna().sum()),
    })
    t = pd.DataFrame(lignes)
    t["n_total_litterature"] = len(lit)
    t["n_total_mcgill"] = len(mcg)
    return t


def plage_concentration(lit: pd.DataFrame, mcg: pd.DataFrame) -> dict:
    """Les deux domaines de concentration, pour dire s'ils se recouvrent."""
    c = lit["concentration_mM"].dropna()
    g = mcg["concentration_mM"].dropna()
    return {
        "litterature_min": float(c.min()) if len(c) else np.nan,
        "litterature_max": float(c.max()) if len(c) else np.nan,
        "litterature_n": int(len(c)),
        "mcgill_min": float(g.min()), "mcgill_max": float(g.max()),
        "mcgill_valeurs": sorted(g.unique().tolist()),
    }


# ---------------------------------------------------------------------------
# Le pont vers la litterature COMPLETE
#
# Le filtre SM-102 laisse 152 lignes qui ne font varier aucun des trois axes
# balayes par McGill. La litterature complete en fait varier un seul, mais
# reellement : 68 particules vides au lieu d'une. En revanche elle ne contient
# toujours aucune ligne en H2O -- personne ne formule de LNP dans l'eau pure,
# la protonation du lipide ionisable demandant un tampon acide -- et sa bande
# de concentration reste 0,89 a 3,50 mM quand McGill va de 0,3 a 20.
#
# Pour que des lignes portant 190 lipides ionisables differents puissent
# informer une prediction sur SM-102, il faut dire au modele de quel lipide il
# s'agit. D'ou les descripteurs RDKit du lipide ionisable et les quatre
# ratios molaires : cote McGill ils sont constants -- SM-102, 50:10:38,5:1,5 --
# et c'est precisement a ces valeurs-la que le modele est interroge.
# ---------------------------------------------------------------------------

#: descripteurs RDKit du lipide ionisable, prefixes pour eviter toute collision
DESCRIPTEURS_IL = ["MW", "cLogP", "TPSA", "HBD", "HBA", "RotB",
                   "FormalCharge", "FractionCSP3", "Missing"]

#: les quatre ratios molaires de la formulation
RATIOS = ["ratio_ionizable", "ratio_helper", "ratio_sterol", "ratio_peg"]

#: ce qui s'ajoute aux six variables de base pour la litterature complete
VARIABLES_COMPLETES = (list(dm.BASE_FEATURES) + RATIOS
                       + [f"il_{n}" for n in DESCRIPTEURS_IL])

#: cargos comptes comme charges : des polyanions encapsules. Les quelques
#: lignes d'or colloidal, de proteine et de cargo multiple sont ecartees,
#: n'etant pas du meme ordre que le contraste vide/charge de McGill.
CARGOS_CHARGES = {"mRNA", "siRNA", "DNA", "polyA", "ASO", "aptamer"}
CARGOS_ECARTES = {"gold_nanoparticles", "protein", "multiple"}


def _descripteurs_il(smiles: pd.Series) -> pd.DataFrame:
    """Les neuf descripteurs du lipide ionisable, en cache par SMILES."""
    from .data_litterature import descripteurs_smiles

    cache: dict[str, dict] = {}
    lignes = []
    for s in smiles:
        cle = s if isinstance(s, str) else ""
        if cle not in cache:
            cache[cle] = descripteurs_smiles(s)
        lignes.append(cache[cle])
    out = pd.DataFrame(lignes, index=smiles.index)
    return out.rename(columns={n: f"il_{n}" for n in out.columns})


def smiles_sm102() -> str:
    """Le SMILES de SM-102, lu dans les donnees et non code en dur."""
    d = da.charger_combine()
    m = d["ionizable_lipid"].astype(str).str.strip() == "SM-102"
    s = d.loc[m, "ionizable_lipid_smiles"].dropna()
    s = s[s.astype(str).str.strip() != ""]
    if s.empty:
        raise ValueError("aucun SMILES de SM-102 dans la litterature")
    return str(s.iloc[0])


def charger_litterature_complete() -> pd.DataFrame:
    """Toute la litterature, dans le langage de McGill, lipide decrit.

    Aucun filtre sur le lipide ionisable : 1 527 lignes, 190 lipides. Les
    lignes dont le cargo n'est pas un polyanion encapsule sont ecartees.
    """
    d = da.charger_combine()
    cible_type = d["target_type"].astype(str).str.strip()
    d = d[~cible_type.isin(CARGOS_ECARTES)].copy()
    cible_type = cible_type[d.index]

    out = pd.DataFrame(index=d.index)
    out["cargo_mRNA"] = cible_type.isin(CARGOS_CHARGES).astype(int)

    tampon = d["aq_buffer_type"].astype(str).str.strip().str.lower()
    for nom, motif in (("H20", "__jamais__"), ("Acetate", "acetate"),
                       ("Citrate", "citrate")):
        out[f"buffer_{nom}"] = (tampon == motif).astype(int)
    out["buffer"] = np.select(
        [out["buffer_Acetate"] == 1, out["buffer_Citrate"] == 1],
        ["Acetate", "Citrate"], default="inconnu")

    out["concentration_mM"] = mg_par_ml_en_mm(d["lipid_conc_final_mg_mL"])
    out["log_concentration"] = np.log10(out["concentration_mM"])

    for colonne in RATIOS:
        out[colonne] = pd.to_numeric(d[colonne], errors="coerce")

    out = pd.concat([out, _descripteurs_il(d["ionizable_lipid_smiles"])],
                    axis=1)
    out["ionizable_lipid"] = d["ionizable_lipid"].astype(str).str.strip()

    for source, arrivee in CIBLES.items():
        out[arrivee] = pd.to_numeric(d[source], errors="coerce")

    out["source"] = "litterature"
    return out.reset_index(drop=True)


def charger_mcgill_etendu() -> pd.DataFrame:
    """McGill, augmente des colonnes constantes de formulation et de chimie.

    Elles sont constantes par construction : McGill ne fait varier ni le
    lipide ni les ratios. Leur role n'est pas d'expliquer quoi que ce soit
    cote McGill, mais de dire au modele appris sur 190 lipides a quel endroit
    de l'espace chimique il doit repondre.
    """
    d = charger_mcgill()
    ratios_moderna = {"ratio_ionizable": 50.0, "ratio_helper": 10.0,
                      "ratio_sterol": 38.5, "ratio_peg": 1.5}
    for colonne, valeur in ratios_moderna.items():
        d[colonne] = valeur
    desc = _descripteurs_il(pd.Series([smiles_sm102()] * len(d),
                                      index=d.index))
    return pd.concat([d, desc], axis=1)
