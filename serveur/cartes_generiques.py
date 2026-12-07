"""Figures pour un nombre quelconque de paramètres, dans le style du notebook 05.

Trois figures :

* :func:`figure_mesures` — les conditions déjà mesurées, sur deux paramètres **choisis par
  l'utilisateur** (onglet 02) : un panneau pour l'efficacité de transfection, un pour la toxicité ;
* :func:`figure_diagnostic` — validation croisée « une condition laissée de côté », **mesuré en
  abscisse et prédit en ordonnée** (axes inversés par rapport au notebook, comme demandé) ;
* :func:`cartes_espace` — les quatre cartes de l'espace de conception (TE prédit, incertitude,
  P(survie), EI contrainte) sur les axes choisis, avec une ligne par valeur d'un axe catégoriel.

La mise en forme reprend celle de ``bo_cartes`` : mêmes palettes, mêmes marqueurs de rôle, cadre en
tirets autour du domaine déjà mesuré.
"""
from __future__ import annotations

import chemins  # noqa: F401
import numpy as np
import pandas as pd

import parametres as P
from bo_cartes import MARQUEURS
from bo_config import ConfigObjectif
from bo_plaque import COULEURS

PANNEAUX = (
    ("mu", "TE prédit (log10)", "viridis", None),
    ("sd", "incertitude (écart-type du GP)", "magma_r", None),
    ("p_faisable", "P(toxicité sous le seuil)", "RdYlGn", (0.0, 1.0)),
    ("cei", "EI contrainte (où mesurer)", "YlOrBr", None),
)


# ---------------------------------------------------------------------------------------------------
#  axes
# ---------------------------------------------------------------------------------------------------
def figure_bilan(bilan: dict, titre: str = ""):
    """Bilan d'une plaque : **mesuré en abscisse, prédit AVANT la mesure en ordonnée**.

    Une condition sur la diagonale a été bien prédite ; les barres sont l'intervalle à 90 % d'une
    nouvelle observation (modèle + bruit de lot + bruit technique). Les conditions dont l'écart dépasse
    deux incertitudes sont étiquetées : ce sont celles qui apprennent le plus au modèle.
    """
    import matplotlib.pyplot as plt
    from bo_plaque import LIBELLES_ROLES

    pro = bilan.get("prospectif") or {}
    lignes = pro.get("conditions") or []
    if not lignes:
        fig, ax = plt.subplots(figsize=(8, 2.4))
        ax.axis("off")
        ax.text(.5, .5, "Aucune condition proposée n'a été retrouvée dans cette plaque.",
                ha="center", va="center", fontsize=11, color="#555")
        return fig
    d = pd.DataFrame(lignes)
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.6))
    for ax, (cle, nom, y, mu, sd, z) in zip(axes, (("TE", "Efficacité de transfection", "y", "mu", "sd_total", "z"),
                                                     ("tox", "Toxicité", "tox", "mu_tox", "sd_total_tox", "z_tox"))):
        for role, t in d.groupby("role"):
            ax.errorbar(t[y], t[mu], yerr=Z90_FIG * t[sd], fmt="o", ms=5, color=COULEURS.get(role, "#888"),
                        ecolor="#cfd8ea", elinewidth=1.0, capsize=0, zorder=5,
                        label=LIBELLES_ROLES.get(role, role))
        lo, hi = float(min(d[y].min(), d[mu].min())), float(max(d[y].max(), d[mu].max()))
        marge = .05 * (hi - lo or 1.0)
        ax.plot([lo - marge, hi + marge], [lo - marge, hi + marge], "k--", lw=1, zorder=2)
        for _, r in d[d[z].abs() > 2.0].iterrows():
            ax.annotate(str(r["id"]), (r[y], r[mu]), xytext=(5, 5), textcoords="offset points", fontsize=7)
        g = (bilan["prospectif"].get("globale") or {}).get(cle) or {}
        ax.set_xlabel("mesuré")
        ax.set_ylabel("prédit avant la mesure (barres : intervalle à 90 %)")
        ax.set_title(f"{nom} : MAE {g.get('mae', float('nan')):.2f}, couverture 90 % = "
                     f"{100 * (g.get('couverture') or 0):.0f} %", fontsize=10, fontweight="bold")
        ax.grid(color="#e6e6e6")
    axes[0].legend(frameon=False, fontsize=8)
    if titre:
        fig.suptitle(titre, fontsize=12, fontweight="bold")
    fig.tight_layout()
    return fig


