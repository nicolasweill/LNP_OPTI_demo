"""Import d'un export Incucyte standard : une feuille GCU, une feuille confluence.

Format attendu, celui des feuilles ``HELA_GCU`` / ``HELA_confluence`` du classeur
``20261117_TE_data (1).xlsx`` : un en-tête, puis un bloc répété par pas de temps ::

    Time Stamp: | <date> | Elapsed: | <heures> | hours
    (ligne vide)
    (vide)      | 1 | 2 | ... | 12
    A           | valeur | valeur | ...
    ...
    H           | ...

Le classeur ne porte **pas** le plan de plaque : celui-ci vient du design saisi dans le projet
(onglet 01). C'est ce qui permet d'importer un export brut sans le retoucher.

Les grilles sont indexées **par position**, jamais par la lettre de rangée : les exports réels
comportent des coquilles (``HELA_confluence`` porte deux rangées « D »).
"""
from __future__ import annotations

import datetime as dt
import io
import re

import chemins  # noqa: F401
import numpy as np
import openpyxl
import pandas as pd

import parametres as P
import projets
from bo_config import METRIQUES

LIGNES = projets.LIGNES
N_COL = projets.N_COL

_SUFFIXE_GCU = re.compile(r"[ _-]*(gcu|green)[ _-]*(raw)?$", re.I)
_SUFFIXE_CONF = re.compile(r"[ _-]*(confluence|phase)[ _-]*(raw)?$", re.I)


# ---------------------------------------------------------------------------------------------------
#  repérage des feuilles
# ---------------------------------------------------------------------------------------------------
def _prefixe(nom: str) -> str:
    n = _SUFFIXE_GCU.sub("", nom)
    n = _SUFFIXE_CONF.sub("", n)
    return n.strip(" _-") or nom


def analyser(octets: bytes) -> dict:
    """Feuilles du classeur, paires GCU / confluence devinées et pas de temps trouvés."""
    wb = openpyxl.load_workbook(io.BytesIO(octets), read_only=True, data_only=True)
    from src import data_te as dtmod

    feuilles = []
    for nom in wb.sheetnames:
        est_gcu = bool(_SUFFIXE_GCU.search(nom))
        est_conf = bool(_SUFFIXE_CONF.search(nom))
        n_temps = 0
        if est_gcu or est_conf:
            try:
                n_temps = len(dtmod._blocs([list(r) for r in wb[nom].iter_rows(values_only=True)]))
            except Exception:
                n_temps = 0
        feuilles.append({"nom": nom, "gcu": est_gcu, "confluence": est_conf,
                         "prefixe": _prefixe(nom), "n_temps": n_temps})

    gcus = {f["prefixe"].lower(): f for f in feuilles if f["gcu"] and f["n_temps"]}
    confs = {f["prefixe"].lower(): f for f in feuilles if f["confluence"] and f["n_temps"]}
    paires = [{"lignee": gcus[k]["prefixe"], "feuille_gcu": gcus[k]["nom"],
               "feuille_confluence": confs[k]["nom"],
               "n_temps": min(gcus[k]["n_temps"], confs[k]["n_temps"])}
              for k in sorted(set(gcus) & set(confs))]
    return {"feuilles": feuilles, "paires": paires}


