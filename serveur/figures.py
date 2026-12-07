"""Figures de l'application, rendues en PNG.

* ``mesures``    — conditions déjà mesurées, sur les paramètres choisis (onglet 02) ;
* ``diagnostic`` — validation croisée, **mesuré en abscisse, prédit en ordonnée** ;
* ``cartes``     — les quatre cartes de l'espace de conception (onglet 04) ;
* ``plaque``     — le plan de la plaque de 96 puits (onglet 04).

Pour les cartes, quand le projet ne fait varier que l'espèce, le pH et la molarité du tampon, c'est
``bo_cartes.cartes_espace`` de l'étape 05 qui dessine — la figure est alors exactement celle du
notebook. Sinon c'est la version générique, de même facture.
"""
from __future__ import annotations

import io
import json
import threading
from collections import OrderedDict

import matplotlib

matplotlib.use("Agg")                     # pas d'affichage : on écrit des PNG
import matplotlib.pyplot as plt           # noqa: E402

import chemins  # noqa: F401,E402
import cartes_generiques  # noqa: E402
import modeles_litterature as ML  # noqa: E402
import traduction  # noqa: E402
import moteur  # noqa: E402
from moteur import Session  # noqa: E402

import bo_cartes  # noqa: E402
from bo_config import METRIQUES  # noqa: E402
from bo_plaque import figure_plaque  # noqa: E402

#: matplotlib n'est pas sûr entre fils d'exécution : une figure à la fois
_verrou = threading.Lock()

NOMS = ("mesures", "diagnostic", "cartes", "plaque", "bilan", "bilan_cartes")

#: Rendre une planche coûte environ 700 ms, dont on ne peut pas faire grand-chose : c'est le prix
#: de matplotlib. En revanche, revenir à une vue déjà affichée ne doit rien coûter — d'où ce cache.
#: La clé porte tout ce qui change le dessin ; rien de périmé ne peut donc être resservi.
_CACHE: "OrderedDict[tuple, bytes]" = OrderedDict()
TAILLE_CACHE = 32


def _cle(s: Session, nom: str, dpi: int, options: dict) -> tuple:
    commun = (s.id, nom, dpi, json.dumps(options, sort_keys=True, default=str),
              s.projet.signature(), s.cfg_obj.metrique, s.cfg_obj.seuil_tox)
    if nom in ("mesures", "bilan", "bilan_cartes"):   # ne dépendent que des mesures, pas du modèle
        return commun
    return commun + (id(s.modele), id(s.prop), s.cfg_obj.sd_lot,
                     s.parametres.get("modele_evaluation"), tuple(s.axes))


def _png(fig, dpi: int = 110) -> bytes:
    """PNG de la figure.

    Pas de ``bbox_inches="tight"`` : il impose un second rendu complet pour mesurer la boîte, ce
    qui doublait le temps d'affichage. Les figures appellent déjà ``tight_layout``.
    """
    tampon = io.BytesIO()
    fig.savefig(tampon, format="png", dpi=dpi, facecolor="white", edgecolor="none")
    plt.close(fig)
    return tampon.getvalue()


def rendre(s: Session, nom: str, dpi: int = 110, options: dict | None = None) -> bytes:
    """PNG d'une figure. ``options`` pilote l'affichage sans toucher à l'état de la session.

    C'est volontaire : changer un axe à l'onglet 02 ne doit pas ré-ajuster les processus gaussiens.
    """
    options = options or {}
    lignee = s.parametres.get("lignee") or "projet"
    metrique = s.cfg_obj.metrique
    cle = _cle(s, nom, dpi, options)
    with _verrou:
        deja = _CACHE.get(cle)
        if deja is not None:
            _CACHE.move_to_end(cle)
            return deja
        try:
            if nom == "mesures":
                demandee = options.get("lignee") or s.lignee_affichage
                cond = s.conditions_affichage(demandee)
                if not len(cond):
                    raise ValueError("aucune mesure à afficher : importez un classeur de plaque "
                                     "à l'onglet 01.")
                quoi = ("toutes lignées confondues" if demandee == moteur.TOUTES_LIGNEES
                        else demandee)
                fig = cartes_generiques.figure_mesures(
                    cond, s.cfg_obj, options.get("colonnes"), f"Mesures du projet — {quoi}",
                    registre=s.registre_affichage)
            elif nom == "diagnostic":
                s._exiger_modele()
                d, rs = s.validation()
                evaluation = s.parametres.get("modele_evaluation") or "local"
                fig = cartes_generiques.figure_diagnostic(
                    s.modele_de(evaluation)[1],
                    f"{lignee} : validation croisée — {ML.LIBELLES_COURTS.get(evaluation, evaluation)}",
                    d, rs)
            elif nom == "cartes":
                s._exiger_modele()
                titre = f"{lignee} - " + METRIQUES[metrique][1]
                if s.moteur == "etape05":
                    fig = bo_cartes.cartes_espace(s.modele, s.espace, s.prop, titre=titre, metrique=metrique)
                else:
                    fig = cartes_generiques.cartes_espace(s.modele, s.espace, s.prop, titre=titre,
                                                          metrique=metrique, registre=s.registre)
            elif nom == "bilan":
                bilans = s.projet.bilans()
                b = next((x for x in bilans if x.get("id") == options.get("bilan")), None) or \
                    (bilans[-1] if bilans else None)
                if b is None:
                    raise ValueError("aucun bilan : importez une plaque mesurée à l'étape 05.")
                fig = cartes_generiques.figure_bilan(b, f"Bilan de la plaque — lot {b.get('lot')}")
            elif nom == "bilan_cartes":
                bilans = s.projet.bilans()
                b = next((x for x in bilans if x.get("id") == options.get("bilan")), None) or \
                    (bilans[-1] if bilans else None)
                if b is None or not b.get("cartes"):
                    raise ValueError("pas de cartes avant / après pour ce bilan : le modèle n'avait pas "
                                     "d'axe continu, ou la plaque a été importée avant leur ajout.")
                fig = cartes_generiques.figure_bilan_cartes(b["cartes"], s.registre,
                                                            f"Cartes avant / après — lot {b.get('lot')}")
            elif nom == "plaque":
                if s.plan is None:
                    raise ValueError("aucune plaque proposée : lancez d'abord « Générer la plate ».")
                fig = figure_plaque(s.plan, s.prop, f"{lignee} - plaque proposée")
            else:
                raise ValueError(f"figure inconnue : {nom} (parmi {NOMS})")
            traduction.traduire_figure(fig, options.get("langue") or "fr")
            png = _png(fig, dpi)
            _CACHE[cle] = png
            while len(_CACHE) > TAILLE_CACHE:
                _CACHE.popitem(last=False)
            return png
        finally:
            plt.close("all")