Z90_FIG = 1.645


def figure_bilan_cartes(carte: dict, registre: P.Registre, titre: str = ""):
    """Où le modèle a changé d'avis : TE prédit avant et après la plaque, différence, et incertitude.

    Une ligne par valeur de l'axe catégoriel. Avec deux axes continus, quatre cartes : TE prédit avant,
    TE prédit après (mêmes couleurs, les points mesurés par-dessus avec leur propre couleur : un point
    de la couleur du fond est une condition bien prédite), différence de TE (rouge : prédiction montée),
    changement d'incertitude (bleu : le modèle est plus sûr). Avec un seul axe continu, des courbes.
    """
    import matplotlib.pyplot as plt

    x, y, cat = carte["x"], carte.get("y"), carte.get("cat")
    categories = carte["categories"]
    xs = np.array(carte["xs"], float)
    ys = np.array(carte["ys"], float) if y else None

    def coord(nom, v):
        v = np.asarray(v, float)
        return np.log10(np.clip(v, 1e-9, None)) if registre.par_nom[nom].type == "log" else v

    X = coord(x, xs)
    Y = coord(y, ys) if y else None
    lignes = len(categories)
    points_de = lambda c: [p for p in carte["points"] if p["cat"] == c]

    if y is None:                                            # un seul axe continu : courbes
        fig, axes = plt.subplots(lignes, 3, figsize=(15, 4.0 * lignes), squeeze=False)
        for i, c in enumerate(categories):
            g = {k: np.array(v, float)[0] for k, v in carte["grilles"][c].items()}
            pts = points_de(c)
            lab = (registre.libelle_valeur(cat, c) + " - ") if cat else ""
            ax = axes[i, 0]
            ax.plot(X, g["mu_avant"], "--", color="#888", lw=1.6, label="avant")
            ax.plot(X, g["mu_apres"], "-", color="#2a78d6", lw=2, label="après")
            ax.fill_between(X, g["mu_apres"] - 2 * g["sd_apres"], g["mu_apres"] + 2 * g["sd_apres"], color="#2a78d6", alpha=.12)
            if pts:
                ax.scatter(coord(x, [p["x"] for p in pts]), [p["te"] for p in pts], s=34, color="black", zorder=6)
            ax.set_title(lab + "TE prédit avant et après", fontsize=10, fontweight="bold")
            ax = axes[i, 1]
            ax.axhline(0, color="#999", lw=.8)
            ax.plot(X, g["mu_apres"] - g["mu_avant"], color="#c0392b", lw=2)
            ax.set_title(lab + "Différence de TE (après − avant)", fontsize=10, fontweight="bold")
            ax = axes[i, 2]
            ax.plot(X, g["sd_avant"], "--", color="#888", lw=1.6, label="avant")
            ax.plot(X, g["sd_apres"], "-", color="#2a78d6", lw=2, label="après")
            ax.set_title(lab + "Incertitude du modèle (écart-type)", fontsize=10, fontweight="bold")
            for ax in axes[i]:
                ax.set_xlabel(_libelle_axe(x, registre))
                ax.grid(color="#e6e6e6")
                _graduer(ax, x, X, registre, "x")
            axes[i, 0].legend(frameon=False, fontsize=8)
        if titre:
            fig.suptitle(titre, fontsize=12, fontweight="bold", y=1.0)
        fig.tight_layout()
        return fig

    fig, axes = plt.subplots(lignes, 4, figsize=(18, 4.3 * lignes), squeeze=False)
    for i, c in enumerate(categories):
        g = {k: np.array(v, float) for k, v in carte["grilles"][c].items()}
        pts = points_de(c)
        lab = (registre.libelle_valeur(cat, c) + " - ") if cat else ""
        vmin = float(min(g["mu_avant"].min(), g["mu_apres"].min()))
        vmax = float(max(g["mu_avant"].max(), g["mu_apres"].max()))
        d_te = g["mu_apres"] - g["mu_avant"]
        d_sd = g["sd_apres"] - g["sd_avant"]
        lim_te, lim_sd = max(float(np.abs(d_te).max()), 1e-6), max(float(np.abs(d_sd).max()), 1e-6)
        panneaux = (("TE prédit avant", g["mu_avant"], "viridis", vmin, vmax),
                    ("TE prédit après", g["mu_apres"], "viridis", vmin, vmax),
                    ("Différence de TE (après − avant)", d_te, "RdBu_r", -lim_te, lim_te),
                    ("Changement d'incertitude (après − avant)", d_sd, "RdBu_r", -lim_sd, lim_sd))
        for j, (nom, Z, cmap, lo, hi) in enumerate(panneaux):
            ax = axes[i, j]
            im = ax.pcolormesh(X, Y, Z, cmap=cmap, vmin=lo, vmax=hi, shading="auto")
            if pts:
                px, py = coord(x, [p["x"] for p in pts]), coord(y, [p["y"] for p in pts])
                if j < 2:                                    # couleur du point = TE mesuré, sur la même échelle
                    ax.scatter(px, py, c=[p["te"] for p in pts], cmap=cmap, vmin=lo, vmax=hi, s=52,
                               edgecolors="black", linewidths=1.0, zorder=5)
                else:
                    ax.scatter(px, py, s=14, color="black", zorder=5)
            ax.set_title(lab + nom, fontsize=10, fontweight="bold")
            ax.set_xlabel(_libelle_axe(x, registre))
            if j == 0:
                ax.set_ylabel(_libelle_axe(y, registre))
            _graduer(ax, x, X, registre, "x")
            _graduer(ax, y, Y, registre, "y")
            fig.colorbar(im, ax=ax, fraction=.046, pad=.02)
    if titre:
        fig.suptitle(titre, fontsize=12, fontweight="bold", y=1.0)
    fig.tight_layout()
    return fig


