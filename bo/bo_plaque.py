"""Plaque Incucyte de 96 puits : contrôles, répartition des conditions, disposition, figure et export.

La plaque est celle de l'étape 01.1 (`design de plates.xlsx`, feuille Incucyte) : 8 rangées A-H × 12 colonnes,
72 puits expérimentaux (24 conditions × 3 puits techniques) et 24 puits de contrôle dans les colonnes 10 à 12.
Ici, le nombre de contrôles, le nombre de réplicats et la disposition sont réglables.

Deux dispositions :

* ``blocs`` : comme à l'étape 01.1, réplicats côte à côte, contrôles dans les dernières colonnes ;
* ``randomisee`` : les puits sont répartis par recuit simulé pour que les réplicats d'une condition ne partagent ni la
  rangée, ni la colonne, ni un voisinage, et que chaque condition ait autant de puits de bordure que les autres
  (la bordure subit l'évaporation et un biais de confluence : voir `position_plaque` à l'étape 01.1).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from bo_config import CONTROLES_PAR_DEFAUT, ORDRE_PRIORITE_CONTROLES, ConfigPlaque

LIGNES = "ABCDEFGH"
N_COL = 12
COULEURS = {"optimisation": "#e8683a", "exploration": "#2a78d6", "replication_lot": "#8e44ad",
            "controle": "#9aa0a6", "vide": "#ffffff"}
LIBELLES_ROLES = {"optimisation": "optimisation", "exploration": "exploration",
                  "replication_lot": "re-production (nouveau lot)", "controle": "contrôle", "vide": "puits vide"}
COURT_CONTROLE = {"Media": "Med", "mRNA libre": "mRNA", "LNP référence (pont)": "REF", "LNP01 20mM acetate": "A20",
                  "LNP01 20mM citrate": "C20", "LNP01 20mM H2O": "H20", "vide": ""}


def est_bord(i: int, j: int) -> bool:
    return i in (0, 7) or j in (0, N_COL - 1)


# ---------------------------------------------------------------------------------------------------
#  contrôles
# ---------------------------------------------------------------------------------------------------
def composition_controles(n_ctrl: int, composition: dict | None = None) -> tuple[dict, list[str]]:
    """Nombre de puits par type de contrôle, et avertissements."""
    avert = []
    REF = "LNP référence (pont)"
    if composition is not None:
        comp = dict(composition)
        # jamais de puits vide : ils deviennent des puits de référence (pont)
        comp[REF] = comp.get(REF, 0) + comp.pop("vide", 0)
        total = sum(comp.values())
        if total < n_ctrl:
            comp[REF] = comp.get(REF, 0) + n_ctrl - total
        elif total > n_ctrl:
            avert.append(f"la composition demandée ({total} puits) dépasse n_controles ({n_ctrl}) : elle est utilisée telle quelle.")
    else:
        comp, reste = {}, n_ctrl
        for k in ORDRE_PRIORITE_CONTROLES:
            if k == "vide":                      # jamais de puits vide
                continue
            v = min(CONTROLES_PAR_DEFAUT[k], reste)
            if v > 0:
                comp[k] = v
            reste -= v
        if reste > 0:
            comp["LNP référence (pont)"] = comp.get("LNP référence (pont)", 0) + reste
    if comp.get("Media", 0) < 3:
        avert.append("moins de 3 puits « Media » : la toxicité (référence de croissance) sera mal estimée.")
    if comp.get("mRNA libre", 0) < 3:
        avert.append("moins de 3 puits « mRNA libre » : le plancher d'expression sans particule sera mal estimé.")
    if comp.get("LNP référence (pont)", 0) < 3:
        avert.append("moins de 3 puits « LNP référence » : l'effet de plaque / de lot sera mal estimé.")
    return {k: v for k, v in comp.items() if v > 0}, avert


# ---------------------------------------------------------------------------------------------------
#  disposition
# ---------------------------------------------------------------------------------------------------
def _positions_blocs(n_ctrl: int, groupes: list[int]) -> list[tuple[int, int]]:
    """Contrôles dans les dernières colonnes (de droite à gauche), conditions en blocs de réplicats consécutifs."""
    cases = [(i, j) for j in range(N_COL - 1, -1, -1) for i in range(8)]
    ctrl = cases[:n_ctrl]
    libres = sorted(cases[n_ctrl:], key=lambda c: (c[0], c[1]))      # rangée par rangée
    pos, k = [], 0
    for _ in groupes:
        pos.append(libres[k])
        k += 1
    return ctrl, libres


def disposer(etiquettes: list[tuple[str, str]], disposition: str, graine: int, iterations: int = 6000) -> dict[int, tuple[int, int]]:
    """Associe chaque étiquette (nom, rôle) à une case (rangée, colonne). Renvoie {indice d'étiquette: (i, j)}."""
    n = len(etiquettes)
    cases = [(i, j) for i in range(8) for j in range(N_COL)]
    assert n == len(cases)
    noms = [e[0] for e in etiquettes]
    roles = [e[1] for e in etiquettes]
    if disposition == "blocs":
        ctrl_idx = [k for k in range(n) if roles[k] in ("controle", "vide")]
        exp_idx = [k for k in range(n) if k not in ctrl_idx]
        cases_ctrl = [(i, j) for j in range(N_COL - 1, -1, -1) for i in range(8)][:len(ctrl_idx)]
        reste = [c for c in cases if c not in cases_ctrl]
        return {**{k: c for k, c in zip(ctrl_idx, cases_ctrl)}, **{k: c for k, c in zip(exp_idx, reste)}}

    rng = np.random.default_rng(graine)
    # puits vides : on les met d'abord aux coins et sur les bords
    bords = [c for c in cases if est_bord(*c)]
    rng.shuffle(bords)
    fixes = {}
    for k in [k for k in range(n) if roles[k] == "vide"]:
        if not bords:                       # plus de bords : on prend n'importe quelle case libre
            bords = [c for c in cases if c not in fixes.values()]
        fixes[k] = bords.pop()
    libres_cases = [c for c in cases if c not in fixes.values()]
    libres_idx = [k for k in range(n) if k not in fixes]
    rng.shuffle(libres_cases)
    pos = {k: libres_cases[m] for m, k in enumerate(libres_idx)}

    # groupes de réplicats
    groupes: dict[str, list[int]] = {}
    for k in libres_idx:
        groupes.setdefault(noms[k], []).append(k)
    groupes = {g: v for g, v in groupes.items() if len(v) >= 2}
    frac_bord = sum(est_bord(*c) for c in libres_cases) / len(libres_cases)
    idx_groupe = np.full(n, -1)
    for g, (nom, v) in enumerate(groupes.items()):
        for k in v:
            idx_groupe[k] = g
    G = np.zeros((n, n), bool)
    for v in groupes.values():
        for a in v:
            for b in v:
                if a < b:
                    G[a, b] = True
    ng = len(groupes)
    tailles = np.array([len(v) for v in groupes.values()], float)

    def cout(p: dict) -> float:
        R = np.array([p.get(k, (0, 0))[0] for k in range(n)])
        C = np.array([p.get(k, (0, 0))[1] for k in range(n)])
        dr, dc = np.abs(R[:, None] - R[None, :]), np.abs(C[:, None] - C[None, :])
        pen = 3.0 * (dr == 0) + 2.0 * (dc == 0) + 4.0 * ((dr <= 1) & (dc <= 1))
        c = float((G * pen).sum())
        bord = np.array([est_bord(R[k], C[k]) for k in range(n)], float)
        nb = np.bincount(idx_groupe[idx_groupe >= 0], weights=bord[idx_groupe >= 0], minlength=ng)
        return c + 1.5 * float(((nb - tailles * frac_bord) ** 2).sum())

    courant = cout(pos)
    T0, T1 = 2.0, 0.05
    for it in range(iterations):
        T = T0 * (T1 / T0) ** (it / iterations)
        a, b = rng.choice(libres_idx, 2, replace=False)
        if noms[a] == noms[b]:
            continue
        pos[a], pos[b] = pos[b], pos[a]
        nouveau = cout(pos)
        if nouveau <= courant or rng.random() < np.exp((courant - nouveau) / T):
            courant = nouveau
        else:
            pos[a], pos[b] = pos[b], pos[a]
    return {**pos, **fixes}


def generer_plaque(propositions: pd.DataFrame, cfg: ConfigPlaque, condition_reference: pd.Series | None = None,
                   avertissements: list[str] | None = None) -> tuple[pd.DataFrame, list[str]]:
    """Plan de plaque : une ligne par puits (A01 ... H12).

    ``condition_reference`` : la condition (ligne de la table des conditions mesurées) reproduite dans les puits
    « LNP référence (pont) ». Si les conditions proposées sont moins nombreuses que prévu (espace restreint), les
    réplicats des conditions retenues sont augmentés pour remplir la plaque.
    """
    cfg.valider()
    avert = list(avertissements or [])
    rep = cfg.repartition()
    n_ctrl = rep["n_controles"]
    comp, a2 = composition_controles(n_ctrl, cfg.composition_controles)
    avert += a2
    n_conditions = len(propositions)
    libres = cfg.n_puits - n_ctrl
    n_rep = cfg.n_replicats_puits
    if n_conditions == 0:
        avert.append("aucune condition proposée : la plaque ne contient que des contrôles et des puits vides.")
    elif n_conditions < rep["n_conditions"]:
        n_rep = max(cfg.n_replicats_puits, libres // n_conditions)
        avert.append(f"seulement {n_conditions} conditions disponibles (sur {rep['n_conditions']} prévues, espace de conception "
                     f"restreint ou distance minimale) : réplicats portés à {n_rep} puits par condition.")
    etiq: list[tuple[str, str]] = []
    for r in propositions.itertuples():
        etiq += [(r.id, r.role)] * n_rep
    for nom, v in comp.items():
        etiq += [(nom, "vide" if nom == "vide" else "controle")] * v
    manque = cfg.n_puits - len(etiq)
    if manque < 0:
        avert.append(f"{-manque} puits en trop : certains réplicats sont retirés.")
        etiq = etiq[:cfg.n_puits]
    else:
        # le reste (nombre de puits non divisible par les réplicats) n'est jamais laissé vide :
        # ce sont des puits de référence supplémentaires (pont), qui servent l'effet plaque / lot
        etiq += [("LNP référence (pont)", "controle")] * manque
        if manque:
            avert.append(f"{manque} puits supplémentaires attribués à « LNP référence (pont) » (aucun puits vide).")
    pos = disposer(etiq, cfg.disposition, cfg.graine)
    cpt: dict[str, int] = {}
    lignes = []
    for k, (nom, role) in enumerate(etiq):
        i, j = pos[k]
        cpt[nom] = cpt.get(nom, 0) + 1
        lignes.append({"puits": f"{LIGNES[i]}{j + 1:02d}", "ligne": LIGNES[i], "colonne": j + 1, "etiquette": nom,
                       "role": role, "replicat": cpt[nom], "bord": est_bord(i, j)})
    plan = pd.DataFrame(lignes).sort_values(["ligne", "colonne"]).reset_index(drop=True)
    autres = ("id", "role", "mu", "sd", "mu_tox", "sd_tox", "p_faisable", "ei", "cei", "score_exploration", "condition_source")
    cols_cond = [c for c in propositions.columns if c not in autres]
    meta = propositions[["id"] + cols_cond].rename(columns={"id": "etiquette"})
    plan = plan.merge(meta, on="etiquette", how="left")
    plan["lnp_plan"] = plan["role"].isin(["optimisation", "exploration", "replication_lot"])
    if condition_reference is not None:
        m = plan["etiquette"] == "LNP référence (pont)"
        for c in cols_cond:
            if c in condition_reference.index and c != "hors_domaine":
                plan.loc[m, c] = condition_reference[c]
        plan["condition_reference"] = np.where(m, condition_reference.get("condition", ""), "")
    return plan, avert


# ---------------------------------------------------------------------------------------------------
#  figure et export
# ---------------------------------------------------------------------------------------------------
def figure_plaque(plan: pd.DataFrame, propositions: pd.DataFrame | None = None, titre: str = "Plaque Incucyte"):
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=(13.5, 6.2))
    ax = fig.add_axes([0.02, 0.08, 0.6, 0.78])
    for r in plan.itertuples():
        i, j = LIGNES.index(r.ligne), r.colonne - 1
        c = COULEURS[r.role]
        ax.scatter(j, i, s=1250, color=c, edgecolors="#444" if r.role != "vide" else "#bbb", linewidths=0.9, zorder=3)
        txt = COURT_CONTROLE.get(r.etiquette, r.etiquette) if r.role in ("controle", "vide") else r.etiquette
        ax.text(j, i, txt, ha="center", va="center", fontsize=7.2, color="white" if r.role in ("optimisation", "exploration", "replication_lot") else "#222",
                fontweight="bold", zorder=4)
    ax.set_xlim(-0.6, N_COL - 0.4)
    ax.set_ylim(7.6, -0.6)
    ax.set_xticks(range(N_COL))
    ax.set_xticklabels(range(1, N_COL + 1))
    ax.set_yticks(range(8))
    ax.set_yticklabels(list(LIGNES))
    ax.xaxis.tick_top()
    ax.set_aspect("equal")
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(length=0)
    ax.set_title(titre, fontsize=12, fontweight="bold", pad=26)
    h = [plt.Line2D([], [], marker="o", ls="", ms=11, mfc=COULEURS[k], mec="#444", label=LIBELLES_ROLES[k])
         for k in ("optimisation", "exploration", "replication_lot", "controle")]   # jamais de puits vide
    fig.legend(handles=h, loc="lower center", ncol=4, frameon=False, fontsize=9, bbox_to_anchor=(0.31, 0.0))
    ax2 = fig.add_axes([0.64, 0.05, 0.35, 0.82])
    ax2.axis("off")
    if propositions is not None and len(propositions):
        lip = [c for c in ("IL", "pct_IL", "pct_HL", "pct_PEG") if c in propositions.columns]
        t = propositions[["id", "role", "espece", "pH", "molarite"] + lip + ["mu", "p_faisable"]].copy()
        noms = ["id", "rôle", "espèce", "pH", "mM"] + [{"IL": "IL", "pct_IL": "%IL", "pct_HL": "%HL", "pct_PEG": "%PEG"}[c] for c in lip] \
            + ["TE préd.", "P(surv.)"]
        t["role"] = t["role"].map({"optimisation": "opt.", "exploration": "expl.", "replication_lot": "re-prod."})
        t["espece"] = t["espece"].map({"acetate": "acétate", "citrate": "citrate"})
        t["pH"] = t["pH"].map("{:.2f}".format)
        t["molarite"] = t["molarite"].map("{:.0f}".format)
        if "IL" in lip:
            t["IL"] = t["IL"].map({"SM-102": "SM-102", "DLin-MC3-DMA": "MC3", "ALC-0315": "ALC"}).fillna(t["IL"])
        for c in lip:
            if c.startswith("pct_"):
                t[c] = t[c].map("{:.1f}".format)
        t["mu"] = t["mu"].map("{:.2f}".format)
        t["p_faisable"] = (100 * t["p_faisable"]).map("{:.0f} %".format)
        tab = ax2.table(cellText=t.values, colLabels=noms, loc="upper center", cellLoc="center")
        tab.auto_set_font_size(False)
        tab.set_fontsize(7.5)
        tab.scale(1, 1.0 if len(t) <= 26 else 0.8)
        for (r_, c_), cell in tab.get_celld().items():
            cell.set_linewidth(0.3)
            if r_ == 0:
                cell.set_text_props(fontweight="bold")
    return fig


def exporter_excel(chemin: Path, plan: pd.DataFrame, propositions: pd.DataFrame, parametres: dict) -> Path:
    """Classeur : grille de la plaque (comme `design de plates.xlsx`), conditions, plan par puits, paramètres."""
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    grille = plan.pivot(index="ligne", columns="colonne", values="etiquette")
    with pd.ExcelWriter(chemin, engine="openpyxl") as w:
        grille.to_excel(w, sheet_name="Plaque")
        propositions.to_excel(w, sheet_name="Conditions", index=False)
        plan.to_excel(w, sheet_name="Puits", index=False)
        pd.DataFrame({"parametre": list(parametres), "valeur": [str(v) for v in parametres.values()]}).to_excel(
            w, sheet_name="Parametres", index=False)
    return chemin
