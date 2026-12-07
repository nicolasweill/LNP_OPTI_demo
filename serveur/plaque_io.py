"""Classeurs au format du modèle 02 : une feuille GCU, une feuille Confluence, une feuille Plate design.

* :func:`ecrire_classeur_plaque` — la **plaque proposée** : design de plate (grille de codes et
  tables de correspondance) et squelettes GCU / Confluence à remplacer par l'export Incucyte. Le
  même classeur, une fois les mesures collées, se réimporte tel quel ;
* :func:`simuler_classeur` — le même classeur avec des mesures **simulées**, pour faire la
  démonstration de la boucle sans attendre une vraie plaque.

Pour le classeur simulé, la « vérité » de chaque condition est tirée dans la loi a posteriori du
modèle, puis les cinétiques sont construites pour **redonner exactement cette valeur** une fois
relues par ``src.cinetique_te``. Ce ne sont pas des mesures.
"""
from __future__ import annotations

import datetime as dt
import io
from pathlib import Path

import chemins  # noqa: F401
import numpy as np
import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import parametres as P
import projets

LIGNES = projets.LIGNES
N_COL = projets.N_COL

#: pas de temps du suivi (étape 01.1 : 0 à 88 h toutes les 2 h)
HEURES = np.arange(0.0, 89.0, 2.0)

#: contrôles : valeurs de référence mesurées à l'étape 01.1 sur IHH (log10 AUC normalisée, toxicité)
CONTROLES_REF = {
    "mRNA libre": (4.74, -0.25),
    "LNP01 20mM acetate": (5.74, 0.39),
    "LNP01 20mM citrate": (5.82, 0.41),
    "LNP01 20mM H2O": (5.83, -0.13),
}
#: croissance (confluence finale / initiale) des puits Media : la référence de la toxicité
CROISSANCE_MEDIA = 2.18

GRAS = Font(bold=True)
CENTRE = Alignment(horizontal="center")
ENTETE = PatternFill("solid", fgColor="D6E4F7")


# ---------------------------------------------------------------------------------------------------
#  classeur au format du modèle 02 : GCU, Confluence, Plate design
# ---------------------------------------------------------------------------------------------------
#: étiquette du plan -> code réservé du modèle (voir ``modeles_io.CONTROLES``)
_CODE_CONTROLE = {"Media": "MED", "mRNA libre": "MRN", "LNP référence (pont)": "REF",
                  "LNP01 20mM H2O": "H2O", "vide": "VID"}
_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _gm():
    """Le générateur de modèles : une seule mise en page de design de plate pour tout le projet."""
    import sys
    racine = str(Path(__file__).resolve().parent.parent)
    if racine not in sys.path:
        sys.path.insert(0, racine)
    import generer_modeles
    return generer_modeles