def _coord(d: pd.DataFrame, nom: str, registre: P.Registre) -> np.ndarray:
    """Coordonnée tracée : log10 pour les paramètres de type « log », valeur brute sinon."""
    x = pd.to_numeric(d[nom], errors="coerce").to_numpy(float)
    p = registre.par_nom.get(nom)
    return np.log10(np.clip(x, 1e-9, None)) if p is not None and p.type == "log" else x


def _libelle_axe(nom: str, registre: P.Registre) -> str:
    p = registre.par_nom[nom]
    return p.libelle + (f" ({p.unite})" if p.unite and not p.unite.startswith(":") else "")


def _graduer(ax, nom: str, valeurs: np.ndarray, registre: P.Registre, axe: str = "y") -> None:
    """Graduations en unités réelles même quand l'axe est tracé en log10."""
    if registre.par_nom[nom].type != "log" or not len(valeurs):
        return
    lo, hi = float(np.nanmin(valeurs)), float(np.nanmax(valeurs))
    jolies = [v for v in (1, 2, 5, 10, 20, 25, 50, 75, 100, 150, 200, 500)
              if 10 ** lo * 0.99 <= v <= 10 ** hi * 1.01]
    if len(jolies) < 2:
        jolies = list(np.round(np.geomspace(max(10 ** lo, 1e-6), 10 ** hi, 4), 1))
    t = np.log10(jolies)
    (ax.set_yticks if axe == "y" else ax.set_xticks)(t)
    (ax.set_yticklabels if axe == "y" else ax.set_xticklabels)([f"{v:g}" for v in jolies])


def axes_affichables(conditions: pd.DataFrame, registre: P.Registre | None = None) -> list[str]:
    """Paramètres qui varient dans les mesures : ceux qu'on peut porter sur un graphique."""
    registre = registre or P.BASE
    return [n for n in registre.noms if len(registre.valeurs_distinctes(conditions, n)) >= 2]


