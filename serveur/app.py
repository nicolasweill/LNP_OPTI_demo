"""Serveur local de l'application (bibliothèque standard seulement : aucune installation).

Routes principales
------------------
``GET  /``                     l'application (choix du projet, puis les cinq onglets)
``GET  /api/choix``            registre des paramètres, métriques, valeurs par défaut
``GET  /api/projets``          liste des projets ; ``POST`` en crée un ; ``POST /api/projets/supprimer``
``POST /api/session``          ouvre un projet dans une session -> état
``POST /api/configurer``       change lignée, métrique, axes, réglages de plaque -> état
``GET  /api/etat``             état complet de la session
``POST /api/conditions``       ajoute / modifie une condition expérimentale (onglet 01)
``POST /api/design``           enregistre le design de plaque (grille 8 × 12)
``PUT  /api/classeur``         dépose un classeur Incucyte -> jeton + feuilles repérées
``POST /api/importer``         importe le classeur déposé avec le design du projet
``POST /api/proposer``         génère la plate (onglet 03 -> 04)
``GET  /api/figure``           PNG (``mesures``, ``diagnostic``, ``cartes``, ``plaque``)
``GET  /api/plan``             plan de plaque en .xlsx
``GET  /api/demo``             export Incucyte simulé (démonstration)
``POST /api/simuler``          boucle illustrée avec des résultats fictifs

Toutes les erreurs attendues sortent en JSON ``{"erreur": "..."}`` avec un code 400.
"""
from __future__ import annotations

import json
import mimetypes
import sys
import threading
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ICI = Path(__file__).resolve().parent
if str(ICI) not in sys.path:
    sys.path.insert(0, str(ICI))

import bilan_xlsx  # noqa: E402
import chemins  # noqa: E402
import figures  # noqa: E402
import incucyte  # noqa: E402
import modeles_io  # noqa: E402
import moteur  # noqa: E402
import plaque_io  # noqa: E402
import projets  # noqa: E402

WEB = chemins.WEB
#: un classeur Incucyte de 96 puits × 45 pas de temps pèse moins de 1 Mo
TAILLE_MAX = 40 * 1024 * 1024
MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class Erreur(Exception):
    """Erreur attendue, renvoyée telle quelle à l'interface."""


def _session(q: dict) -> moteur.Session:
    try:
        return moteur.session((q.get("sid") or [""])[0])
    except KeyError as e:
        raise Erreur(str(e)) from e


