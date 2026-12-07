"""Lecture et validation des deux modèles Excel que l'application fait télécharger.

* :func:`lire_formulation_base` — modèle 01. Une ligne de valeurs par défaut, plus les paramètres
  que l'utilisateur a déclarés lui-même dans le bloc libre. C'est ce qui rend l'outil générique :
  tout en-tête inconnu devient un paramètre de plein droit.
* :func:`lire_plaque` — modèle 02. Le design de plate (grille 8 × 12 de codes), les tables de
  correspondance qui disent ce que vaut chaque position du code, et les deux feuilles de mesure.

Le code d'un puits s'écrit ``XXX-XXX-XXX`` : une position par paramètre **qui varie** sur la plaque,
séparées par des traits d'union. Ce que le code ne mentionne pas vient de la formulation de base —
c'est ce qui garde les codes courts quelle que soit la taille du registre. Un code sans trait
d'union est un contrôle.

Toutes les fonctions renvoient un rapport : ``erreurs`` (l'import est refusé), ``avertissements``
(l'import passe, mais il faut le dire), et le contenu lu.
"""
from __future__ import annotations

import io
import re

import chemins  # noqa: F401  (importé pour son effet : il règle sys.path)
import openpyxl

import parametres as P

LIGNES = "ABCDEFGH"
N_COL = 12

#: contrôles reconnus, et ce qu'ils valent
CONTROLES = {
    "MED": "Media",
    "MRN": "mRNA libre",
    "REF": "LNP de référence (pont)",
    "H2O": "LNP dans l'eau",    "VID": "Puits vide",
}
#: sans ce contrôle, la toxicité n'a pas de référence de croissance
CONTROLE_REFERENCE = "MED"
#: étiquette de l'application pour les puits Media (celle qu'attend ``src.cinetique_te``)
NOM_MEDIA = "Media"

#: en-tête laissé tel quel dans le bloc libre du modèle : la colonne n'a pas été nommée
PLACEHOLDER = "your parameter"


class Invalide(Exception):
    """Le classeur ne peut pas être lu ; le message est destiné à l'utilisateur."""


def _normaliser(texte) -> str:
    return " ".join(str(texte or "").split()).strip()


def _cle(texte) -> str:
    return _normaliser(texte).lower()


def _sans_unite(texte: str) -> str:
    return _cle(re.sub(r"[\(\[][^)\]]*[\)\]]", " ", str(texte)))


def _feuille(wb, *motifs: str, exclure: tuple = ()):
    """Première feuille dont le nom contient l'un des motifs (et aucun des exclus)."""
    for nom in wb.sheetnames:
        bas = nom.lower()
        if any(m in bas for m in motifs) and not any(e in bas for e in exclure):
            return wb[nom]
    return None


def _lignes(ws) -> list[list]:
    return [list(r) for r in ws.iter_rows(values_only=True)]