# ---------------------------------------------------------------------------------------------------
#  lecture
# ---------------------------------------------------------------------------------------------------
def table_longue(octets: bytes, feuille_gcu: str, feuille_confluence: str,
                 grille: list[list[str]], definitions: dict, lignee: str,
                 registre: P.Registre | None = None) -> pd.DataFrame:
    """Une ligne par puits et par pas de temps, enrichie des paramètres de chaque condition."""
    from src import data_te as dtmod

    registre = registre or P.BASE
    wb = openpyxl.load_workbook(io.BytesIO(octets), read_only=True, data_only=True)
    for f in (feuille_gcu, feuille_confluence):
        if f not in wb.sheetnames:
            raise ValueError(f"feuille introuvable : « {f} » (feuilles : {', '.join(wb.sheetnames)})")
    gcu = dtmod._blocs([list(r) for r in wb[feuille_gcu].iter_rows(values_only=True)])
    conf = dtmod._blocs([list(r) for r in wb[feuille_confluence].iter_rows(values_only=True)])
    temps = sorted(set(gcu) & set(conf))
    if not temps:
        raise ValueError("aucun pas de temps commun aux deux feuilles : vérifiez les blocs "
                         "« Time Stamp: … Elapsed … hours »")

    lignes = []
    for i, rangee in enumerate(grille[:8]):
        for j, etiquette in enumerate(list(rangee)[:N_COL]):
            etiquette = str(etiquette or "").strip()
            if not etiquette or etiquette.lower() in ("vide", "x", "-"):
                continue
            d = definitions.get(etiquette)
            experimental = d is not None
            base = {n: (d.get(n) if experimental else None) for n in registre.noms}
            for t in temps:
                lignes.append({
                    "lignee": lignee, "puits": f"{LIGNES[i]}{j + 1:02d}", "ligne": LIGNES[i],
                    "colonne": j + 1, "condition": etiquette, "heures": t,
                    "gcu": gcu[t][i, j], "confluence": conf[t][i, j],
                    "lnp_plan": experimental, "role": "experimental" if experimental else "controle",
                    **base,
                })
    if not lignes:
        raise ValueError("le design de plaque est vide : saisissez-le à l'onglet 01 avant d'importer")
    longue = pd.DataFrame(lignes)
    if not (longue["condition"] == projets.CONTROLE_REFERENCE).any():
        raise ValueError(f"aucun puits « {projets.CONTROLE_REFERENCE} » dans le design : c'est la "
                         "référence de croissance qui définit la toxicité")
    if not longue["lnp_plan"].any():
        raise ValueError("aucun puits ne porte une condition expérimentale définie dans le projet")
    # un puits sans aucune mesure (non ensemencé, image ratée) ne peut pas être ajusté : on le sort
    complet = longue.groupby("puits")[["gcu", "confluence"]].apply(
        lambda d: d["gcu"].notna().any() and d["confluence"].notna().any())
    vides = sorted(complet.index[~complet])
    if len(vides) == longue["puits"].nunique():
        raise ValueError("toutes les valeurs lues sont vides : la grille du classeur ne correspond "
                         "sans doute pas aux colonnes 1 à 12")
    if vides:
        longue = longue[~longue["puits"].isin(vides)].reset_index(drop=True)
        longue.attrs["puits_sans_mesure"] = vides
    return longue


def importer(octets: bytes, feuille_gcu: str, feuille_confluence: str, projet: projets.Projet,
             lignee: str, lot: str | None = None, grille: list[list[str]] | None = None,
             definitions: dict | None = None, registre: P.Registre | None = None) -> dict:
    """Classeur + design du projet -> conditions mesurées (les trois métriques), prêtes à enregistrer."""
    from src import cinetique_te as ct

    registre = registre or projet.registre
    if definitions is None:
        definitions = {c["nom"]: c for c in projet.conditions_definies}
    grille = grille if grille is not None else projet.design["grille"]
    longue = table_longue(octets, feuille_gcu, feuille_confluence, grille, definitions, lignee,
                          registre)

    puits = ct.table_puits(longue)
    puits["log_gcu_max_norm"] = np.log10(puits["plateau_norm"].clip(lower=1.0))
    puits["log_gcu_max"] = np.log10(puits["plateau"].clip(lower=1.0))
    role = longue.groupby("puits")["role"].first()
    puits["role"] = puits["puits"].map(role)

    experimental = puits[puits["role"] == "experimental"]
    cond = projets.agreger_toutes_metriques(experimental, ["lignee", "condition"])
    cond["source"] = f"plaque — {feuille_gcu}"
    cond["lot"] = lot or f"lot-{dt.date.today():%Y%m%d}"
    for nom in registre.noms:
        cond[nom] = cond["condition"].map(lambda c, n=nom: definitions.get(c, {}).get(n))

    controles = (puits[puits["role"] == "controle"]
                 .groupby("condition")
                 .agg(n_puits=("puits", "size"), tox=("tox", "mean"),
                      croissance=("croissance", "mean"),
                      log_auc_norm=("log_auc_norm", "mean"))
                 .reset_index())

    sans_parametre = [c for c in cond["condition"]
                      if all(definitions.get(c, {}).get(n) in (None, "") for n in registre.noms)]
    return {
        "conditions": cond,
        "controles": controles,
        "puits": puits,
        "n_puits": int(len(puits)),
        "n_temps": int(longue["heures"].nunique()),
        "duree_h": float(longue["heures"].max()),
        "avertissements": ([f"{len(sans_parametre)} condition(s) sans aucun paramètre renseigné : "
                            "elles seront ignorées par le modèle"] if sans_parametre else [])
                          + ([f"{len(longue.attrs['puits_sans_mesure'])} puits sans aucune mesure, "
                              "ignoré(s) : " + ", ".join(longue.attrs["puits_sans_mesure"][:12])]
                             if longue.attrs.get("puits_sans_mesure") else []),
        "metriques": {m: METRIQUES[m][1] for m in METRIQUES},
    }