# ---------------------------------------------------------------------------------------------------
#  onglet 02 — mesures
# ---------------------------------------------------------------------------------------------------
#: les deux grandeurs mesurées, une par rangée de la planche
GRANDEURS = (("y", "TE mesurée (log10)", "viridis"),
             ("tox", "Toxicité mesurée", "RdYlGn_r"))


def colonne_par_defaut(cond: pd.DataFrame, registre: P.Registre, rang: int = 0) -> dict:
    """Réglages de départ d'une colonne : un axe fixe s'il existe, puis deux axes numériques."""
    dispo = axes_affichables(cond, registre)
    continus = [a for a in dispo if registre.par_nom[a].numerique]
    categoriels = [a for a in dispo if not registre.par_nom[a].numerique]
    fixe = categoriels[0] if categoriels else None
    valeurs = [str(v) for v in registre.valeurs_distinctes(cond, fixe)] if fixe else []
    return {
        "fixe": fixe,
        "valeur": valeurs[min(rang, len(valeurs) - 1)] if valeurs else None,
        "x": continus[0] if continus else None,
        "y": continus[1] if len(continus) > 1 else None,
    }


def _panneau(ax, sous, col, nom, cmap, vmin, vmax, x, y, cfg, registre, etiquettes, fixe):
    """Un des quatre graphiques : les conditions, colorées par la grandeur mesurée."""
    import matplotlib.pyplot as plt

    if not len(sous) or x is None:
        ax.axis("off")
        ax.text(.5, .5, "aucune condition pour ce choix", ha="center", va="center",
                fontsize=9, color="#888", transform=ax.transAxes)
        return
    # Deux conditions qui ne diffèrent que par un paramètre non représenté tombent au même point :
    # on les moyenne plutôt que d'empiler des étiquettes illisibles.
    pts = sous.assign(_x=_coord(sous, x, registre),
                      _y=_coord(sous, y, registre) if y else 0.0)
    pts = pts.groupby(["_x", "_y"], as_index=False).agg(val=(col, "mean"), n=(col, "size"))
    xs, ys = pts["_x"].to_numpy(), pts["_y"].to_numpy()
    sc = ax.scatter(xs, ys, c=pts["val"], cmap=cmap, vmin=vmin, vmax=vmax,
                    s=360 if y else 180, edgecolors="black", linewidths=.8, zorder=3)
    if etiquettes and len(pts) <= 40:
        palette = plt.get_cmap(cmap)
        etendue = (vmax - vmin) or 1.0
        for k, r in enumerate(pts.itertuples()):
            # la couleur du texte suit la luminance du disque : du blanc sur un jaune clair ne se
            # lit pas, du noir sur un violet sombre non plus
            rouge, vert, bleu, _ = palette(float(np.clip((r.val - vmin) / etendue, 0, 1)))
            clair = .299 * rouge + .587 * vert + .114 * bleu > .55
            ax.text(xs[k], ys[k], f"{r.val:.2f}" + (f"\n×{r.n}" if r.n > 1 else ""),
                    ha="center", va="center", linespacing=.9, fontsize=6.5,
                    color="#111111" if clair else "white", zorder=4)
    if col == "tox":                         # cercle rouge : au-dessus du seuil de toxicité
        m = (pts["val"] > cfg.seuil_tox).to_numpy()
        ax.scatter(xs[m], ys[m], s=460 if y else 240, facecolors="none",
                   edgecolors="#c0392b", linewidths=1.6, zorder=5)
    # « TE mesurée (log10) Espèce : acétate » — le nom de la variable fixe, puis sa valeur
    ax.set_title(nom + (f" {fixe[0]} : {fixe[1]}" if fixe else ""), fontsize=9.5)
    ax.set_xlabel(_libelle_axe(x, registre))
    _graduer(ax, x, xs, registre, "x")
    if y:
        ax.set_ylabel(_libelle_axe(y, registre))
        _graduer(ax, y, ys, registre, "y")
    else:
        ax.set_yticks([])
    ax.margins(.2)
    ax.set_axisbelow(True)                   # grille derrière les points, pas par-dessus
    ax.grid(color="#eeeeee", zorder=0)
    return sc