# ===================================================================================================
#  modèle 01 — formulation de base
# ===================================================================================================
def lire_formulation_base(octets: bytes, registre: P.Registre | None = None) -> dict:
    """Modèle 01 -> valeurs par défaut, paramètres déclarés par l'utilisateur, rapport de validation."""
    registre = registre or P.BASE
    try:
        wb = openpyxl.load_workbook(io.BytesIO(octets), data_only=True)
    except Exception as e:
        raise Invalide(f"fichier illisible : {e}") from e

    ws = _feuille(wb, "base formulation", "formulation", "conditions") or wb[wb.sheetnames[0]]
    lignes = _lignes(ws)

    # ---- repérer la ligne d'en-têtes : celle qui porte le plus de paramètres connus
    meilleur, score = None, 0
    for i, l in enumerate(lignes):
        n = sum(1 for v in l if v and registre.par_entete(v) is not None)
        if n > score:
            meilleur, score = i, n
    if meilleur is None or score < 3:
        raise Invalide(
            "aucune ligne d'en-têtes reconnue dans la feuille « Base formulation ». "
            "Repartez du modèle téléchargeable sans renommer les colonnes livrées.")

    entetes = lignes[meilleur]
    # ---- la ligne de valeurs : la première en dessous qui porte quelque chose
    ligne_valeurs = None
    for i in range(meilleur + 1, min(meilleur + 6, len(lignes))):
        if any(v not in (None, "") for v in lignes[i][:len(entetes)]):
            ligne_valeurs = lignes[i]
            break
    if ligne_valeurs is None:
        raise Invalide("la ligne de valeurs est vide : renseignez la formulation de base.")

    valeurs: dict = {}
    personnalises: list[P.Parametre] = []
    manquants: list[str] = []
    ignores: list[str] = []

    for j, entete in enumerate(entetes):
        nom_colonne = _normaliser(entete)
        if not nom_colonne:
            continue
        brut = ligne_valeurs[j] if j < len(ligne_valeurs) else None
        brut = None if brut in ("", None) else brut
        if _cle(nom_colonne).startswith("note") or _cle(nom_colonne).startswith("remarque"):
            continue
        p = registre.par_entete(nom_colonne)
        if p is None:
            if _cle(nom_colonne).startswith(PLACEHOLDER):
                continue                     # colonne libre jamais renommée : rien à déclarer
            if brut is None:
                ignores.append(nom_colonne)
                continue
            p = P.depuis_entete(nom_colonne, brut)
            personnalises.append(p)
        if brut is None:
            manquants.append(p.libelle)
        else:
            valeurs[p.nom] = brut

    enrichi = registre.avec(personnalises)
    valeurs = {k: v for k, v in enrichi.normaliser(valeurs).items() if v is not None}

    avertissements = []
    if manquants:
        avertissements.append(
            f"{len(manquants)} paramètre(s) sans valeur : " + ", ".join(manquants[:12])
            + (" …" if len(manquants) > 12 else "")
            + ". Ils resteront inconnus tant qu'une plaque ne les fera pas varier.")
    if ignores:
        avertissements.append(
            "colonne(s) nommée(s) mais vide(s), ignorée(s) : " + ", ".join(ignores[:8]))
    if not valeurs:
        raise Invalide("aucune valeur renseignée dans la feuille : rien à enregistrer.")

    return {
        "valeurs": valeurs,
        "personnalises": [p for p in personnalises],
        "registre": enrichi,
        "n_renseignes": len(valeurs),
        "manquants": manquants,
        "avertissements": avertissements,
        "feuille": ws.title,
    }


# ===================================================================================================
#  modèle 02 — design de plate
# ===================================================================================================
def _trouver_parametre(registre: P.Registre, texte: str):
    """Retrouve le paramètre désigné par le nom d'une position, ou en crée un.

    On essaie l'en-tête du modèle, puis le libellé, puis la comparaison sans l'unité. Un nom qui ne
    correspond à rien devient un **nouveau** paramètre : c'est ce qui permet d'optimiser autre chose
    que ce que l'application connaissait au départ.
    """
    cible = _cle(texte)
    if not cible:
        return None, False
    p = registre.par_entete(texte)
    if p is not None:
        return p, False
    for q in registre.parametres:
        if _cle(q.libelle) == cible:
            return q, False
    sans = _sans_unite(texte)
    for q in registre.parametres:
        if _sans_unite(q.entete_modele) == sans or _sans_unite(q.libelle) == sans:
            return q, False
    return P.depuis_entete(texte), True


def _lire_grille(lignes: list[list]) -> tuple[dict, str]:
    """Grille 8 × 12 des codes : repérée par la ligne d'en-tête 1..12 qui précède 8 rangées A..H."""
    for i, l in enumerate(lignes):
        nombres = []
        for j, v in enumerate(l):
            try:
                nombres.append((j, int(float(v))))
            except (TypeError, ValueError):
                continue
        colonnes = {n: j for j, n in nombres if 1 <= n <= N_COL}
        if len(colonnes) < N_COL:
            continue
        grille, vues = {}, 0
        for k in range(i + 1, min(i + 12, len(lignes))):
            l2 = lignes[k]
            etiquette = _normaliser(l2[0] if l2 else "").upper()
            porte_des_valeurs = any(
                _normaliser(l2[j]) for j in colonnes.values() if j < len(l2))
            if etiquette not in LIGNES and not porte_des_valeurs:
                continue
            for n, j in colonnes.items():
                v = _normaliser(l2[j]) if j < len(l2) else ""
                grille[(vues, n - 1)] = v
            vues += 1
            if vues == 8:
                break
        if vues == 8:
            return grille, ""
    return {}, ("aucune grille 8 × 12 trouvée dans la feuille de design : il faut une ligne "
                "d'en-tête 1 à 12, puis huit rangées A à H.")


