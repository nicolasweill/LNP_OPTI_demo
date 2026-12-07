"""Fabrique des classeurs d'exemple **pré-remplis**, pour essayer l'application sans manipuler.

Trois fichiers dans ``modeles/exemples/`` :

* ``exemple_01_base_formulation.xlsx`` — la formulation de base entièrement renseignée, avec deux
  paramètres déclarés par l'utilisateur (« Ionic strength », « mRNA construct ») : de quoi vérifier
  que l'application accepte autre chose que ce qu'elle connaît au départ ;
* ``exemple_02_plaque_tampon.xlsx`` — une plaque qui fait varier le tampon (espèce, pH, molarité),
  comme à l'étape 01.1 : le cas où l'application utilise le code du notebook tel quel ;
* ``exemple_03_plaque_lipides.xlsx`` — une plaque qui fait varier le **lipide ionisable, son rapport
  molaire et la force ionique** : le cas où l'espace et le noyau génériques prennent le relais.
  C'est la démonstration que l'outil n'est pas limité au tampon.

**Les mesures de ces fichiers sont fabriquées.** Les cinétiques GCU et confluence sont construites
pour qu'une relecture redonne exactement la valeur voulue ; elles ne proviennent d'aucune
expérience. Elles suivent une réponse choisie à l'avance (un optimum du rapport de lipide ionisable
vers 48 mol %, un effet de l'espèce du tampon, une toxicité qui monte avec le pH du citrate), afin
que le modèle ait quelque chose à apprendre.

Usage ::

    python generer_exemples.py
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
for _dossier in (ICI, ICI / "serveur"):     # generer_modeles est à côté, le reste dans serveur/
    if str(_dossier) not in sys.path:
        sys.path.insert(0, str(_dossier))

import numpy as np  # noqa: E402
import openpyxl  # noqa: E402

import generer_modeles as G  # noqa: E402
import modeles_io as M  # noqa: E402
import parametres as P  # noqa: E402
import plaque_io  # noqa: E402

SORTIE = ICI / "modeles" / "exemples"
HEURES = plaque_io.HEURES
LIGNES = "ABCDEFGH"

#: paramètres déclarés par l'utilisateur dans le bloc libre du modèle 01
PERSONNALISES = [("Ionic strength (mM)", 100.0), ("mRNA construct", "eGFP")]

#: valeurs de la formulation de base, au-delà de ce que le modèle porte déjà
COMPLEMENT = {"lipid_total": 12.5, "espece": "acetate", "molarite": 25.0, "pH": 4.0,
              "melangeur": "Herringbone (SHM)", "TFR": 12.0, "FRR": 3.0}


# ---------------------------------------------------------------------------------------------------
#  fichier 01 — formulation de base remplie
# ---------------------------------------------------------------------------------------------------
def fichier_01(chemin: Path, modele: bytes) -> Path:
    wb = openpyxl.load_workbook(io.BytesIO(modele))
    ws = wb["Base formulation"]
    entetes = [ws.cell(row=5, column=j).value for j in range(1, ws.max_column + 1)]
    par_nom = {}
    for j, e in enumerate(entetes, start=1):
        p = P.BASE.par_entete(e) if e else None
        if p is not None:
            par_nom[p.nom] = j
    for nom, valeur in COMPLEMENT.items():
        if nom in par_nom:
            ws.cell(row=6, column=par_nom[nom], value=valeur)
    libre = next(j for j, e in enumerate(entetes, start=1)
                 if e and str(e).lower().startswith("your parameter"))
    for k, (entete, valeur) in enumerate(PERSONNALISES):
        ws.cell(row=5, column=libre + k, value=entete)
        ws.cell(row=6, column=libre + k, value=valeur)
    ws.cell(row=6, column=len(entetes),
            value="EXEMPLE — valeurs de démonstration, pas une formulation réelle.")
    chemin.parent.mkdir(parents=True, exist_ok=True)
    wb.save(chemin)
    return chemin


# ---------------------------------------------------------------------------------------------------
#  plans de plaque
# ---------------------------------------------------------------------------------------------------
CONTROLES_RANGEES = [["REF"] * 3, ["MED"] * 3, ["MRN"] * 3, ["H2O"] * 3,
                     ["REF"] * 3, ["MED"] * 3, ["MRN"] * 3, ["VID"] * 3]


def _plan(codes: list[str]) -> dict:
    """24 conditions × 3 réplicats en colonnes 1 à 9, contrôles en colonnes 10 à 12."""
    if len(codes) != 24:
        raise ValueError(f"il faut 24 conditions, reçu {len(codes)}")
    contenu = {}
    for i in range(8):
        for b in range(3):
            code = codes[i * 3 + b]
            for k in range(3):
                contenu[(i, b * 3 + k)] = code
        for k in range(3):
            contenu[(i, 9 + k)] = CONTROLES_RANGEES[i][k]
    return contenu


_E = {p.nom: p.entete_modele.replace("\n", " ") for p in P.PARAMETRES}

#: plaque « tampon » : espèce × pH × molarité, le plan de l'étape 01.1
POSITIONS_TAMPON = [
    (_E["espece"], "1 letter", [("A", "acetate"), ("C", "citrate")]),
    (_E["pH"], "2 digits, pH × 10", [("30", "3.0"), ("40", "4.0"), ("50", "5.0"), ("60", "6.0")]),
    (_E["molarite"], "1 letter", [("A", "25"), ("B", "50"), ("C", "75"), ("D", "100")]),
]
CODES_TAMPON = [f"{e}-{ph}-{m}"
                for e, ph in (("A", "40"), ("C", "30"), ("C", "50"),
                              ("A", "50"), ("C", "40"), ("C", "60"))
                for m in "ABCD"]

#: plaque « lipides » : lipide ionisable × rapport molaire × force ionique (paramètre déclaré)
POSITIONS_LIPIDES = [
    (_E["IL"], "1 letter", [("S", "SM-102"), ("M", "DLin-MC3-DMA"), ("A", "ALC-0315")]),
    (_E["pct_IL"], "2 digits, mol %", [("40", "40"), ("45", "45"), ("50", "50"), ("55", "55")]),
    ("Ionic strength (mM)", "1 letter", [("L", "50"), ("H", "150")]),
]
CODES_LIPIDES = [f"{il}-{pct}-{i}" for il in "SMA" for pct in ("40", "45", "50", "55")
                 for i in "LH"][:24]

#: plaque « ratios » : trois rapports molaires, donc trois axes continus et aucun axe catégoriel
POSITIONS_RATIOS = [
    (_E["pct_IL"], "2 digits, mol %", [("40", "40"), ("45", "45"), ("50", "50"), ("55", "55")]),
    (_E["pct_HL"], "2 digits, mol %", [("05", "5"), ("10", "10"), ("15", "15")]),
    (_E["pct_PEG"], "2 digits, mol % × 10", [("15", "1.5"), ("25", "2.5")]),
]
CODES_RATIOS = [f"{il}-{hl}-{peg}" for il in ("40", "45", "50", "55")
                for hl in ("05", "10", "15") for peg in ("15", "25")]


# ---------------------------------------------------------------------------------------------------
#  réponse « vraie » des conditions simulées
# ---------------------------------------------------------------------------------------------------
def _verite(valeurs: dict, rng: np.random.Generator) -> tuple[float, float]:
    """TE (log10 AUC normalisée) et toxicité d'une condition, selon une réponse choisie d'avance."""
    pct = float(valeurs.get("pct_IL") or 50.0)
    helper = float(valeurs.get("pct_HL") or 10.0)
    peg = float(valeurs.get("pct_PEG") or 1.5)
    pH = float(valeurs.get("pH") or 4.0)
    mol = float(valeurs.get("molarite") or 25.0)
    espece = str(valeurs.get("espece") or "acetate")
    il = str(valeurs.get("IL") or "SM-102")
    force = float(valeurs.get("x_ionic_strength") or 100.0)

    y = 6.30
    y += 0.55 * np.exp(-((pct - 48.0) / 7.0) ** 2)              # optimum du rapport ionisable
    y += {"SM-102": 0.18, "DLin-MC3-DMA": 0.0, "ALC-0315": -0.12}.get(il, 0.0)
    y += 0.20 if espece == "acetate" else 0.0                    # l'acétate transfecte mieux
    y -= 0.25 * abs(pH - 4.5) / 1.5
    y -= 0.12 * np.log10(max(mol, 1.0) / 25.0)
    y -= 0.0012 * (force - 100.0)
    y += 0.20 * np.exp(-((helper - 10.0) / 4.5) ** 2)           # optimum du helper vers 10 mol %
    y -= 0.35 * max(peg - 1.5, 0.0)                              # trop de PEG freine l'entrée

    tox = 0.05
    tox += 0.04 * (peg - 1.5)
    tox += 0.30 if espece == "citrate" else 0.0
    tox += 0.12 * max(pH - 4.5, 0.0)
    tox += 0.010 * (pct - 48.0)
    tox += 0.0008 * (force - 100.0)
    return float(y + rng.normal(0, 0.10)), float(tox + rng.normal(0, 0.06))


def _cinetiques(contenu: dict, conditions: dict, graine: int) -> tuple[dict, dict]:
    """Grilles GCU et confluence dont la relecture redonne les valeurs tirées."""
    rng = np.random.default_rng(graine)
    verites = {code: _verite(v, rng) for code, v in conditions.items()}
    for code, (y, tox) in (("MRN", (4.70, -0.20)), ("REF", (6.55, 0.02)), ("H2O", (5.85, 0.10))):
        verites[code] = (y, tox)

    gcu = {float(t): np.full((8, 12), np.nan) for t in HEURES}
    conf = {float(t): np.full((8, 12), np.nan) for t in HEURES}
    media = [(i, j) for (i, j), c in contenu.items() if c == "MED"]
    croissance_media = {p: plaque_io.CROISSANCE_MEDIA * (1 + (k - (len(media) - 1) / 2) * 0.04)
                        for k, p in enumerate(media)}

    for (i, j), code in sorted(contenu.items()):
        if not code or code == "VID":
            continue
        conf0 = float(np.clip(rng.normal(14.0, 1.5), 8.0, 20.0))
        if code == "MED":
            cr = croissance_media[(i, j)]
            courbe_conf = conf0 * (1 + (cr - 1) * plaque_io._forme_croissance(HEURES))
            base = float(rng.normal(43000.0, 2500.0))
            courbe_gcu = base * (1 - 0.25 * plaque_io._forme_croissance(HEURES)) \
                - rng.uniform(0, 200, len(HEURES))
        else:
            y, tox = verites.get(code, (6.0, 0.1))
            y_w = y + float(rng.normal(0, 0.09))
            tox_w = tox + float(rng.normal(0, 0.05))
            cr = float(np.clip((1 - tox_w) * plaque_io.CROISSANCE_MEDIA, 1.02, 6.0))
            courbe_gcu, courbe_conf = plaque_io._courbes_puits(
                y_w, cr, conf0, float(rng.normal(3000.0, 300.0)), rng, HEURES)
        for n, t in enumerate(HEURES):
            gcu[float(t)][i, j] = courbe_gcu[n]
            conf[float(t)][i, j] = courbe_conf[n]
    return gcu, conf


def fichier_plaque(chemin: Path, modele: bytes, positions, codes, lignee: str, titre: str,
                   sous_titre: str, base: dict, graine: int) -> tuple[Path, dict]:
    """Classeur de plaque complet : design rempli, codes résolus, cinétiques fabriquées."""
    contenu = _plan(codes)
    wb = openpyxl.load_workbook(io.BytesIO(modele))
    for nom in ("Plate design", "Plate design example"):
        if nom in wb.sheetnames:
            del wb[nom]
    G.ecrire_design(wb.create_sheet("Plate design"), positions, contenu, lignee, titre, sous_titre)

    tampon = io.BytesIO()
    wb.save(tampon)
    lu = M.lire_plaque(tampon.getvalue(), P.BASE, base)
    if lu["erreurs"]:
        raise RuntimeError("design relu avec des erreurs : " + " ; ".join(lu["erreurs"]))

    gcu, conf = _cinetiques(contenu, lu["conditions"], graine)
    wb2 = openpyxl.load_workbook(io.BytesIO(tampon.getvalue()))
    for nom, grilles, metrique in (
            ("GCU", gcu, "Total Green Object Integrated Intensity (GCU x µm²/Image)"),
            ("Confluence", conf, "Phase Object Confluence (%)")):
        del wb2[nom]
        plaque_io._ecrire_blocs(wb2.create_sheet(nom), metrique, lignee, grilles, HEURES)
    # les feuilles recréées se retrouvent à la fin : on rétablit l'ordre de lecture
    ordre = ["Instructions", "GCU", "Confluence", "Plate design"]
    wb2._sheets = ([wb2[n] for n in ordre if n in wb2.sheetnames]
                   + [f for f in wb2._sheets if f.title not in ordre])
    chemin.parent.mkdir(parents=True, exist_ok=True)
    wb2.save(chemin)
    return chemin, lu


def main() -> None:
    SORTIE.mkdir(parents=True, exist_ok=True)
    modeles = ICI / "modeles"
    m1 = (modeles / "01_base_formulation.xlsx").read_bytes()
    m2 = (modeles / "02_incucyte_data_template.xlsx").read_bytes()

    c1 = fichier_01(SORTIE / "exemple_01_base_formulation.xlsx", m1)
    lu1 = M.lire_formulation_base(c1.read_bytes())
    base = lu1["valeurs"]
    print(f"  {c1.name:38s} {c1.stat().st_size // 1024:3d} ko   "
          f"{lu1['n_renseignes']} paramètres, {len(lu1['manquants'])} vide(s), "
          f"{len(lu1['personnalises'])} déclaré(s) par l'utilisateur")

    for nom, positions, codes, lignee, titre, sous_titre, graine in (
        ("exemple_02_plaque_tampon.xlsx", POSITIONS_TAMPON, CODES_TAMPON, "IHH",
         "Plate design — buffer screen (EXAMPLE DATA)",
         "24 buffer conditions, three replicates each. Controls in columns 10 to 12.", 11),
        ("exemple_03_plaque_lipides.xlsx", POSITIONS_LIPIDES, CODES_LIPIDES, "HeLa",
         "Plate design — lipid screen (EXAMPLE DATA)",
         "Ionizable lipid, its molar ratio and the ionic strength are varied. "
         "The buffer comes from the base formulation.", 23),
        ("exemple_04_plaque_ratios.xlsx", POSITIONS_RATIOS, CODES_RATIOS, "MDA-MB-231",
         "Plate design — lipid ratio screen (EXAMPLE DATA)",
         "The three molar ratios are varied: ionizable lipid, helper and PEG-lipid. "
         "Three continuous axes, no categorical one.", 31),
    ):
        c, lu = fichier_plaque(SORTIE / nom, m2, positions, codes, lignee, titre, sous_titre,
                               base, graine)
        axes = ", ".join(p["libelle"] for p in lu["positions"])
        print(f"  {c.name:38s} {c.stat().st_size // 1024:3d} ko   "
              f"{len(lu['conditions'])} conditions · axes : {axes}")

    print("\nCes mesures sont fabriquées : elles ne proviennent d'aucune expérience.")


if __name__ == "__main__":
    main()
