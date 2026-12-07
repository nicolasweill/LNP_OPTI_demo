"""Export Excel du bilan d'une plaque (étape 05).

Un classeur lisible hors de l'application : résumé, contrôle qualité, prédit contre mesuré,
apport de la plaque. Construit uniquement à partir du bilan enregistré (``bilans.json``) : aucun
modèle n'est ré-ajusté, l'export est donc instantané et reste possible après un redémarrage.
"""
from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ENTETE = PatternFill("solid", fgColor="1F2A55")
SURPRISE = PatternFill("solid", fgColor="FFE9B8")
NIVEAUX = {"ok": ("OK", "D5F0DC"), "attention": ("Warning", "FFE9B8"), "probleme": ("Problem", "F8CFCF")}
VERDICT = {"ok": "Reliable plate", "attention": "Plate to interpret with caution", "probleme": "Doubtful plate"}
INDICATEURS = {
    "media_cv": "Media growth CV", "z_prime": "Assay window (Z')", "pont_derive": "Bridge drift (log10)",
    "replicats": "Replicate noise (SD, log10)", "effet_bord": "Edge effect (edge - interior, log10)",
    "semis": "Suspect seeding (share of wells)",
}
ROLES = {"exploit": "Exploitation", "explore": "Exploration", "ref": "Reference", "repro": "Batch re-production",
         "hors_proposition": "Off-proposal"}


def _v(x):
    """Valeur de cellule : None et NaN deviennent des cellules vides."""
    if x is None:
        return None
    try:
        if x != x:
            return None
    except Exception:
        pass
    return x