def _code_court(k: int) -> str:
    """A, B, … Z, AA, AB, … : jamais un code réservé (ceux-là font trois lettres)."""
    return _ALPHABET[k] if k < 26 else _ALPHABET[k // 26 - 1] + _ALPHABET[k % 26]


def _texte_valeur(v) -> str:
    if isinstance(v, (int, float, np.floating)):
        s = f"{round(float(v), 6):.6f}".rstrip("0").rstrip(".")
        return s or "0"
    return str(v)


def _positions_et_grille(session, plan: pd.DataFrame, prop: pd.DataFrame):
    """Plan proposé -> tables de correspondance (une position par axe varié) et grille de codes."""
    registre = session.registre
    axes = [a for a in session.axes if a in prop.columns]
    positions, tables = [], {}
    for a in axes:
        p = registre.par_nom[a]
        if p.numerique:
            valeurs = sorted({round(float(v), 6) for v in prop[a].dropna()})
        else:
            valeurs = list(dict.fromkeys(str(v) for v in prop[a].dropna()))
        tables[a] = {v: _code_court(k) for k, v in enumerate(valeurs)}
        positions.append((p.entete_modele.replace("\n", " "), p.unite or "code",
                          [(tables[a][v], _texte_valeur(v)) for v in valeurs]))

    par_id = {str(r["id"]): r for r in prop.to_dict("records")}

    def code_condition(etiquette: str) -> str:
        r = par_id.get(str(etiquette))
        if r is None:
            return str(etiquette)
        morceaux = []
        for a in axes:
            v = r.get(a)
            if v is None or (isinstance(v, float) and not np.isfinite(v)):
                morceaux.append("")
            else:
                morceaux.append(tables[a][round(float(v), 6) if registre.par_nom[a].numerique
                                          else str(v)])
        return "-".join(morceaux)

    contenu = {}
    for r in plan.itertuples():
        i, j = LIGNES.index(r.ligne), r.colonne - 1
        if r.role == "vide":
            contenu[(i, j)] = "VID"
        elif r.role == "controle":
            contenu[(i, j)] = _CODE_CONTROLE.get(str(r.etiquette), str(r.etiquette))
        else:
            contenu[(i, j)] = code_condition(r.etiquette)
    return positions, contenu


def ecrire_classeur_plaque(session, grilles_gcu: dict | None = None, grilles_conf: dict | None = None,
                           heures=None, chemin: str | Path | None = None) -> bytes:
    """Plaque proposée -> classeur à trois feuilles, celles du modèle 02 : GCU, Confluence, Plate design.

    Sans grilles de mesure, les feuilles GCU et Confluence sont des squelettes à remplacer par
    l'export Incucyte. Avec, ce sont des mesures (simulées). Le design de plate est identique dans
    les deux cas : il est relu en même temps que les mesures, au dépôt.
    """
    gm = _gm()
    if session.prop is None or session.plan is None:
        session.proposer()
    lignee = str(session.parametres.get("lignee") or "")
    positions, contenu = _positions_et_grille(session, session.plan, session.prop)

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    m_gcu = "Total Green Object Integrated Intensity (GCU x µm²/Image)"
    m_conf = "Phase Object Confluence (%)"
    if grilles_gcu is not None:
        _ecrire_blocs(wb.create_sheet("GCU"), m_gcu, lignee, grilles_gcu, heures)
        _ecrire_blocs(wb.create_sheet("Confluence"), m_conf, lignee, grilles_conf, heures)
    else:
        gm._feuille_incucyte(wb.create_sheet("GCU"), m_gcu, gm.HEURES_EXEMPLE)
        gm._feuille_incucyte(wb.create_sheet("Confluence"), m_conf, gm.HEURES_EXEMPLE)
    gm.ecrire_design(wb.create_sheet("Plate design"), positions, contenu, lignee=lignee,
                     titre="Plate design — proposed plate",
                     sous_titre="Plate proposed by the application. Controls are in the reserved codes.",
                     exemple=False)
    tampon = io.BytesIO()
    wb.save(tampon)
    octets = tampon.getvalue()
    if chemin is not None:
        chemin = Path(chemin)
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_bytes(octets)
    return octets


# ---------------------------------------------------------------------------------------------------
#  export Incucyte simulé
# ---------------------------------------------------------------------------------------------------
def _ecrire_blocs(ws, metrique: str, lignee: str, grilles: dict[float, np.ndarray],
                  heures: np.ndarray) -> None:
    """Feuille au format export Incucyte : en-tête, puis un bloc par pas de temps."""
    ws.cell(row=1, column=1, value=f"Vessel Name: plaque_simulee_{lignee}")
    ws.cell(row=2, column=1, value=f"Metric: {metrique}")
    ws.cell(row=3, column=1, value=f"Cell Type: {lignee}")
    ws.cell(row=4, column=1, value="Passage: 0")
    ws.cell(row=5, column=1, value="Notes: DONNEES SIMULEES")
    ws.cell(row=6, column=1, value=f"Analysis: plaque_simulee_{lignee}")
    debut = dt.datetime(2026, 10, 1, 13, 17)
    r = 8
    for t in heures:
        ws.cell(row=r, column=1, value="Time Stamp:").font = GRAS
        ws.cell(row=r, column=2, value=debut + dt.timedelta(hours=float(t)))
        ws.cell(row=r, column=3, value="Elapsed:")
        ws.cell(row=r, column=4, value=float(t))
        ws.cell(row=r, column=5, value="hours")
        for j in range(1, N_COL + 1):
            c = ws.cell(row=r + 2, column=j + 1, value=j)
            c.font, c.alignment = GRAS, CENTRE
        for i, lettre in enumerate(LIGNES):
            ws.cell(row=r + 3 + i, column=1, value=lettre).font = GRAS
            for j in range(1, N_COL + 1):
                v = grilles[float(t)][i, j - 1]
                ws.cell(row=r + 3 + i, column=j + 1,
                        value=None if not np.isfinite(v) else round(float(v), 3))
        r += 12
    ws.column_dimensions["A"].width = 12
    for j in range(2, N_COL + 2):
        ws.column_dimensions[get_column_letter(j)].width = 12


def _forme_croissance(t: np.ndarray, t50: float = 30.0, k: float = 0.075) -> np.ndarray:
    s = 1.0 / (1.0 + np.exp(-k * (t - t50)))
    return (s - s[0]) / (s[-1] - s[0])


def _forme_expression(t: np.ndarray, t50: float, k: float, declin: float) -> np.ndarray:
    s = 1.0 / (1.0 + np.exp(-k * (t - t50)))
    s = (s - s[0]) / (1.0 - s[0])
    return np.clip(s * (1.0 - declin * np.clip((t - t50) / max(t[-1] - t50, 1.0), 0, None)), 0.0, None)


def _courbes_puits(y_cible: float, croissance: float, conf0: float, fond: float,
                   rng: np.random.Generator, heures: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Cinétiques dont la relecture redonne ``y_cible`` (log10 AUC normalisée) et ``croissance``."""
    conf = conf0 * (1.0 + (croissance - 1.0) * _forme_croissance(
        heures, t50=float(rng.uniform(26, 36)), k=float(rng.uniform(0.06, 0.09))))
    forme = _forme_expression(heures, t50=float(rng.uniform(8, 16)),
                              k=float(rng.uniform(0.18, 0.32)), declin=float(rng.uniform(0.05, 0.2)))
    integrale = float(np.trapezoid(forme / np.clip(conf, 1e-3, None), heures))
    amplitude = (10.0 ** y_cible) / max(integrale, 1e-12)
    return fond + amplitude * forme, conf


def simuler_classeur(session, chemin: str | Path | None = None, graine: int = 7,
                     heures: np.ndarray = HEURES) -> dict:
    """Export Incucyte simulé pour la plaque proposée de ``session``.

    Le classeur est au format du modèle 02 : feuilles ``GCU`` et ``Confluence`` (format d'un export
    réel) et feuille ``Plate design`` (le design, relu en même temps que les mesures).
    """
    if session.prop is None or session.plan is None:
        session.proposer()
    prop, plan = session.prop, session.plan
    modele, cfg, sd_tech = session.modele, session.cfg_obj, session.sd_tech
    lignee = session.parametres.get("lignee") or "lignee"
    rng = np.random.default_rng(int(graine))

    # ---- vérité des conditions expérimentales : tirage a posteriori + bruit de lot
    if hasattr(modele.te, "echantillon"):            # modèle de la littérature : tirage conjoint exact
        Xb, Xl, H = modele._entrees(prop)
        f = modele.te.echantillon(Xb, Xl, H, rng)
        g = modele.tox.echantillon(Xb, Xl, np.ones((len(Xb), 1)), rng)
    else:
        X = session._X(prop)
        f = modele.te.gp.sample_y(X, 1, random_state=int(rng.integers(1e9)))[:, 0] * modele.te.s0 + modele.te.mu0
        g = modele.tox.gp.sample_y(X, 1, random_state=int(rng.integers(1e9)))[:, 0] * modele.tox.s0 + modele.tox.mu0
    f = f + rng.normal(0, cfg.sd_lot, len(f))
    g = g + rng.normal(0, cfg.sd_lot_tox, len(g))
    verite = {str(r.id): (float(f[k]), float(g[k])) for k, r in enumerate(prop.itertuples())}
    verite.update(CONTROLES_REF)
    _, ref = modele.meilleur_faisable()
    if ref is not None:
        verite["LNP référence (pont)"] = (float(ref["mu"]) + float(rng.normal(0, cfg.sd_lot)),
                                          float(ref["mu_tox"]))

    grilles_gcu = {float(t): np.full((8, N_COL), np.nan) for t in heures}
    grilles_conf = {float(t): np.full((8, N_COL), np.nan) for t in heures}
    attendu = []
    media = [r.puits for r in plan.itertuples() if r.etiquette == projets.CONTROLE_REFERENCE]
    croissance_media = {p: CROISSANCE_MEDIA * (1 + (k - (len(media) - 1) / 2) * 0.05)
                        for k, p in enumerate(media)}

    for r in plan.itertuples():
        if r.role == "vide":
            continue
        i, j = LIGNES.index(r.ligne), r.colonne - 1
        conf0 = float(np.clip(rng.normal(14.0, 1.6), 8.0, 22.0))
        fond = float(rng.normal(3000.0, 350.0))
        if r.etiquette == projets.CONTROLE_REFERENCE:
            # aucune expression : le GCU décroît depuis son autofluorescence, comme à l'étape 01.1
            croissance = croissance_media.get(r.puits, CROISSANCE_MEDIA)
            conf = conf0 * (1.0 + (croissance - 1.0) * _forme_croissance(heures))
            base = float(rng.normal(43000.0, 3000.0))
            gcu = base * (1.0 - 0.25 * _forme_croissance(heures)) - rng.uniform(0, 200, len(heures))
            y_attendu = np.nan
        else:
            y_c, tox_c = verite.get(r.etiquette, (5.8, 0.1))
            y_w = y_c + float(rng.normal(0, sd_tech["y"]))
            tox_w = tox_c + float(rng.normal(0, sd_tech["tox"]))
            croissance = float(np.clip((1.0 - tox_w) * CROISSANCE_MEDIA, 1.02, 6.0))
            gcu, conf = _courbes_puits(y_w, croissance, conf0, fond, rng, heures)
            y_attendu = y_w
        for n, t in enumerate(heures):
            grilles_gcu[float(t)][i, j] = gcu[n]
            grilles_conf[float(t)][i, j] = conf[n]
        attendu.append({"puits": r.puits, "etiquette": r.etiquette, "role": r.role,
                        "log_auc_norm": y_attendu, "tox": 1.0 - croissance / CROISSANCE_MEDIA})

    octets = ecrire_classeur_plaque(session, grilles_gcu, grilles_conf, heures, chemin)
    return {"octets": octets, "attendu": pd.DataFrame(attendu), "verite": verite,
            "n_puits": int(len(attendu)),
            "feuille_gcu": "GCU", "feuille_confluence": "Confluence"}
