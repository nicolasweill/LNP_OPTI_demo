"""Fabrique les deux modèles Excel proposés au téléchargement par l'application.

Le contenu des classeurs est en **anglais** ; ce script reste commenté en français comme le reste
du projet.

* ``01_base_formulation.xlsx`` — la formulation de base : une seule ligne, qui donne la valeur par
  défaut de chaque paramètre lorsqu'il n'est pas un axe d'optimisation actif. Des colonnes libres
  permettent de déclarer n'importe quel autre paramètre : l'outil n'est pas limité au tampon.
* ``02_incucyte_data_template.xlsx`` — le retour de plaque : les deux feuilles de l'export Incucyte
  (GCU, confluence), la grille 8 × 12 du design de plate avec ses tables de correspondance, et une
  feuille d'exemple entièrement remplie.

Le codage des puits est ``XXX-XXX-XXX`` : une position par paramètre **qui varie**, chaque position
valant 1 à 3 caractères alphanumériques, séparées par des traits d'union. Tout ce qui n'est pas dans
le code vient de la formulation de base. Voir la feuille « Instructions » du fichier 02.

Usage ::

    python generer_modeles.py
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

ICI_ = Path(__file__).resolve().parent
if str(ICI_ / "serveur") not in sys.path:
    sys.path.insert(0, str(ICI_ / "serveur"))

import openpyxl
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

import modeles_io  # noqa: E402
import parametres as P  # noqa: E402

ICI = Path(__file__).resolve().parent
SORTIE = ICI / "modeles"

LIGNES = "ABCDEFGH"
N_COL = 12

# ---------------------------------------------------------------------------------------------------
#  mise en forme
# ---------------------------------------------------------------------------------------------------
TITRE = Font(bold=True, size=13, color="1F3864")
GRAS = Font(bold=True)
ITAL = Font(italic=True, color="7F7F7F")
MONO = Font(name="Consolas", color="1F3864")
ROUGE_F = Font(bold=True, color="C00000")
ENTETE_F = Font(bold=True, color="FFFFFF", size=10)
ENTETE_FOND = PatternFill("solid", fgColor="2A5BD7")
GROUPE_FOND = PatternFill("solid", fgColor="D6E4F7")
LIBRE_FOND = PatternFill("solid", fgColor="E2EFD9")
SAISIE_FOND = PatternFill("solid", fgColor="F2F7FF")
CODE_FOND = PatternFill("solid", fgColor="EAF4EA")
CTRL_FOND = PatternFill("solid", fgColor="EDEDED")
#: style « valeur manquante » (le rouge standard d'Excel)
MANQUANT_FOND = PatternFill("solid", fgColor="FFC7CE")
MANQUANT_F = Font(color="9C0006", bold=True)

CENTRE = Alignment(horizontal="center", vertical="center")
CENTRE_RC = Alignment(horizontal="center", vertical="center", wrap_text=True)
GAUCHE_RC = Alignment(horizontal="left", vertical="top", wrap_text=True)
FIN = Side(style="thin", color="B4C6E7")
CADRE = Border(left=FIN, right=FIN, top=FIN, bottom=FIN)


def _bloc(ws, r: int, texte: str, style: str = "", col: int = 1, fin: int = 20):
    """Ligne de texte fusionnée sur toute la largeur, sans renvoi à la ligne.

    Un paragraphe laissé dans une colonne étroite avec renvoi automatique devient une colonne de
    mots illisible : on fusionne et on laisse la phrase sur une seule ligne.
    """
    c = ws.cell(row=r, column=col, value=texte)
    if fin > col:
        ws.merge_cells(start_row=r, start_column=col, end_row=r, end_column=fin)
    c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=False)
    police = {"t": TITRE, "g": GRAS, "p": ITAL, "c": MONO, "r": ROUGE_F}.get(style)
    if police is not None:
        c.font = police
    return c


def feuille_texte(ws, titre: str, lignes: list, fin: int = 20) -> None:
    _bloc(ws, 1, titre, "t", fin=fin)
    r = 3
    for texte, style in lignes:
        _bloc(ws, r, texte, style, fin=fin)
        r += 1
    ws.column_dimensions["A"].width = 16
    for j in range(2, fin + 1):
        ws.column_dimensions[get_column_letter(j)].width = 9
    ws.sheet_view.showGridLines = False


def en_tetes(ws, ligne: int, entetes: list[str], largeurs: list[int], hauteur: int = 44) -> None:
    for j, (nom, w) in enumerate(zip(entetes, largeurs), start=1):
        c = ws.cell(row=ligne, column=j, value=nom)
        c.font, c.fill, c.alignment, c.border = ENTETE_F, ENTETE_FOND, CENTRE_RC, CADRE
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.row_dimensions[ligne].height = hauteur


# ===================================================================================================
#  FICHIER 01 — formulation de base
# ===================================================================================================
def _largeur(entete: str) -> int:
    """Largeur de colonne : la plus longue ligne de l'en-tête, avec un minimum lisible."""
    return max(11, min(22, max(len(l) for l in entete.split("\n")) + 2))


