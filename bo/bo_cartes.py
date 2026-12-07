"""Cartes de l'espace de conception et diagnostics du modèle.

Pour chaque espèce de tampon (ligne) :

* **TE prédit** : moyenne du GP sur la métrique choisie (log10), avec le contour P(survie) = 50 % ;
* **incertitude** : écart-type du GP (où le modèle ne sait pas) ;
* **P(survie)** : probabilité que la toxicité reste sous le seuil ;
* **EI contrainte** : où l'on a le plus à gagner à mesurer (EI × P(survie)).

Les conditions déjà mesurées sont tracées en cercles (remplis par leur valeur dans la carte TE) ; les conditions
proposées pour la prochaine plaque sont tracées avec la couleur de leur rôle. Un cadre en tirets délimite le domaine
déjà mesuré : tout ce qui est en dehors est de l'extrapolation.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from bo_config import DOMAINE_MESURE, METRIQUES, ConfigObjectif
from bo_espace import EspaceConception
from bo_gp import ModeleGP
from bo_plaque import COULEURS

MARQUEURS = {"optimisation": "*", "exploration": "^", "replication_lot": "s"}
NOMS_ESPECE = {"acetate": "acétate", "citrate": "citrate"}


def _grille(esp: EspaceConception, espece: str, n: int) -> pd.DataFrame:
    lo, hi = esp.bornes_pH(espece)
    mlo, mhi = esp.bornes_molarite()
    ph = np.linspace(lo, hi, n) if lo < hi else np.array([lo])
    mol = np.geomspace(mlo, mhi, n) if mlo < mhi else np.array([mlo])
    return pd.DataFrame([{"espece": espece, "pH": p, "molarite": m} for m in mol for p in ph])


def _calculer(modele: ModeleGP, esp: EspaceConception, n: int) -> dict[str, pd.DataFrame]:
    return {e: modele.amelioration_esperee(_grille(esp, e, n)) for e in esp.especes()}


def _marquer(ax, esp_nom: str, cond: pd.DataFrame | None, props: pd.DataFrame | None, colorier: bool, cmap, vmin, vmax,
             deux_d: bool):
    if cond is not None:
        c = cond[cond["espece"] == esp_nom]
        if len(c):
            x, y = c["pH"], np.log10(c["molarite"]) if deux_d else c["molarite"]
            if colorier:
                ax.scatter(x, y, c=c["y"], cmap=cmap, vmin=vmin, vmax=vmax, s=62, edgecolors="black", linewidths=1.0, zorder=5)
            else:
                ax.scatter(x, y, s=30, facecolors="none", edgecolors="black", linewidths=0.9, zorder=5)
    if props is not None and len(props):
        p = props[props["espece"] == esp_nom]
        for role, g in p.groupby("role"):
            ax.scatter(g["pH"], np.log10(g["molarite"]) if deux_d else g["molarite"], marker=MARQUEURS[role],
                       s=150 if role == "optimisation" else 90, color=COULEURS[role], edgecolors="white", linewidths=1.2, zorder=6)


def cartes_espace(modele: ModeleGP, esp: EspaceConception, propositions: pd.DataFrame | None = None, n: int = 41,
                  titre: str = "", metrique: str = "auc_norm"):
    """Cartes 2D (deux paramètres continus actifs), courbes 1D (un seul) ou barres (aucun)."""
    import matplotlib.pyplot as plt

    res = _calculer(modele, esp, n)
    especes = esp.especes()
    nc = esp.n_continus()
    ylabel_te = "log10"
    if not titre:
        titre = "Métrique : " + METRIQUES[metrique][1]
    cond = modele.cond

    if nc == 2:
        fig, axes = plt.subplots(len(especes), 4, figsize=(18, 4.4 * len(especes)), squeeze=False)
        panneaux = [("mu", "TE prédit : " + ylabel_te, "viridis", None), ("sd", "incertitude (écart-type du GP)", "magma_r", None),
                    ("p_faisable", "P(toxicité sous le seuil)", "RdYlGn", (0, 1)), ("cei", "EI contrainte (où mesurer)", "YlOrBr", None)]
        bornes = {}
        for k, _, _, lim in panneaux:
            allv = np.concatenate([r[k].to_numpy() for r in res.values()])
            bornes[k] = lim or (float(np.nanmin(allv)), float(np.nanmax(allv)))
        for i, e in enumerate(especes):
            r = res[e]
            ph = np.sort(r["pH"].unique())
            lm = np.log10(np.sort(r["molarite"].unique()))
            for j, (k, nom, cmap, _) in enumerate(panneaux):
                ax = axes[i, j]
                Z = r.pivot(index="molarite", columns="pH", values=k).sort_index().to_numpy()
                im = ax.pcolormesh(ph, lm, Z, cmap=cmap, vmin=bornes[k][0], vmax=bornes[k][1], shading="auto")
                if k == "mu":
                    P = r.pivot(index="molarite", columns="pH", values="p_faisable").sort_index().to_numpy()
                    if P.min() < 0.5 < P.max():
                        ax.contour(ph, lm, P, levels=[0.5], colors="white", linestyles="--", linewidths=1.4)
                _marquer(ax, e, cond, propositions, colorier=(k == "mu"), cmap=cmap, vmin=bornes[k][0], vmax=bornes[k][1], deux_d=True)
                b_pH = DOMAINE_MESURE[e]["pH"]
                b_m = DOMAINE_MESURE["molarite"]
                ax.plot([b_pH[0], b_pH[1], b_pH[1], b_pH[0], b_pH[0]],
                        np.log10([b_m[0], b_m[0], b_m[1], b_m[1], b_m[0]]), "w--", lw=0.9, alpha=0.9)
                ax.set_title(f"{NOMS_ESPECE[e]} - {nom}", fontsize=10, fontweight="bold")
                ax.set_xlabel("pH de formulation")
                ticks = [m for m in (10, 25, 50, 75, 100) if 10 ** lm.min() * 0.99 <= m <= 10 ** lm.max() * 1.01]
                ax.set_yticks(np.log10(ticks))
                ax.set_yticklabels(ticks)
                if j == 0:
                    ax.set_ylabel("molarité du tampon (mM)")
                fig.colorbar(im, ax=ax, fraction=0.046, pad=0.02)
    else:
        fig, axes = plt.subplots(1, 4, figsize=(18, 4.2), squeeze=False)
        panneaux = [("mu", "TE prédit : " + ylabel_te), ("sd", "incertitude (écart-type du GP)"),
                    ("p_faisable", "P(toxicité sous le seuil)"), ("cei", "EI contrainte (où mesurer)")]
        cle = "pH" if "pH" in esp.actifs else "molarite"
        for j, (k, nom) in enumerate(panneaux):
            ax = axes[0, j]
            for e in especes:
                r = res[e].sort_values(cle)
                if nc == 0:
                    ax.bar(NOMS_ESPECE[e], r[k].iloc[0], color="#2a78d6" if e == "acetate" else "#e8683a", alpha=0.8)
                    continue
                ax.plot(r[cle], r[k], lw=2, label=NOMS_ESPECE[e])
                if k == "mu":
                    ax.fill_between(r[cle], r["mu"] - 2 * r["sd"], r["mu"] + 2 * r["sd"], alpha=0.15)
                if nc == 1:
                    if k == "mu":                      # conditions déjà mesurées sur la ligne de coupe
                        fixe = ("molarite", esp.cfg.valeurs_fixes["molarite"]) if cle == "pH" else ("pH", esp.cfg.valeurs_fixes["pH"])
                        c = cond[(cond["espece"] == e) & (np.isclose(cond[fixe[0]], float(fixe[1])))]
                        ax.scatter(c[cle], c["y"], s=40, color="black", zorder=5)
                    if propositions is not None and len(propositions):
                        p = propositions[propositions["espece"] == e]
                        for role, g in p.groupby("role"):
                            ax.scatter(g[cle], np.interp(g[cle], r[cle], r[k]), marker=MARQUEURS[role], s=120, color=COULEURS[role],
                                       edgecolors="white", linewidths=1.0, zorder=6)
            ax.set_title(nom, fontsize=10, fontweight="bold")
            ax.set_xlabel("pH de formulation" if cle == "pH" else "molarité du tampon (mM)")
            if cle == "molarite":
                ax.set_xscale("log")
            ax.grid(color="#e6e6e6")
            if k == "p_faisable":
                ax.set_ylim(-0.02, 1.02)
        if nc > 0:
            axes[0, 0].legend(frameon=False)
    if titre:
        fig.suptitle(titre, fontsize=12, fontweight="bold", y=1.02)
    fig.tight_layout()
    return fig


def figure_donnees(cond: pd.DataFrame, cfg: ConfigObjectif, titre: str = ""):
    """Aperçu des mesures : TE et toxicité de chaque condition, par espèce (pH en abscisse, molarité en ordonnée)."""
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 2, figsize=(11, 8), squeeze=False)
    for i, (col, nom, cmap) in enumerate((("y", "TE mesuré (log10)", "viridis"), ("tox", "toxicité mesurée", "RdYlGn_r"))):
        for j, e in enumerate(("acetate", "citrate")):
            ax = axes[i, j]
            c = cond[cond["espece"] == e]
            sc = ax.scatter(c["pH"], np.log10(c["molarite"]), c=c[col], cmap=cmap, s=420, edgecolors="black", linewidths=0.8)
            for r in c.itertuples():
                ax.text(r.pH, np.log10(r.molarite), f"{getattr(r, col):.2f}", ha="center", va="center", fontsize=7,
                        color="white" if cmap == "viridis" else "black")
            if col == "tox":
                m = c["tox"] > cfg.seuil_tox
                ax.scatter(c.loc[m, "pH"], np.log10(c.loc[m, "molarite"]), s=520, facecolors="none", edgecolors="#c0392b", linewidths=1.6)
            ax.set_title(f"{NOMS_ESPECE[e]} : {nom}" + (" (cercle rouge : au-dessus du seuil)" if col == "tox" else ""), fontsize=10)
            ax.set_xlabel("pH")
            ax.set_ylabel("molarité (mM)")
            ticks = [25, 50, 75, 100]
            ax.set_yticks(np.log10(ticks))
            ax.set_yticklabels(ticks)
            ax.margins(0.18)
            fig.colorbar(sc, ax=ax, fraction=0.046, pad=0.02)
    if titre:
        fig.suptitle(titre, fontsize=12, fontweight="bold")
    fig.tight_layout()
    return fig


def figure_diagnostic(modele: ModeleGP, titre: str = ""):
    """Validation croisée leave-one-condition-out : prédit contre mesuré, avec l'incertitude totale."""
    import matplotlib.pyplot as plt

    d = modele.validation_croisee()
    rs = modele.resume_validation().set_index("grandeur")
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.6))
    for ax, (nom, g) in zip(axes, d.groupby("grandeur", sort=False)):
        ax.errorbar(g["prediction"], g["observe"], xerr=1.645 * g["sd_total"], fmt="o", ms=4, color="#2a78d6",
                    ecolor="#b9cdee", elinewidth=1.0, capsize=0)
        lo, hi = min(g["observe"].min(), g["prediction"].min()), max(g["observe"].max(), g["prediction"].max())
        ax.plot([lo, hi], [lo, hi], "k--", lw=1)
        ax.set_xlabel("prédit hors de l'échantillon (barres : intervalle à 90 %)")
        ax.set_ylabel("mesuré")
        ax.set_title(f"{'Efficacité de transfection' if nom == 'TE' else 'Toxicité'} : Q² LOO {rs.loc[nom, 'Q2_LOO']:+.2f}, "
                     f"couverture 90 % = {100 * rs.loc[nom, 'couverture_90']:.0f} %", fontsize=10, fontweight="bold")
        ax.grid(color="#e6e6e6")
    if titre:
        fig.suptitle(titre, fontsize=12, fontweight="bold")
    fig.tight_layout()
    return fig