def figure_mesures(cond: pd.DataFrame, cfg: ConfigObjectif, colonnes: list[dict] | None = None,
                   titre: str = "", etiquettes: bool = True,
                   registre: P.Registre | None = None):
    """Planche 2 × 2 : TE mesurée en haut, toxicité en bas, une colonne par réglage demandé.

    Chaque colonne est décrite par ``{"fixe", "valeur", "x", "y"}`` : le paramètre tenu fixe et sa
    valeur (affichés dans le titre du graphique), puis les deux axes. Les deux rangées partagent
    ces réglages — comparer la toxicité à l'efficacité n'a de sens que sur les mêmes conditions.
    """
    import matplotlib.pyplot as plt

    registre = registre or P.BASE
    if colonnes is None:
        colonnes = [colonne_par_defaut(cond, registre, k) for k in range(2)]
    colonnes = colonnes[:2] or [colonne_par_defaut(cond, registre)]

    if all(c.get("x") is None for c in colonnes):
        fig, ax = plt.subplots(figsize=(8, 2.4))
        ax.axis("off")
        ax.text(.5, .5, "Aucun paramètre numérique ne varie dans les mesures affichées.",
                ha="center", va="center", fontsize=11, color="#555")
        return fig

    nc = len(colonnes)
    fig, axes_g = plt.subplots(2, nc, figsize=(max(5.6 * nc, 6.6), 7.8), squeeze=False)

    sous_tables, montres = [], set()
    for c in colonnes:
        d = cond
        if c.get("fixe") and c.get("valeur") not in (None, ""):
            d = d[d[c["fixe"]].astype(str) == str(c["valeur"])]
        sous_tables.append(d)
        montres.update(a for a in (c.get("x"), c.get("y"), c.get("fixe")) if a)

    for i, (col, nom, cmap) in enumerate(GRANDEURS):
        valeurs = pd.to_numeric(cond[col], errors="coerce").dropna()
        vmin, vmax = (float(valeurs.min()), float(valeurs.max())) if len(valeurs) else (0.0, 1.0)
        for j, (c, sous) in enumerate(zip(colonnes, sous_tables)):
            fixe = ((registre.par_nom[c["fixe"]].libelle,
                     registre.libelle_valeur(c["fixe"], c["valeur"]))
                    if c.get("fixe") in registre.par_nom and c.get("valeur") not in (None, "")
                    else None)
            sc = _panneau(axes_g[i, j], sous, col, nom, cmap, vmin, vmax,
                          c.get("x"), c.get("y"), cfg, registre, etiquettes, fixe)
            if sc is not None:
                fig.colorbar(sc, ax=axes_g[i, j], fraction=.046, pad=.02)

    caches = [a for a in axes_affichables(cond, registre) if a not in montres]
    if caches:
        noms = ", ".join(registre.par_nom[a].libelle for a in caches)
        fig.text(.5, .005, f"Varient aussi mais ne sont pas représentés : {noms}. "
                           "Les conditions qui se superposent sont moyennées (×n).",
                 ha="center", fontsize=8.5, style="italic", color="#a03000")
    if titre:
        fig.suptitle(titre, fontsize=12, fontweight="bold")
    fig.tight_layout(rect=(0, .03 if caches else 0, 1, 1))
    return fig


