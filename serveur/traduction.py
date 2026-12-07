"""Traduction français -> anglais des textes des figures.

Même dictionnaire que l'interface (``web/commun/traductions.json``) et même logique que
``web/commun/i18n.js`` : correspondance exacte, puis expressions régulières, puis glossaire. Les
figures sont dessinées en français par les modules de l'étape 05 ; plutôt que de les modifier, on
traduit les textes de la figure déjà construite, juste avant de l'écrire en PNG.
"""
from __future__ import annotations

import json
import re

import chemins

_FICHIER = chemins.WEB / "commun" / "traductions.json"
_dico: dict | None = None
_LETTRES = re.compile(r"[A-Za-zÀ-ÿ]")


def _norme(s: str) -> str:
    return " ".join(s.replace(" ", " ").replace("’", "'").replace("‘", "'").split())


def _charger() -> dict:
    global _dico
    if _dico is None:
        try:
            d = json.loads(_FICHIER.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {"exact": {}, "regex": [], "glossaire": []}
        _dico = {"exact": {_norme(k): v for k, v in d["exact"].items()},
                 "regex": [(re.compile("^" + p.replace("’", "'") + "$"), r) for p, r in d["regex"]],
                 "glossaire": d.get("glossaire", [])}
    return _dico


def _chercher(s: str) -> str | None:
    d = _charger()
    n = _norme(s)
    if n in d["exact"]:
        return d["exact"][n]

    def groupe(g: str) -> str:
        return d["exact"].get(_norme(g), g)

    if " · " in n:                           # « a · b · c » : chaque morceau séparément
        morceaux = n.split(" · ")
        t = [_chercher(p) for p in morceaux]
        if any(x is not None for x in t):
            return " · ".join(x if x is not None else p for x, p in zip(t, morceaux))
    for motif, rep in d["regex"]:
        m = motif.match(n)
        if m:
            def sub(x):
                g = m.group(int(x.group(2))) or ""
                if x.group(1):
                    return ", ".join(d["exact"].get(_norme(i), i) for i in g.split(", "))
                return groupe(g)
            return re.sub(r"\$(L?)(\d)", sub, rep)
    return None


def traduire(s: str, langue: str = "en") -> str:
    """Texte anglais d'un texte français ; le texte lui-même si on ne le connaît pas."""
    if langue == "fr" or not isinstance(s, str) or not _LETTRES.search(s):
        return s
    coeur = s.strip()
    if not coeur:
        return s
    deb, fin = s[: len(s) - len(s.lstrip())], s[len(s.rstrip()):]
    t = _chercher(coeur)
    if t is None:
        t = coeur
    for fr, en in _charger()["glossaire"]:
        t = t.replace(fr, en)
    return deb + t + fin


def traduire_figure(fig, langue: str = "en") -> None:
    """Traduit en place tous les textes d'une figure matplotlib (titres, axes, légendes, notes)."""
    if langue == "fr":
        return
    from matplotlib.text import Text

    for t in fig.findobj(Text):
        brut = t.get_text()
        if brut:
            neuf = traduire(brut, langue)
            if neuf != brut:
                t.set_text(neuf)