#: Les colonnes viennent du registre : le modèle écrit ici et le lecteur de ``modeles_io``
#: parlent donc forcément des mêmes en-têtes.
COLONNES = [(p.entete_modele, p.nom, P.GROUPES_EN[p.groupe], _largeur(p.entete_modele),
             list(p.choix) or None)
            for p in P.PARAMETRES]

#: colonnes libres : l'utilisateur écrit lui-même le nom du paramètre et son unité dans l'en-tête
N_COLONNES_LIBRES = 8
LIBRE_PLACEHOLDER = "Your parameter\n(unit)"

#: formulation de Moderna Spikevax (mRNA-1273) ; seuls les champs publiés sont remplis
SPIKEVAX = dict(P.SPIKEVAX["valeurs"])
REMARQUE_SPIKEVAX = P.SPIKEVAX["remarque"]


def fichier_01(chemin: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Base formulation"

    # ---- titre et consignes
    _bloc(ws, 1, "Base formulation — please fill in every cell", "t", fin=20)
    _bloc(ws, 2, "These are the default values used for every parameter that is NOT an active "
                 "optimisation axis. A red cell means the value is still missing.", fin=20)

    n_fixes = len(COLONNES)
    n_total = n_fixes + N_COLONNES_LIBRES + 1          # + Notes

    # ---- bandeau de groupes
    groupes = [g for _, _, g, _, _ in COLONNES] + ["Other parameters"] * N_COLONNES_LIBRES + [""]
    j = 1
    while j <= len(groupes):
        g = groupes[j - 1]
        k = j
        while k < len(groupes) and groupes[k] == g:
            k += 1
        if g:
            ws.merge_cells(start_row=4, start_column=j, end_row=4, end_column=k)
            c = ws.cell(row=4, column=j, value=g)
            c.font, c.alignment, c.border = GRAS, CENTRE, CADRE
            c.fill = LIBRE_FOND if g == "Other parameters" else GROUPE_FOND
        j = k + 1

    # ---- en-têtes
    entetes = [e for e, _, _, _, _ in COLONNES] + [LIBRE_PLACEHOLDER] * N_COLONNES_LIBRES + ["Notes"]
    largeurs = [w for _, _, _, w, _ in COLONNES] + [17] * N_COLONNES_LIBRES + [60]
    en_tetes(ws, 5, entetes, largeurs)
    for j in range(n_fixes + 1, n_fixes + N_COLONNES_LIBRES + 1):
        c = ws.cell(row=5, column=j)
        c.fill = PatternFill("solid", fgColor="548235")       # vert : à renommer par l'utilisateur
    ws.cell(row=5, column=n_fixes + 1).comment = Comment(
        "Add any other experimental parameter here.\n\n"
        "Overwrite this header with the parameter name and its unit, for example "
        "\"Ionic strength (mM)\" or \"Incubation temperature (°C)\", then type its default value "
        "in the row below.\n\n"
        "The tool is not restricted to buffer parameters: anything you declare here can become an "
        "optimisation axis once your plates make it vary.", "LNP application", 340, 190)

    # ---- la ligne de valeurs
    r = 6
    for j, (_, cle, _, _, _) in enumerate(COLONNES, start=1):
        c = ws.cell(row=r, column=j, value=SPIKEVAX.get(cle))
        c.border, c.fill, c.alignment = CADRE, SAISIE_FOND, CENTRE
    for j in range(n_fixes + 1, n_fixes + N_COLONNES_LIBRES + 1):
        c = ws.cell(row=r, column=j)
        c.border, c.fill, c.alignment = CADRE, LIBRE_FOND, CENTRE
    c = ws.cell(row=r, column=n_total, value=REMARQUE_SPIKEVAX)
    c.border, c.fill, c.alignment = CADRE, SAISIE_FOND, GAUCHE_RC
    ws.row_dimensions[r].height = 62

    # ---- rouge quand la valeur manque (mais seulement si la colonne porte un nom)
    derniere = get_column_letter(n_fixes + N_COLONNES_LIBRES)
    # une colonne libre encore au nom de départ n'est pas « à remplir » : on la laisse tranquille.
    # Le test porte sur le préfixe, car l'en-tête contient un retour à la ligne.
    prefixe = LIBRE_PLACEHOLDER.split("\n")[0]
    ws.conditional_formatting.add(
        f"A{r}:{derniere}{r}",
        FormulaRule(formula=[f'AND(A$5<>"",LEFT(A$5,{len(prefixe)})<>"{prefixe}",ISBLANK(A{r}))'],
                    fill=MANQUANT_FOND, font=MANQUANT_F, stopIfTrue=False))

    # ---- listes déroulantes
    wv = wb.create_sheet("Allowed values")
    col = 1
    for entete, cle, _, _, choix in COLONNES:
        if not choix:
            continue
        c = wv.cell(row=2, column=col, value=entete.replace("\n", " "))
        c.font, c.fill, c.alignment, c.border = ENTETE_F, ENTETE_FOND, CENTRE_RC, CADRE
        for i, v in enumerate(choix, start=3):
            wv.cell(row=i, column=col, value=v).border = CADRE
        wv.column_dimensions[get_column_letter(col)].width = 24
        lettre = get_column_letter(col)
        plage = f"'Allowed values'!${lettre}$3:${lettre}${2 + len(choix) + 10}"
        j = [k for k, (_, cl, _, _, _) in enumerate(COLONNES, start=1) if cl == cle][0]
        dv = DataValidation(type="list", formula1=plage, allow_blank=True, showDropDown=False)
        dv.errorStyle, dv.errorTitle = "warning", "Unexpected value"
        dv.error = "Not in the list. You can add it on the 'Allowed values' sheet."
        ws.add_data_validation(dv)
        dv.add(f"{get_column_letter(j)}{r}")
        col += 1
    _bloc(wv, 1, "Values offered by the drop-down menus — add your own, the menus will follow", "g", fin=6)
    wv.sheet_view.showGridLines = False

    # ---- notes de bas de feuille
    r2 = r + 3
    for texte, style in (
        ("How to use this sheet", "g"),
        ("One row only: this is the base formulation, not a list of conditions.", ""),
        ("The conditions that differ from it are described by the well codes of the plate-design file.", ""),
        ("Every header carries its unit. Leave nothing empty: a red cell is a value the application will not know.", ""),
        ("", ""),
        ("Adding your own parameters", "g"),
        ("The green block is yours. Overwrite a header with the parameter name and its unit,", ""),
        ("then give its default value underneath.", ""),
        ("Examples: \"Ionic strength (mM)\", \"Incubation temperature (°C)\", \"mRNA construct\", \"Sonication time (s)\".", ""),
        ("The tool is not restricted to buffer parameters.", ""),
        ("Anything declared here can become an optimisation axis as soon as your plates give it two different values.", ""),
        ("A parameter that never varies carries no information the model could learn from.", ""),
        ("", ""),
        ("About the pre-filled row", "g"),
        ("It is Moderna Spikevax (mRNA-1273).", ""),
        ("The four lipids and the 50 : 10 : 38.5 : 1.5 molar ratios come from the FDA and EMA dossiers.", ""),
        ("N/P = 6 comes from review tables only, with no primary source.", ""),
        ("The buffer cells are deliberately empty, and that is why they show up in red.", ""),
        ("The pH 7.5 published for Spikevax is that of the FINAL drug product buffer", ""),
        ("(20 mM tromethamine/Tris + acetate, 87 g/L sucrose).", ""),
        ("This sheet asks for the FORMULATION buffer — the acidic aqueous phase used before mixing —", ""),
        ("which Moderna does not publish. The same goes for the mixer, the TFR and the FRR.", ""),
        ("Replace this row with your own reference formulation if it differs.", "p"),
        ("", ""),
        (f"Template generated on {dt.date.today():%Y-%m-%d} by the Bayesian active learning application.", "p"),
    ):
        _bloc(ws, r2, texte, style, fin=20)
        r2 += 1

    ws.freeze_panes = "A6"
    ws.sheet_view.showGridLines = False
    SORTIE.mkdir(parents=True, exist_ok=True)
    wb.save(chemin)
    return chemin


# ===================================================================================================
#  FICHIER 02 — données Incucyte et design de plate
# ===================================================================================================
#: Les codes viennent de ``modeles_io.CONTROLES`` : c'est la liste que le lecteur reconnaît.
_ROLE_CONTROLE = {
    "MED": ("Medium only, no particles. MANDATORY: gives the reference growth that defines "
            "toxicity.", "3 wells minimum"),
    "MRN": ("Naked mRNA, no particles: expression floor.", "3 wells recommended"),
    "REF": ("The best condition known so far, repeated on every plate: measures the plate and "
            "batch effect.", "3 to 6 wells"),
    "H2O": ("Particles formulated without buffer.", "optional"),
    "VID": ("Well not seeded, or deliberately left empty.", "optional"),}
_NOM_EN = {"MED": "Media", "MRN": "Free mRNA", "REF": "Reference LNP (bridge)",
           "H2O": "LNP in water", "VID": "Empty well"}
CONTROLES = [(code, _NOM_EN.get(code, nom), *_ROLE_CONTROLE.get(code, ("", "")))
             for code, nom in modeles_io.CONTROLES.items()]

HEURES_EXEMPLE = [0.0, 2.0, 4.0]
N_LIGNES_CODES = 12


def _feuille_incucyte(ws, metrique: str, heures: list[float]) -> None:
    """Squelette d'un export Incucyte : en-tête, puis un bloc par pas de temps."""
    for r, v in enumerate(("Vessel Name: <plate name>", f"Metric: {metrique}",
                           "Cell Type: <cell line>", "Passage: 0", "Notes: ",
                           "Analysis: <analysis name>"), start=1):
        ws.cell(row=r, column=1, value=v).font = ITAL

    debut = dt.datetime(2026, 1, 1, 9, 0)
    r = 8
    for t in heures:
        ws.cell(row=r, column=1, value="Time Stamp:").font = GRAS
        ws.cell(row=r, column=2, value=debut + dt.timedelta(hours=t))
        ws.cell(row=r, column=3, value="Elapsed:")
        ws.cell(row=r, column=4, value=t)
        ws.cell(row=r, column=5, value="hours")
        for j in range(1, N_COL + 1):
            c = ws.cell(row=r + 2, column=j + 1, value=j)
            c.font, c.fill, c.alignment, c.border = ENTETE_F, ENTETE_FOND, CENTRE, CADRE
        for i, lettre in enumerate(LIGNES):
            c = ws.cell(row=r + 3 + i, column=1, value=lettre)
            c.font, c.fill, c.alignment, c.border = GRAS, GROUPE_FOND, CENTRE, CADRE
            for j in range(1, N_COL + 1):
                cc = ws.cell(row=r + 3 + i, column=j + 1)
                cc.border, cc.fill, cc.alignment = CADRE, SAISIE_FOND, CENTRE
        r += 12
    _bloc(ws, r, "↑ Paste your full Incucyte export here, one block per time point. "
                 "The example rows above can be deleted.", "r", fin=13)
    ws.column_dimensions["A"].width = 13
    for j in range(2, N_COL + 2):
        ws.column_dimensions[get_column_letter(j)].width = 12
    ws.sheet_view.showGridLines = False


def _fusion(ws, r: int, c1: int, c2: int, valeur=None, *, police=None, fond=None,
            alignement=None, bordure=True):
    """Cellule fusionnée de c1 à c2, bordée sur toute sa longueur."""
    if c2 > c1:
        ws.merge_cells(start_row=r, start_column=c1, end_row=r, end_column=c2)
    for c in range(c1, c2 + 1):
        cc = ws.cell(row=r, column=c)
        if bordure:
            cc.border = CADRE
        if fond is not None:
            cc.fill = fond
    cc = ws.cell(row=r, column=c1, value=valeur)
    if police is not None:
        cc.font = police
    cc.alignment = alignement or CENTRE
    return cc


def _grille(ws, ligne_tete: int, contenu: dict | None = None, fond=SAISIE_FOND) -> None:
    """Grille 8 × 12 des puits, vide ou remplie depuis {(i, j) -> code}."""
    for j in range(1, N_COL + 1):
        c = ws.cell(row=ligne_tete, column=j + 1, value=j)
        c.font, c.fill, c.alignment, c.border = ENTETE_F, ENTETE_FOND, CENTRE, CADRE
    for i, lettre in enumerate(LIGNES):
        c = ws.cell(row=ligne_tete + 1 + i, column=1, value=lettre)
        c.font, c.fill, c.alignment, c.border = GRAS, GROUPE_FOND, CENTRE, CADRE
        for j in range(1, N_COL + 1):
            v = (contenu or {}).get((i, j - 1))
            cc = ws.cell(row=ligne_tete + 1 + i, column=j + 1, value=v)
            cc.border, cc.alignment = CADRE, CENTRE
            cc.fill = CTRL_FOND if (v and "-" not in v) else fond
            if v:
                cc.font = Font(size=9)
        ws.row_dimensions[ligne_tete + 1 + i].height = 20
    # largeurs communes à la grille ET aux tables de codes placées dessous : une seule trame
    ws.column_dimensions["A"].width = 6
    for j in range(2, N_COL + 6):
        ws.column_dimensions[get_column_letter(j)].width = 11


#: une position du code occupe 4 colonnes : le code, le nom sur deux colonnes, le séparateur
LARGEUR_POSITION = 4
COL_DEPART = 2                              # la colonne A reste celle des étiquettes de rangée


def _tables_codes(ws, ligne: int, positions: list[tuple[str, str, list]]) -> int:
    """Tables de correspondance, une par position du code, séparées par des « - »."""
    _bloc(ws, ligne, "Condition codes — correspondence tables", "g", fin=13)
    _bloc(ws, ligne + 1, "One position per parameter that VARIES on this plate. "
                         "Everything else comes from the base formulation file.", "p", fin=13)

    n_lignes = max([N_LIGNES_CODES] + [len(v) for _, _, v in positions])
    for k, (nom, unite, valeurs) in enumerate(positions):
        base = COL_DEPART + k * LARGEUR_POSITION
        _fusion(ws, ligne + 3, base, base + 2, f"Position {k + 1} — {unite}",
                police=GRAS, alignement=Alignment(horizontal="left"), bordure=False)
        if k < len(positions) - 1:          # séparateur entre deux positions du code
            _fusion(ws, ligne + 4, base + 3, base + 3, "-", police=GRAS, bordure=False)
        _fusion(ws, ligne + 4, base, base, "Code", police=ENTETE_F, fond=ENTETE_FOND)
        _fusion(ws, ligne + 4, base + 1, base + 2, nom, police=ENTETE_F, fond=ENTETE_FOND)
        for i in range(n_lignes):
            code, sens = valeurs[i] if i < len(valeurs) else ("", "")
            _fusion(ws, ligne + 5 + i, base, base, code or None, police=GRAS, fond=CODE_FOND)
            _fusion(ws, ligne + 5 + i, base + 1, base + 2, sens or None, fond=SAISIE_FOND)
    return ligne + 5 + n_lignes


def _table_controles(ws, ligne: int) -> int:
    """Table des contrôles, sur la même trame de colonnes que la grille (A à M)."""
    _bloc(ws, ligne, "Controls — reserved codes", "g", fin=13)
    colonnes = [(2, 2, "Code"), (3, 4, "Control"), (5, 11, "What it is for"),
                (12, 13, "How many wells")]
    for c1, c2, nom in colonnes:
        _fusion(ws, ligne + 2, c1, c2, nom, police=ENTETE_F, fond=ENTETE_FOND)
    for i, (code, nom, role, combien) in enumerate(CONTROLES):
        r = ligne + 3 + i
        _fusion(ws, r, 2, 2, code, police=GRAS, fond=CODE_FOND)
        _fusion(ws, r, 3, 4, nom, alignement=Alignment(horizontal="left", vertical="center"))
        _fusion(ws, r, 5, 11, role, alignement=Alignment(horizontal="left", vertical="center"))
        _fusion(ws, r, 12, 13, combien, alignement=Alignment(horizontal="left", vertical="center"))
    r = ligne + 4 + len(CONTROLES)
    _bloc(ws, r, "A control code carries no hyphen: that is how the application tells it apart "
                 "from a condition code.", "r", fin=13)
    _bloc(ws, r + 1, "MED is mandatory — without it toxicity cannot be computed.", "r", fin=13)
    return r + 2


#: positions de l'exemple : ce que faisait l'étape 01.1 (espèce, pH, molarité du tampon).
#: Les noms sont pris dans le registre, pour que le lecteur retrouve les bons paramètres.
_E = {p.nom: p.entete_modele.replace("\n", " ") for p in P.PARAMETRES}
POSITIONS_EXEMPLE = [
    (_E["espece"], "1 letter", [("A", "acetate"), ("C", "citrate"), ("P", "phosphate"),
                                ("T", "Tris-HCl"), ("W", "H2O")]),
    (_E["pH"], "2 digits, pH × 10", [("30", "3.0"), ("40", "4.0"), ("50", "5.0"),
                                     ("60", "6.0"), ("45", "4.5"), ("55", "5.5")]),
    (_E["molarite"], "1 letter", [("A", "25"), ("B", "50"), ("C", "75"), ("D", "100")]),
]
POSITIONS_VIDES = [("[parameter name]", "[unit]", []) for _ in range(4)]


def _plaque_exemple() -> dict:
    """Plan de l'étape 01.1 transcrit dans le nouveau codage : 24 conditions × 3 réplicats."""
    hauts = [("A", "40"), ("C", "30"), ("C", "50")]      # rangées A-D
    bas = [("A", "50"), ("C", "40"), ("C", "60")]        # rangées E-H
    controles = [["REF"] * 3, ["MED"] * 3, ["MRN"] * 3, ["H2O"] * 3,
                 ["REF"] * 3, ["MED"] * 3, ["MRN"] * 3, ["VID"] * 3]
    contenu = {}
    for i in range(8):
        blocs = hauts if i < 4 else bas
        molarite = "ABCD"[i % 4]
        for b, (espece, ph) in enumerate(blocs):
            for k in range(3):
                contenu[(i, b * 3 + k)] = f"{espece}-{ph}-{molarite}"
        for k in range(3):
            contenu[(i, 9 + k)] = controles[i][k]
    return contenu


def ecrire_design(ws, positions=None, contenu=None, lignee: str = "", titre: str = "",
                  sous_titre: str = "", exemple: bool | None = None) -> None:
    """Feuille de design de plate : grille 8 × 12, tables de codes, contrôles et mode d'emploi.

    Sans ``positions`` ni ``contenu``, la feuille est vierge, prête à remplir. Avec, c'est un
    exemple travaillé. Les générateurs d'exemples réutilisent cette fonction : il n'y a donc qu'une
    seule mise en page de design de plate dans tout le projet.
    """
    if exemple is None:
        exemple = contenu is not None
    _bloc(ws, 1, titre or ("Plate design — worked example" if exemple
                           else "Plate design — 8 rows × 12 columns"), "t", fin=13)
    _bloc(ws, 2, sous_titre or ("Write in each well the condition code (tables below) or a "
                                "reserved control code."), fin=13)
    _bloc(ws, 3, "Cell line:", "g", fin=1)
    c = ws.cell(row=3, column=2, value=lignee or None)
    c.fill, c.border, c.alignment = SAISIE_FOND, CADRE, CENTRE
    if not lignee:
        _bloc(ws, 3, "← to be filled in", "p", col=3, fin=8)

    _grille(ws, 5, contenu)

    positions = positions if positions is not None else POSITIONS_VIDES
    r = _tables_codes(ws, 15, positions) + 2
    r = _table_controles(ws, r) + 1
    for texte, style in (
        ("How a well code is read", "g"),
        ("A code is written XXX-XXX-XXX: one position per parameter that varies on this plate.", ""),
        ("Each position is 1 to 3 letters or digits, separated by hyphens. Codes are not case-sensitive.", ""),
        ("Example: A-40-A  =  acetate · pH 4.0 · 25 mM." if exemple else
         "Example: A-40-A  =  position 1 code A · position 2 code 40 · position 3 code A.", "c"),
        ("Positions are read left to right, in the order of the tables above.", ""),
        ("That order is the same for the whole plate.", ""),
        ("Everything the code does NOT mention comes from the base formulation file.", ""),
        ("That is what keeps codes short: you only encode what you are varying.", ""),
        ("A trailing position may be dropped; it then takes the base value.", ""),
        ("To skip a position in the middle, leave it empty between two hyphens: A--A.", ""),
        ("Every code used in the grid must appear in the tables above.", ""),
        ("", ""),
        ("Continuous parameters", "g"),
        ("A table lists the levels you actually use, not every possible value.", ""),
        ("When the application proposes a new value — say pH 4.37 — it adds a new code row for it.", ""),
    ):
        _bloc(ws, r, texte, style, fin=13)
        r += 1
    ws.sheet_view.showGridLines = False


def fichier_02(chemin: Path) -> Path:
    wb = openpyxl.Workbook()
    feuille_texte(wb.active, "Incucyte results and plate design", [
        ("What this file is for", "g"),
        ("It carries everything about one measured plate: the two Incucyte grids, "
         "and the map that says what each well contains.", ""),
        ("The application reads it to compute the transfection efficiency and the toxicity "
         "of every condition, then refits the model.", ""),
        ("", ""),
        ("The sheets", "g"),
        ("GCU                   paste the Incucyte export 'Total Green Object Integrated Intensity'.", ""),
        ("Confluence            paste the export 'Phase Object Confluence (%)'.", ""),
        ("Plate design          the 8 × 12 grid, plus the correspondence tables and the controls.", ""),
        ("Plate design example  the same sheet, filled in, to copy from.", ""),
        ("", ""),
        ("Format of the two measurement sheets", "g"),
        ("The raw Incucyte format, repeated for every time point:", ""),
        ("        Time Stamp: | <date> | Elapsed: | <hours> | hours", "c"),
        ("        (blank line)", "c"),
        ("        (blank)     | 1 | 2 | … | 12", "c"),
        ("        A | value | value | …   (then B to H)", "c"),
        ("Nothing to adjust: paste your export straight over the example.", ""),
        ("Rows are read by position, not by the letter shown — real exports sometimes carry "
         "typos in the row labels.", "p"),
        ("", ""),
        ("Well codes", "g"),
        ("XXX-XXX-XXX: one position per parameter that varies on this plate,", ""),
        ("each position 1 to 3 letters or digits, separated by hyphens.", ""),
        ("Everything the code does not mention comes from the base formulation file.", ""),
        ("That is what keeps codes short, and what makes the same template work for lipids,", ""),
        ("process settings or anything else — not just buffers.", ""),
        ("Control codes carry no hyphen. That is how the application tells a control from a condition.", ""),
        ("", ""),
        ("Two rules", "g"),
        ("1. At least three MED (Media) wells.", ""),
        ("   Toxicity is defined as 1 − growth / growth of the Media wells: without them it cannot "
         "be computed.", ""),
        ("2. Every code written in the grid must exist, in the correspondence tables or in the "
         "controls list.", ""),
        ("   An unknown code is treated as a control and stays out of the model.", ""),
        ("", ""),
        (f"Template generated on {dt.date.today():%Y-%m-%d} by the Bayesian active learning application.", "p"),
    ])
    wb.active.title = "Instructions"

    _feuille_incucyte(wb.create_sheet("GCU"),
                      "Total Green Object Integrated Intensity (GCU x µm²/Image)", HEURES_EXEMPLE)
    _feuille_incucyte(wb.create_sheet("Confluence"), "Phase Object Confluence (%)", HEURES_EXEMPLE)
    ecrire_design(wb.create_sheet("Plate design"))
    ecrire_design(wb.create_sheet("Plate design example"), POSITIONS_EXEMPLE, _plaque_exemple(),
                  lignee="IHH", titre="Plate design — worked example",
                  sous_titre="The 24 buffer conditions of step 01.1, three replicates each. "
                             "Controls fill columns 10 to 12.")

    SORTIE.mkdir(parents=True, exist_ok=True)
    wb.save(chemin)
    return chemin


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Génère les deux modèles Excel de l'application")
    ap.add_argument("--dossier", default=None,
                    help="dossier de sortie (par défaut : modeles/)")
    dossier = Path(ap.parse_args().dossier or SORTIE)
    dossier.mkdir(parents=True, exist_ok=True)
    for nom, fabrique in (("01_base_formulation.xlsx", fichier_01),
                          ("02_incucyte_data_template.xlsx", fichier_02)):
        chemin = dossier / nom
        try:
            c = fabrique(chemin)
        except PermissionError:
            print(f"  {nom:38s} IGNORÉ — le fichier est ouvert dans Excel, fermez-le puis relancez")
            continue
        print(f"  {c.name:38s} {c.stat().st_size // 1024:4d} ko   {c}")


if __name__ == "__main__":
    main()