# ---------------------------------------------------------------------------------------------------
#  onglet 02 — diagnostic (axes inversés)
# ---------------------------------------------------------------------------------------------------
def figure_diagnostic(modele, titre: str = "", d=None, resume=None):
    """Validation croisée : **mesuré en abscisse, prédit en ordonnée**, barres = intervalle à 90 %.

    ``d`` et ``resume`` évitent de refaire les 2n ajustements de GP quand l'appelant les a déjà.
    """
    import matplotlib.pyplot as plt

    d = modele.validation_croisee() if d is None else d
    rs = (modele.resume_validation() if resume is None else resume).set_index("grandeur")
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.6))
    for ax, (nom, g) in zip(axes, d.groupby("grandeur", sort=False)):
        ax.errorbar(g["observe"], g["prediction"], yerr=1.645 * g["sd_total"], fmt="o", ms=4,
                    color="#2a78d6", ecolor="#b9cdee", elinewidth=1.0, capsize=0, zorder=5)
        lo = min(g["observe"].min(), g["prediction"].min())
        hi = max(g["observe"].max(), g["prediction"].max())
        ax.plot([lo, hi], [lo, hi], "k--", lw=1, zorder=2)
        ax.set_xlabel("mesuré")
        ax.set_ylabel("prédit hors de l'échantillon (barres : intervalle à 90 %)")
        ax.set_title(f"{'Efficacité de transfection' if nom == 'TE' else 'Toxicité'} : "
                     f"Q² LOO {rs.loc[nom, 'Q2_LOO']:+.2f}, "
                     f"couverture 90 % = {100 * rs.loc[nom, 'couverture_90']:.0f} %",
                     fontsize=10, fontweight="bold")
        ax.grid(color="#e6e6e6")
    if titre:
        fig.suptitle(titre, fontsize=12, fontweight="bold")
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------------------------------
#  onglet 04 — cartes de l'espace
# ---------------------------------------------------------------------------------------------------
def _grille(espace, x: str, y: str | None, cat: str | None, valeur_cat, n: int) -> pd.DataFrame:  # noqa: D401
    vx = espace._valeurs_axe(x, n)
    vy = espace._valeurs_axe(y, n) if y else [None]
    lignes = []
    for b in vy:
        for a in vx:
            ligne = dict(espace.reference)
            ligne[x] = a
            if y:
                ligne[y] = b
            if cat is not None:
                ligne[cat] = valeur_cat
            lignes.append(ligne)
    d = pd.DataFrame(lignes)
    for nom in espace.colonnes:
        if nom not in d.columns:
            d[nom] = espace.reference.get(nom)
    return d


def _marquer(ax, cond, props, x, y, cat, valeur_cat, colorier, cmap, vmin, vmax, registre):
    def filtrer(d):
        if d is None or not len(d):
            return None
        if cat is not None and cat in d.columns:
            d = d[d[cat].astype(str) == str(valeur_cat)]
        return d if len(d) else None

    c = filtrer(cond)
    if c is not None:
        xs, ys = _coord(c, x, registre), (_coord(c, y, registre) if y else np.zeros(len(c)))
        if colorier:
            ax.scatter(xs, ys, c=c["y"], cmap=cmap, vmin=vmin, vmax=vmax, s=62,
                       edgecolors="black", linewidths=1.0, zorder=5)
        else:
            ax.scatter(xs, ys, s=30, facecolors="none", edgecolors="black", linewidths=.9, zorder=5)
    p = filtrer(props)
    if p is not None:
        for role, g in p.groupby("role"):
            ax.scatter(_coord(g, x, registre), _coord(g, y, registre) if y else np.zeros(len(g)),
                       marker=MARQUEURS.get(role, "o"), s=150 if role == "optimisation" else 90,
                       color=COULEURS.get(role, "#888"), edgecolors="white", linewidths=1.2, zorder=6)