def api(methode: str, chemin: str, q: dict, corps: bytes) -> tuple[str, bytes, dict]:
    def js(obj) -> tuple[str, bytes, dict]:
        return ("application/json; charset=utf-8",
                json.dumps(obj, ensure_ascii=False).encode("utf-8"), {})

    def params() -> dict:
        if not corps:
            return {}
        try:
            return json.loads(corps.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            raise Erreur(f"corps JSON illisible : {e}") from e

    def xlsx(octets: bytes, nom: str) -> tuple[str, bytes, dict]:
        return MIME_XLSX, octets, {"Content-Disposition": f'attachment; filename="{nom}"'}

    def etat_de(s) -> dict:
        return {**s.etat(), **s.resultat_proposition()}

    # ---- catalogue et projets --------------------------------------------------------------
    if chemin == "/api/choix":
        return js(moteur.choix())

    if chemin == "/api/projets":
        if methode == "POST":
            p = params()
            try:
                pr = projets.creer(p.get("nom", ""), p.get("description", ""),
                                   p.get("metrique", "auc_norm"))
            except ValueError as e:
                raise Erreur(str(e)) from e
            return js({"projet": pr.resume(), "projets": projets.lister()})
        return js({"projets": projets.lister()})

    if chemin == "/api/projets/supprimer" and methode == "POST":
        try:
            projets.supprimer(params().get("id", ""))
        except (KeyError, ValueError) as e:
            raise Erreur(str(e)) from e
        return js({"projets": projets.lister()})

    # ---- session ---------------------------------------------------------------------------
    if chemin == "/api/session" and methode == "POST":
        try:
            s = moteur.ouvrir(params())
        except (KeyError, ValueError) as e:
            raise Erreur(str(e)) from e
        return js(etat_de(s))

    if chemin == "/api/configurer" and methode == "POST":
        s = _session(q)
        with s.verrou:
            try:
                s.configurer(params())
            except (KeyError, ValueError) as e:
                raise Erreur(str(e)) from e
            return js(etat_de(s))

    if chemin == "/api/etat":
        s = _session(q)
        return js(etat_de(s))

    # ---- onglet 01 : conditions et design ---------------------------------------------------
    if chemin == "/api/conditions" and methode == "POST":
        s = _session(q)
        with s.verrou:
            p = params()
            try:
                if p.get("supprimer"):
                    s.projet.supprimer_condition(str(p.get("nom", "")))
                else:
                    s.projet.definir_condition(p)
            except ValueError as e:
                raise Erreur(str(e)) from e
            s.configurer({})
            return js(etat_de(s))

    if chemin == "/api/design" and methode == "POST":
        s = _session(q)
        with s.verrou:
            p = params()
            grille = p.get("grille")
            if not isinstance(grille, list) or len(grille) != 8:
                raise Erreur("la grille doit comporter 8 rangées de 12 puits")
            s.projet.definir_design(p.get("lignee", ""), grille)
            return js(etat_de(s))

    # ---- modèles Excel : téléchargement, dépôt, validation ------------------------------------
    if chemin == "/api/modele":
        quel = (q.get("type") or ["base"])[0]
        info = moteur.MODELES.get(quel)
        if info is None:
            raise Erreur(f"modèle inconnu : {quel} (parmi {', '.join(moteur.MODELES)})")
        f = chemins.APPLICATION / "modeles" / info["fichier"]
        if not f.is_file():
            raise Erreur(f"modèle introuvable sur le disque : {f.name}. "
                         "Lancez « python generer_modeles.py ».")
        try:
            octets = f.read_bytes()
        except OSError as e:                 # typiquement : le classeur est ouvert dans Excel
            raise Erreur(f"impossible de lire {f.name} : {e.strerror or e}. "
                         "Le fichier est sans doute ouvert dans Excel ; fermez-le.") from e
        return xlsx(octets, info["fichier"])

    if chemin == "/api/formulation" and methode in ("PUT", "POST"):
        s = _session(q)
        if not corps:
            raise Erreur("aucun fichier reçu")
        valider_seulement = (q.get("valider") or ["0"])[0] not in ("0", "false", "")
        with s.verrou:
            try:
                lu = modeles_io.lire_formulation_base(corps, s.registre)
            except modeles_io.Invalide as e:
                return js({"valide": False, "erreurs": [str(e)], "avertissements": []})
            rapport = {
                "valide": True,
                "feuille": lu["feuille"],
                "n_renseignes": lu["n_renseignes"],
                "manquants": lu["manquants"],
                "nouveaux": [{"nom": p.nom, "libelle": p.libelle, "unite": p.unite, "type": p.type}
                             for p in lu["personnalises"]],
                "valeurs": [{"nom": n, "libelle": lu["registre"].par_nom[n].libelle,
                             "valeur": moteur.propre(v),
                             "affiche": lu["registre"].libelle_valeur(n, v)}
                            for n, v in lu["valeurs"].items()],
                "erreurs": [], "avertissements": lu["avertissements"],
            }
            if valider_seulement:
                return js(rapport)
            s.projet.definir_formulation_base(lu["valeurs"], lu["personnalises"])
            s.projet.enregistrer_classeur(
                "base", (q.get("nom") or ["formulation_base.xlsx"])[0], corps,
                {"n_renseignes": lu["n_renseignes"],
                 "n_personnalises": len(lu["personnalises"])})
            s.configurer({})
            return js({**rapport, "etat": etat_de(s)})

    if chemin == "/api/plaque" and methode in ("PUT", "POST"):
        s = _session(q)
        if not corps:
            raise Erreur("aucun fichier reçu")
        apercu = (q.get("apercu") or ["0"])[0] not in ("0", "false", "")
        lot = (q.get("lot") or [None])[0] or None
        with s.verrou:
            try:
                lu = modeles_io.lire_plaque(corps, s.registre, s.projet.formulation_base)
            except modeles_io.Invalide as e:
                return js({"valide": False, "erreurs": [str(e)], "avertissements": []})
            rapport = {
                "valide": not lu["erreurs"],
                "lignee": lu["lignee"],
                "positions": lu["positions"],
                "n_conditions": len(lu["conditions"]),
                "n_puits_remplis": lu["n_puits_remplis"],
                "controles": sorted(set(lu["controles"].values())),
                "feuilles": {"design": lu["feuille_design"], "gcu": lu["feuille_gcu"],
                             "confluence": lu["feuille_confluence"]},
                "nouveaux": [{"nom": p.nom, "libelle": p.libelle, "unite": p.unite}
                             for p in lu["personnalises"]],
                "erreurs": lu["erreurs"], "avertissements": list(lu["avertissements"]),
            }
            if lu["erreurs"]:
                return js(rapport)

            lignee = lu["lignee"] or s.parametres.get("lignee") or "lignée"
            grille = modeles_io.grille_en_liste(lu["grille"])
            if not apercu:
                s.projet.declarer_parametres(lu["personnalises"])
                s.projet.definir_conditions(lu["conditions"])
                s.projet.definir_design(lignee, grille)
            definitions = {**lu["conditions"]}
            try:
                mesures = incucyte.importer(
                    corps, lu["feuille_gcu"], lu["feuille_confluence"], s.projet, lignee,
                    lot=lot, grille=grille, definitions=definitions, registre=lu["registre"])
            except Exception as e:
                return js({**rapport, "valide": False,
                           "erreurs": [f"lecture des mesures : {e}"]})
            rapport.update({
                "import": {"n_puits": mesures["n_puits"], "n_temps": mesures["n_temps"],
                           "duree_h": mesures["duree_h"]},
                "conditions": moteur.table(mesures["conditions"].round(4)),
                "controles_mesures": moteur.table(mesures["controles"].round(4)),
            })
            rapport["avertissements"] += mesures["avertissements"]
            if apercu:
                return js({**rapport, "apercu": True})
            ajout = s.enregistrer_mesures(mesures["conditions"], puits=mesures["puits"],
                                          avertissements=rapport["avertissements"],
                                          nom_fichier=(q.get("nom") or ["plaque.xlsx"])[0])
            s.projet.enregistrer_classeur(
                "plaque", (q.get("nom") or ["plaque.xlsx"])[0], corps,
                {"lot": ajout["lot"], "lignee": lignee,
                 "n_conditions": len(mesures["conditions"]),
                 "n_puits": mesures["n_puits"]})
            _prechauffer_bilan(s)
            return js({**rapport, "ajout": ajout, "etat": etat_de(s)})

    # ---- classeurs déjà déposés : relecture et retrait ------------------------------------------
    if chemin == "/api/classeur-fichier":
        s = _session(q)
        try:
            f, info = s.projet.chemin_classeur((q.get("id") or [""])[0])
        except KeyError as e:
            raise Erreur(str(e)) from e
        return xlsx(f.read_bytes(), info["nom"])

    if chemin == "/api/classeur-supprimer" and methode == "POST":
        s = _session(q)
        with s.verrou:
            try:
                retire = s.projet.supprimer_classeur(params().get("id", ""))
            except KeyError as e:
                raise Erreur(str(e)) from e
            s.configurer({})
            return js({"retire": retire, "etat": etat_de(s)})

    # ---- import d'un classeur Incucyte brut (sans modèle) --------------------------------------
    if chemin == "/api/classeur" and methode in ("PUT", "POST"):
        s = _session(q)
        if not corps:
            raise Erreur("aucun fichier reçu")
        jeton = uuid.uuid4().hex[:10]
        with s.verrou:
            s.classeurs = {jeton: corps}            # un seul classeur en attente à la fois
        try:
            analyse = incucyte.analyser(corps)
        except Exception as e:
            raise Erreur(f"classeur illisible : {e}") from e
        if not analyse["paires"]:
            analyse["avertissement"] = (
                "aucune paire GCU / confluence repérée automatiquement : choisissez les deux "
                "feuilles à la main.")
        return js({"jeton": jeton, **analyse, "taille": len(corps)})

    if chemin == "/api/importer" and methode == "POST":
        s = _session(q)
        p = params()
        with s.verrou:
            octets = s.classeurs.get(str(p.get("jeton", "")))
            if octets is None:
                raise Erreur("classeur introuvable : redéposez le fichier")
            lignee = str(p.get("lignee") or "").strip()
            if not lignee:
                raise Erreur("indiquez la lignée cellulaire mesurée sur cette plaque")
            try:
                lu = incucyte.importer(octets, str(p["feuille_gcu"]), str(p["feuille_confluence"]),
                                       s.projet, lignee, p.get("lot"))
            except KeyError as e:
                raise Erreur(f"paramètre manquant : {e}") from e
            except Exception as e:
                raise Erreur(f"lecture du classeur : {e}") from e
            if p.get("apercu"):
                return js({"apercu": True, "conditions": moteur.table(lu["conditions"].round(4)),
                           "controles": moteur.table(lu["controles"].round(4)),
                           "n_puits": lu["n_puits"], "n_temps": lu["n_temps"],
                           "duree_h": lu["duree_h"], "avertissements": lu["avertissements"]})
            ajout = s.enregistrer_mesures(lu["conditions"])
            return js({"ajout": ajout, "controles": moteur.table(lu["controles"].round(4)),
                       "conditions": moteur.table(lu["conditions"].round(4)),
                       "import": {"n_puits": lu["n_puits"], "n_temps": lu["n_temps"],
                                  "duree_h": lu["duree_h"]},
                       "avertissements": lu["avertissements"], "etat": etat_de(s)})

    # ---- onglets 03 à 05 ---------------------------------------------------------------------
    if chemin == "/api/proposer" and methode == "POST":
        s = _session(q)
        with s.verrou:
            try:
                r = s.proposer()
            except ValueError as e:
                raise Erreur(str(e)) from e
            # l'état renvoyé porte aussi la proposition : l'interface n'a qu'une source de vérité
            return js({**r, "etat": etat_de(s)})

    if chemin == "/api/figure":
        s = _session(q)
        nom = (q.get("nom") or ["cartes"])[0]
        dpi = int(float((q.get("dpi") or [110])[0]))
        # Les réglages d'affichage passent par l'URL : changer un axe ne doit RIEN ré-ajuster.
        options = {"lignee": (q.get("lignee") or [None])[0],
                   "langue": (q.get("langue") or ["fr"])[0],
                   "bilan": (q.get("bilan") or [None])[0]}
        colonnes = []
        for k in (1, 2):
            col = {cle: (q.get(f"c{k}_{cle}") or [None])[0]
                   for cle in ("fixe", "valeur", "x", "y")}
            if any(v for v in col.values()):
                colonnes.append({cle: (v or None) for cle, v in col.items()})
        if colonnes:
            options["colonnes"] = colonnes
        with s.verrou:
            try:
                png = figures.rendre(s, nom, max(60, min(dpi, 200)), options)
            except ValueError as e:
                raise Erreur(str(e)) from e
        return "image/png", png, {"Cache-Control": "no-store"}

    if chemin == "/api/plan":
        s = _session(q)
        with s.verrou:
            if s.plan is None:
                s.proposer()
            octets = plaque_io.ecrire_classeur_plaque(s)
        return xlsx(octets, f"plan_plaque_{s.parametres.get('lignee') or 'projet'}.xlsx")

    if chemin == "/api/bilan_xlsx":
        s = _session(q)
        ident = (q.get("bilan") or [None])[0]
        with s.verrou:
            liste = s.projet.bilans() if s.projet else []
            b = next((x for x in liste if x.get("id") == ident), None) or (liste[-1] if liste else None)
        if b is None:
            raise Erreur("aucun bilan de plaque à exporter")
        lot = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(b.get("lot") or "plaque"))
        return xlsx(bilan_xlsx.construire(b), f"bilan_{lot}.xlsx")

    if chemin == "/api/demo":
        s = _session(q)
        graine = int(float((q.get("graine") or [7])[0]))
        with s.verrou:
            try:
                sim = plaque_io.simuler_classeur(s, graine=graine)
            except ValueError as e:
                raise Erreur(str(e)) from e
        return xlsx(sim["octets"], f"incucyte_SIMULE_{s.parametres.get('lignee') or 'projet'}.xlsx")

    if chemin == "/api/simuler" and methode == "POST":
        s = _session(q)
        graine = int(float((q.get("graine") or [1])[0]))
        with s.verrou:
            try:
                entree = s.simuler(graine)
            except ValueError as e:
                raise Erreur(str(e)) from e
            return js({"ajout": entree, "etat": s.etat()})

    raise Erreur(f"route inconnue : {methode} {chemin}")