def _lire_positions(lignes: list[list], registre: P.Registre) -> tuple[list[dict], list[P.Parametre]]:
    """Tables de correspondance : repérées par les cellules « Position n »."""
    positions, nouveaux = [], []
    for i, l in enumerate(lignes):
        for j, v in enumerate(l):
            texte = _normaliser(v)
            m = re.match(r"^position\s*(\d+)", texte, re.I)
            if not m:
                continue
            rang = int(m.group(1))
            # l'en-tête du tableau est juste en dessous : « Code » puis le nom du paramètre
            entete = lignes[i + 1] if i + 1 < len(lignes) else []
            if _cle(entete[j] if j < len(entete) else "") != "code":
                continue
            nom_param = ""
            for k in range(j + 1, min(j + 4, len(entete))):
                if _normaliser(entete[k]):
                    nom_param = _normaliser(entete[k])
                    break
            p, est_nouveau = _trouver_parametre(registre, nom_param)
            if p is None:
                continue
            if est_nouveau:
                nouveaux.append(p)
            table = {}
            for k in range(i + 2, len(lignes)):
                l2 = lignes[k]
                code = _normaliser(l2[j] if j < len(l2) else "")
                if not code:
                    break
                valeur = ""
                for c in range(j + 1, min(j + 4, len(l2))):
                    if _normaliser(l2[c]):
                        valeur = _normaliser(l2[c])
                        break
                table[code.upper()] = valeur
            if table:
                positions.append({"rang": rang, "parametre": p, "nom": nom_param, "table": table})
    positions.sort(key=lambda d: d["rang"])
    return positions, nouveaux


def _lire_lignee(lignes: list[list]) -> str:
    for l in lignes:
        for j, v in enumerate(l):
            if _cle(v).rstrip(":").startswith("cell line") or _cle(v).rstrip(":").startswith("lignée"):
                for k in range(j + 1, min(j + 5, len(l))):
                    val = _normaliser(l[k])
                    if val and not val.startswith("←"):
                        return val
    return ""


def resoudre_code(code: str, positions: list[dict], base: dict) -> tuple[dict, list[str]]:
    """Code d'un puits -> valeurs des paramètres, en complétant par la formulation de base."""
    erreurs: list[str] = []
    valeurs = dict(base)
    morceaux = [m.strip() for m in str(code).split("-")]
    if len(morceaux) > len(positions):
        return {}, [f"« {code} » porte {len(morceaux)} positions pour {len(positions)} déclarée(s)"]
    for k, pos in enumerate(positions):
        part = morceaux[k] if k < len(morceaux) else ""
        if not part:
            continue                        # position omise : on garde la valeur de base
        table = pos["table"]
        brut = table.get(part.upper())
        if brut is None:
            erreurs.append(f"« {code} » : le code « {part} » est absent de la table "
                           f"« {pos['nom'] or pos['parametre'].libelle} »")
            continue
        valeurs[pos["parametre"].nom] = brut
    return valeurs, erreurs