def cartes_espace(modele, espace, propositions: pd.DataFrame | None = None, n: int = 31,
                  titre: str = "", metrique: str = "auc_norm",
                  registre: P.Registre | None = None):
    """Quatre cartes par valeur de l'axe catégoriel, sur les axes continus choisis."""
    import matplotlib.pyplot as plt

    registre = registre or getattr(espace, "registre", None) or P.BASE
    cond = modele.cond
    continus = espace.axes_continus()
    categoriels = espace.axes_categoriels()
    x = continus[0] if continus else None
    y = continus[1] if len(continus) > 1 else None
    cat = categoriels[0] if categoriels else None
    categories = ([str(v) for v in registre.valeurs_distinctes(cond, cat)] or
                  [str(espace.reference.get(cat))]) if cat else [None]
    # une carte ne montre que deux axes : les autres sont figés, il faut le dire
    figes = [(a, espace.reference.get(a)) for a in espace.axes if a not in (x, y, cat)]

    if x is None:                                   # aucun axe continu : barres par catégorie
        d = espace.candidats()
        ev = modele.amelioration_esperee(d)
        fig, axes = plt.subplots(1, 4, figsize=(16, 3.8), squeeze=False)
        for j, (k, nom, _, _) in enumerate(PANNEAUX):
            ax = axes[0, j]
            if cat:
                ax.bar([registre.libelle_valeur(cat, v) for v in ev[cat]], ev[k], color="#2a78d6", alpha=.85)
            else:
                ax.bar(["condition"], ev[k].iloc[:1], color="#2a78d6", alpha=.85)
            ax.set_title(nom, fontsize=10, fontweight="bold")
            ax.grid(color="#e6e6e6", axis="y")
        if titre:
            fig.suptitle(titre, fontsize=12, fontweight="bold", y=1.04)
        fig.tight_layout()
        return fig

    # évaluation du modèle sur chaque grille
    res = {c: modele.amelioration_esperee(_grille(espace, x, y, cat, c, n)) for c in categories}
    bornes = {}
    for k, _, _, lim in PANNEAUX:
        v = np.concatenate([r[k].to_numpy() for r in res.values()])
        bornes[k] = lim or (float(np.nanmin(v)), float(np.nanmax(v)))

    if y is None:                                   # un seul axe continu : courbes
        fig, axes = plt.subplots(1, 4, figsize=(17, 4.2), squeeze=False)
        for j, (k, nom, _, _) in enumerate(PANNEAUX):
            ax = axes[0, j]
            for c in categories:
                r = res[c].sort_values(x)
                xs = _coord(r, x, registre)
                ax.plot(xs, r[k], lw=2, zorder=2,
                        label=registre.libelle_valeur(cat, c) if cat else None)
                if k == "mu":
                    ax.fill_between(xs, r["mu"] - 2 * r["sd"], r["mu"] + 2 * r["sd"], alpha=.15)
                # les conditions proposées se posent SUR la courbe : à y = 0 elles écraseraient
                # l'échelle et ne diraient rien de ce que le modèle prédit pour elles
                if propositions is not None and len(propositions):
                    p = (propositions if cat is None
                         else propositions[propositions[cat].astype(str) == str(c)])
                    for role, g in p.groupby("role"):
                        xp = _coord(g, x, registre)
                        ax.scatter(xp, np.interp(xp, xs, r[k].to_numpy()),
                                   marker=MARQUEURS.get(role, "o"),
                                   s=150 if role == "optimisation" else 90,
                                   color=COULEURS.get(role, "#888"), edgecolors="white",
                                   linewidths=1.2, zorder=6)
                if k == "mu":
                    sous = cond if cat is None else cond[cond[cat].astype(str) == str(c)]
                    if len(sous):
                        ax.scatter(_coord(sous, x, registre), sous["y"], s=36, color="black",
                                   edgecolors="white", linewidths=.6, zorder=7)
            ax.set_title(nom, fontsize=10, fontweight="bold")
            ax.set_xlabel(_libelle_axe(x, registre))
            _graduer(ax, x, _coord(res[categories[0]], x, registre), registre, "x")
            ax.grid(color="#e6e6e6")
            if k == "p_faisable":
                ax.set_ylim(-.02, 1.02)
        if cat:
            axes[0, 0].legend(frameon=False)
        _note_figes(fig, figes, registre, modele, espace, x, None)
        if titre:
            fig.suptitle(titre, fontsize=12, fontweight="bold", y=1.04)
        fig.tight_layout(rect=(0, .06 if figes else 0, 1, 1))
        return fig

    # deux axes continus : cartes
    fig, axes = plt.subplots(len(categories), 4, figsize=(18, 4.4 * len(categories)), squeeze=False)
    for i, c in enumerate(categories):
        r = res[c]
        ux = np.sort(np.unique(_coord(r, x, registre)))
        uy = np.sort(np.unique(_coord(r, y, registre)))
        for j, (k, nom, cmap, _) in enumerate(PANNEAUX):
            ax = axes[i, j]
            Z = (r.assign(_x=_coord(r, x, registre), _y=_coord(r, y, registre))
                 .pivot_table(index="_y", columns="_x", values=k).sort_index().to_numpy())
            im = ax.pcolormesh(ux, uy, Z, cmap=cmap, vmin=bornes[k][0], vmax=bornes[k][1], shading="auto")
            if k == "mu":
                Pf = (r.assign(_x=_coord(r, x, registre), _y=_coord(r, y, registre))
                      .pivot_table(index="_y", columns="_x", values="p_faisable").sort_index().to_numpy())
                if np.nanmin(Pf) < .5 < np.nanmax(Pf):
                    ax.contour(ux, uy, Pf, levels=[.5], colors="white", linestyles="--", linewidths=1.4)
            _marquer(ax, cond, propositions, x, y, cat, c, k == "mu", cmap, bornes[k][0],
                     bornes[k][1], registre)
            # cadre en tirets : enveloppe des valeurs déjà mesurées
            sous = cond if cat is None else cond[cond[cat].astype(str) == str(c)]
            if len(sous):
                mx, my = _coord(sous, x, registre), _coord(sous, y, registre)
                x0, x1, y0, y1 = np.nanmin(mx), np.nanmax(mx), np.nanmin(my), np.nanmax(my)
                if np.isfinite([x0, x1, y0, y1]).all() and x1 > x0 and y1 > y0:
                    ax.plot([x0, x1, x1, x0, x0], [y0, y0, y1, y1, y0], "w--", lw=.9, alpha=.9)
            entete = (f"{registre.libelle_valeur(cat, c)} - " if cat else "") + nom
            ax.set_title(entete, fontsize=10, fontweight="bold")
            ax.set_xlabel(_libelle_axe(x, registre))
            _graduer(ax, x, ux, registre, "x")
            if j == 0:
                ax.set_ylabel(_libelle_axe(y, registre))
            _graduer(ax, y, uy, registre, "y")
            fig.colorbar(im, ax=ax, fraction=.046, pad=.02)
    _note_figes(fig, figes, registre, modele, espace, x, y)
    if titre:
        fig.suptitle(titre, fontsize=12, fontweight="bold", y=1.02)
    fig.tight_layout(rect=(0, .04 if figes else 0, 1, 1))
    return fig