# ---------------------------------------------------------------------------------------------------
#  fichiers statiques
# ---------------------------------------------------------------------------------------------------
def statique(chemin: str) -> tuple[str, bytes, dict]:
    relatif = chemin.lstrip("/") or "index.html"
    if relatif.endswith("/"):
        relatif += "index.html"
    cible = (WEB / relatif).resolve()
    if not str(cible).startswith(str(WEB.resolve())) or not cible.is_file():
        raise Erreur(f"fichier introuvable : {chemin}")
    mime = mimetypes.guess_type(cible.name)[0] or "application/octet-stream"
    if mime.startswith("text/") or mime in ("application/javascript", "application/json"):
        mime += "; charset=utf-8"
    return mime, cible.read_bytes(), {}


# ---------------------------------------------------------------------------------------------------
#  serveur
# ---------------------------------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "BAL-LNP/2.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        sys.stderr.write("  %s\n" % (format % args))

    def _lire_corps(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n > TAILLE_MAX:
            raise Erreur(f"fichier trop gros ({n // 1024} ko ; maximum {TAILLE_MAX // 1024 // 1024} Mo)")
        return self.rfile.read(n) if n > 0 else b""

    def _repondre(self, code: int, mime: str, octets: bytes, entetes: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(octets)))
        for k, v in (entetes or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(octets)

    def _traiter(self) -> None:
        url = urlparse(self.path)
        q = parse_qs(url.query)
        try:
            corps = self._lire_corps()
            if url.path.startswith("/api/"):
                mime, octets, entetes = api(self.command, url.path, q, corps)
            else:
                mime, octets, entetes = statique(url.path)
            self._repondre(200, mime, octets, entetes)
        except Erreur as e:
            self._repondre(400, "application/json; charset=utf-8",
                           json.dumps({"erreur": str(e)}, ensure_ascii=False).encode("utf-8"))
        except Exception as e:                        # pragma: no cover - filet de sécurité
            traceback.print_exc()
            self._repondre(500, "application/json; charset=utf-8",
                           json.dumps({"erreur": f"{type(e).__name__} : {e}"},
                                      ensure_ascii=False).encode("utf-8"))

    do_GET = do_POST = do_PUT = do_HEAD = _traiter


#: résolution des figures du bilan : doit être celle que demande l'interface (clé du cache)
DPI_BILAN, DPI_BILAN_CARTES = 110, 85


def _prechauffer_bilan(s) -> None:
    """Dessine les figures du dernier bilan en arrière-plan, dans les deux langues.

    Les cartes avant / après coûtent près de 2 s : sans cela, elles se calculent au moment où
    l'utilisateur ouvre le rapport, et l'application ralentit pendant ce temps.
    """
    def tache():
        try:
            bilans = s.projet.bilans()
            if not bilans:
                return
            b = bilans[-1]
            for langue in ("en", "fr"):
                opt = {"lignee": None, "langue": langue, "bilan": b["id"]}
                figures.rendre(s, "bilan", DPI_BILAN, dict(opt))
                if b.get("cartes"):
                    figures.rendre(s, "bilan_cartes", DPI_BILAN_CARTES, dict(opt))
        except Exception:                             # un préchauffage raté ne doit rien empêcher
            pass
    threading.Thread(target=tache, daemon=True, name="prechauffage-bilan").start()


def _echauffer() -> None:
    """Ouvre une session à blanc pendant que le navigateur se charge.

    La toute première ouverture d'un projet importe scikit-learn, scipy et matplotlib et ajuste les
    processus gaussiens : environ 2 s. Les payer ici, en arrière-plan, rend la première action de
    l'utilisateur aussi rapide que les suivantes. Rien n'est écrit sur le disque.
    """
    try:
        s = moteur.ouvrir({})
        s.etat()
        figures.rendre(s, "mesures", 110, {"langue": "fr"})
    except Exception:                                 # un échauffement raté ne doit rien empêcher
        pass


def lancer(port: int = 8765, hote: str = "127.0.0.1") -> None:
    projets.assurer_defaut()
    serveur = ThreadingHTTPServer((hote, port), Handler)
    threading.Thread(target=_echauffer, daemon=True, name="echauffement").start()
    print("\n  Application d'apprentissage actif bayésien — LNP")
    print(f"  Ouvrez : http://{hote}:{port}/")
    print("  Ctrl+C pour arrêter.\n")
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        print("\n  arrêt.")
    finally:
        serveur.server_close()


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Serveur local de l'application LNP")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--hote", default="127.0.0.1")
    lancer(**vars(ap.parse_args()))