def _tableau(ws, ligne: int, entetes: list[str], lignes: list[list], formats: dict | None = None) -> int:
    for j, h in enumerate(entetes, 1):
        c = ws.cell(ligne, j, h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = ENTETE
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for i, r in enumerate(lignes, ligne + 1):
        for j, x in enumerate(r, 1):
            c = ws.cell(i, j, _v(x))
            if formats and j in formats and isinstance(c.value, (int, float)):
                c.number_format = formats[j]
    return ligne + 1 + len(lignes)


def _titre(ws, ligne: int, texte: str) -> int:
    ws.cell(ligne, 1, texte).font = Font(bold=True, size=12)
    return ligne + 1


def _largeurs(ws, largeurs: list[int]) -> None:
    for j, w in enumerate(largeurs, 1):
        ws.column_dimensions[get_column_letter(j)].width = w


def _resume(wb: Workbook, b: dict) -> None:
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = "Plate report"
    ws["A1"].font = Font(bold=True, size=14)
    qc, pro, ap = b.get("qc") or {}, b.get("prospectif") or {}, b.get("apport") or {}
    niveau = qc.get("niveau")
    infos = [
        ("Batch", b.get("lot")), ("Cell line", b.get("lignee")), ("Date", (b.get("date") or "")[:19].replace("T", " ")),
        ("Source file", b.get("fichier")), ("Conditions measured", b.get("n_conditions")),
        ("Wells read", qc.get("n_puits")), ("Efficacy metric", b.get("metrique")),
        ("Toxicity threshold", b.get("seuil_tox")), ("Batch noise (SD)", b.get("sd_lot")),
        ("QC verdict", VERDICT.get(niveau, "Not assessed")),
        ("Proposed conditions found in plate",
         f"{pro.get('n_appariees')} / {pro.get('n_proposees')}" if pro.get("disponible") else "n/a"),
    ]
    for i, (k, v) in enumerate(infos, 3):
        ws.cell(i, 1, k).font = Font(bold=True)
        ws.cell(i, 2, _v(v))
    if niveau in NIVEAUX:
        ws.cell(12, 2).fill = PatternFill("solid", fgColor=NIVEAUX[niveau][1])
    r = 3 + len(infos) + 1
    if qc.get("avertissements"):
        r = _titre(ws, r, "Import warnings")
        for a in qc["avertissements"]:
            ws.cell(r, 1, a)
            r += 1
    if ap.get("disponible"):
        r = _titre(ws, r + 1, "Best predicted efficacy")
        ws.cell(r, 1, "Before the plate")
        ws.cell(r, 2, _v(ap["meilleur_te"]["avant"])).number_format = "0.00"
        ws.cell(r + 1, 1, "After the plate")
        ws.cell(r + 1, 2, _v(ap["meilleur_te"]["apres"])).number_format = "0.00"
    _largeurs(ws, [38, 40])


def _qc(wb: Workbook, b: dict) -> None:
    ws = wb.create_sheet("Quality control")
    qc = b.get("qc") or {}
    r = _titre(ws, 1, "Indicators")
    lignes = [[INDICATEURS.get(i["id"], i["id"]), i.get("valeur"), NIVEAUX.get(i.get("niveau"), ("n/a",))[0], i.get("detail")]
              for i in qc.get("indicateurs") or []]
    fin = _tableau(ws, r, ["Indicator", "Value", "Status", "Detail"], lignes, {2: "0.000"})
    for k, i in enumerate(qc.get("indicateurs") or []):
        if i.get("niveau") in NIVEAUX:
            ws.cell(r + 1 + k, 3).fill = PatternFill("solid", fgColor=NIVEAUX[i["niveau"]][1])
    if qc.get("controles"):
        r = _titre(ws, fin + 1, "Plate controls")
        _tableau(ws, r, ["Control", "Wells", "Mean efficacy (log10)", "SD", "Growth", "Growth CV", "Toxicity"],
                 [[c.get("controle"), c.get("n"), c.get("y_moyen"), c.get("y_sd"), c.get("croissance"),
                   c.get("croissance_cv"), c.get("tox")] for c in qc["controles"]],
                 {3: "0.00", 4: "0.00", 5: "0.00", 6: "0.0%", 7: "0.00"})
    _largeurs(ws, [42, 14, 22, 12, 12, 12, 12])


def _predit(wb: Workbook, b: dict) -> None:
    pro = b.get("prospectif") or {}
    ws = wb.create_sheet("Predicted vs measured")
    if not pro.get("disponible"):
        ws["A1"] = "No proposed plate was recorded for this project: no prospective comparison."
        return
    r = _titre(ws, 1, "Overall")
    g = pro.get("globale") or {}
    lignes = [[nom, d.get("n"), d.get("mae"), d.get("biais"), d.get("couverture"), d.get("z_abs"), d.get("rho"), d.get("q2")]
              for nom, d in (("Transfection efficacy", g.get("TE") or {}), ("Toxicity", g.get("tox") or {}))]
    r = _tableau(ws, r, ["Quantity", "n", "MAE", "Bias", "90 % coverage", "Mean |z|", "Spearman rho", "Prospective Q2"],
                 lignes, {3: "0.000", 4: "0.000", 5: "0.0%", 6: "0.00", 7: "0.00", 8: "0.00"})
    r = _titre(ws, r + 1, "By role")
    r = _tableau(ws, r, ["Role", "n", "MAE (TE)", "Mean |z|", "Mean predicted TE", "Mean measured TE", "Best measured TE"],
                 [[ROLES.get(x["role"], x["role"]), x["n"], x["mae"], x["z_abs"], x["mu_moyen"], x["y_moyen"], x["y_max"]]
                  for x in pro.get("par_role") or []], {3: "0.000", 4: "0.00", 5: "0.00", 6: "0.00", 7: "0.00"})
    r = _titre(ws, r + 1, "Conditions (most surprising first; highlighted when |z| > 2)")
    conds = sorted(pro.get("conditions") or [],
                   key=lambda c: -max(abs(c.get("z") or 0), abs(c.get("z_tox") or 0)))
    debut = r
    _tableau(ws, r, ["Id", "Role", "Condition", "Predicted TE", "Predicted SD", "Measured TE", "z",
                     "Predicted toxicity", "Measured toxicity", "z (tox)", "Wells"],
             [[c.get("id"), ROLES.get(c.get("role"), c.get("role")), c.get("resume"), c.get("mu"), c.get("sd"),
               c.get("y"), c.get("z"), c.get("mu_tox"), c.get("tox"), c.get("z_tox"), c.get("n_puits")] for c in conds],
             {4: "0.00", 5: "0.00", 6: "0.00", 7: "+0.0;-0.0;0.0", 8: "0.00", 9: "0.00", 10: "+0.0;-0.0;0.0"})
    for k, c in enumerate(conds):
        if abs(c.get("z") or 0) > 2 or abs(c.get("z_tox") or 0) > 2:
            for j in range(1, 12):
                ws.cell(debut + 1 + k, j).fill = SURPRISE
    if pro.get("non_mesurees"):
        r = debut + len(conds) + 2
        r = _titre(ws, r, "Proposed but not measured")
        _tableau(ws, r, ["Id", "Role"], [[x["id"], ROLES.get(x["role"], x["role"])] for x in pro["non_mesurees"]])
    _largeurs(ws, [24, 18, 44, 13, 13, 13, 10, 16, 16, 10, 8])
    ws.freeze_panes = None


def _apport(wb: Workbook, b: dict) -> None:
    ap = b.get("apport") or {}
    ws = wb.create_sheet("Plate contribution")
    if not ap.get("disponible"):
        ws["A1"] = "No contribution computed (no model fitted before this plate, or another cell line)."
        return
    mt, mm, inc, q2, mae = ap["meilleur_te"], ap["meilleur_mesure"], ap["incertitude"], ap["q2"], ap["mae"]
    lignes = [
        ["Best predicted TE", mt["avant"], mt["apres"], mt.get("gain"), mt.get("condition")],
        ["Best measured TE (feasible)", mm.get("avant"), mm.get("nouveau"), mm.get("gain"),
         f"{mm.get('n_battent')} / {mm.get('n_faisables')} feasible conditions do better"],
        ["LOO Q2, TE", (q2.get("TE") or {}).get("avant"), (q2.get("TE") or {}).get("apres"), None, None],
        ["LOO Q2, toxicity", (q2.get("tox") or {}).get("avant"), (q2.get("tox") or {}).get("apres"), None, None],
        ["LOO MAE, TE (lower = better)", (mae.get("TE") or {}).get("avant"), (mae.get("TE") or {}).get("apres"), None, None],
        ["Mean TE uncertainty (lower = better)", inc["te"]["avant"], inc["te"]["apres"], None,
         f"reduction {inc['te']['reduction']:.0%}" if inc["te"].get("reduction") is not None else None],
        ["Mean toxicity uncertainty (lower = better)", inc["tox"]["avant"], inc["tox"]["apres"], None,
         f"reduction {inc['tox']['reduction']:.0%}" if inc["tox"].get("reduction") is not None else None],
        ["Conditions in the model", ap["n_conditions"]["avant"], ap["n_conditions"]["apres"], None, None],
    ]
    if ap.get("pente"):
        lignes.append(["Global model slope (trust in the literature)", ap["pente"]["avant"].get("valeur"),
                       ap["pente"]["apres"].get("valeur"), None, None])
    for x in lignes:
        if x[3] is None and isinstance(x[1], (int, float)) and isinstance(x[2], (int, float)):
            x[3] = x[2] - x[1]
    _tableau(ws, 1, ["Measure", "Before", "After", "Change", "Note"], lignes, {2: "0.000", 3: "0.000", 4: "+0.000;-0.000;0.000"})
    ws.cell(len(lignes) + 3, 1, "Mean uncertainty: on the same grid of candidate conditions, before and after the plate.")
    _largeurs(ws, [44, 12, 12, 12, 50])


def construire(bilan: dict) -> bytes:
    """Classeur .xlsx (octets) du bilan donné."""
    wb = Workbook()
    _resume(wb, bilan)
    _qc(wb, bilan)
    _predit(wb, bilan)
    _apport(wb, bilan)
    tampon = io.BytesIO()
    wb.save(tampon)
    return tampon.getvalue()