def lire_plaque(octets: bytes, registre: P.Registre | None = None,
                formulation_base: dict | None = None) -> dict:
    """Modèle 02 -> lignée, grille, conditions résolues, feuilles de mesure, rapport."""
    registre = registre or P.BASE
    base = dict(formulation_base or {})
    try:
        wb = openpyxl.load_workbook(io.BytesIO(octets), data_only=True)
    except Exception as e:
        raise Invalide(f"fichier illisible : {e}") from e

    ws = _feuille(wb, "plate design", "design de plate", "design", exclure=("example", "exemple"))
    if ws is None:
        raise Invalide("feuille de design de plate introuvable. Les feuilles du classeur sont : "
                       + ", ".join(wb.sheetnames))
    f_gcu = _feuille(wb, "gcu", "green")
    f_conf = _feuille(wb, "confluence", "phase")
    if f_gcu is None or f_conf is None:
        raise Invalide("il faut une feuille GCU et une feuille confluence. Feuilles trouvées : "
                       + ", ".join(wb.sheetnames))

    lignes = _lignes(ws)
    grille, erreur_grille = _lire_grille(lignes)
    if erreur_grille:
        raise Invalide(erreur_grille)
    positions, nouveaux = _lire_positions(lignes, registre)
    enrichi = registre.avec(nouveaux)
    lignee = _lire_lignee(lignes)

    erreurs, avertissements = [], []
    if not positions:
        avertissements.append("aucune table de correspondance lue : tous les puits seront traités "
                              "comme la formulation de base ou comme des contrôles.")

    codes = sorted({c for c in grille.values() if c})
    conditions: dict[str, dict] = {}
    controles: dict[str, str] = {}
    inconnus: list[str] = []
    for code in codes:
        haut = code.upper()
        if haut in CONTROLES:
            controles[code] = CONTROLES[haut]
            continue
        if "-" not in code:
            # avec une seule position, un code de condition ne porte aucun trait d'union
            if len(positions) == 1 and haut in positions[0]["table"]:
                valeurs, errs = resoudre_code(code, positions, base)
                conditions[code] = enrichi.normaliser(valeurs)
                continue
            inconnus.append(code)
            continue
        valeurs, errs = resoudre_code(code, positions, base)
        erreurs.extend(errs)
        if valeurs:
            conditions[code] = enrichi.normaliser(valeurs)

    if inconnus:
        avertissements.append(
            "étiquette(s) sans trait d'union et hors de la liste des contrôles, traitée(s) comme "
            "des contrôles : " + ", ".join(inconnus[:8]))
        for c in inconnus:
            controles[c] = c

    n_media = sum(1 for (_, _), c in grille.items() if c.upper() == CONTROLE_REFERENCE)
    if n_media < 3:
        erreurs.append(f"{n_media} puits « {CONTROLE_REFERENCE} » dans le design : il en faut au "
                       "moins 3. Sans eux la toxicité n'a pas de référence de croissance.")
    if not conditions:
        erreurs.append("aucune condition expérimentale dans le design : seuls des contrôles ont "
                       "été lus.")
    if not lignee:
        avertissements.append("la lignée cellulaire n'est pas renseignée dans la feuille de design.")

    return {
        "lignee": lignee,
        "grille": grille,
        "positions": [{"rang": p["rang"], "nom": p["nom"], "parametre": p["parametre"].nom,
                       "libelle": p["parametre"].libelle, "n_codes": len(p["table"]),
                       "nouveau": p["parametre"] in nouveaux} for p in positions],
        "conditions": conditions,
        "controles": controles,
        "personnalises": nouveaux,
        "registre": enrichi,
        "feuille_design": ws.title,
        "feuille_gcu": f_gcu.title,
        "feuille_confluence": f_conf.title,
        "n_puits_remplis": sum(1 for c in grille.values() if c),
        "erreurs": erreurs,
        "avertissements": avertissements,
    }


#: codes qui désignent un puits sans contenu : rien à mesurer, on les sort de la table
CODES_VIDES = {"VID", "VIDE", "EMPTY", "X", "-"}


def grille_en_liste(grille: dict) -> list[list[str]]:
    """{(i, j) -> code} -> 8 rangées de 12 étiquettes, telles que l'application les attend.

    « MED » devient « Media », l'étiquette que ``src.cinetique_te`` cherche pour la référence de
    croissance ; les puits vides deviennent une case vide, pour ne pas entrer dans les mesures.
    """
    out = []
    for i in range(8):
        rangee = []
        for j in range(N_COL):
            c = grille.get((i, j), "")
            haut = c.upper()
            rangee.append("" if haut in CODES_VIDES
                          else (NOM_MEDIA if haut == CONTROLE_REFERENCE else c))
        out.append(rangee)
    return out