def _note_figes(fig, figes, registre, modele, espace, x, y) -> None:
    """Dit sous la figure quels axes sont figés, et prévient si la carte en devient plate.

    Une carte ne fait varier que deux axes. Si le modèle a mis l'essentiel de la variation sur un
    axe qui n'est pas affiché, les quatre panneaux paraissent uniformes alors que le modèle, lui,
    a bien appris quelque chose : mieux vaut le dire que laisser croire à un bug.
    """
    if not figes:
        return
    bouts = [f"{registre.par_nom[a].libelle} = {registre.libelle_valeur(a, v)}" for a, v in figes]
    message = "Axes figés sur cette carte : " + " · ".join(bouts) + "."
    try:
        total = modele.amelioration_esperee(espace.candidats())["mu"]
        etendue_totale = float(total.max() - total.min())
        vus = modele.amelioration_esperee(_grille(espace, x, y, None, None, 21))["mu"]
        etendue_vue = float(vus.max() - vus.min())
        if etendue_totale > 1e-9 and etendue_vue < 0.15 * etendue_totale:
            message += (f" Ces deux axes n'expliquent qu'une faible part de la variation apprise "
                        f"({etendue_vue:.3f} sur {etendue_totale:.3f} en log10) : la carte paraît "
                        f"uniforme, mais le modèle varie surtout selon les axes figés.")
    except Exception:                        # une note ne doit jamais empêcher la figure
        pass
    fig.text(.5, .005, message, ha="center", fontsize=8.5, style="italic", color="#a03000")
