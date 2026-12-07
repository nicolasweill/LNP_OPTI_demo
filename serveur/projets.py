"""Projets : un jeu de conditions expérimentales, un design de plaque, des mesures.

Un **projet** rassemble tout ce qui décrit une campagne :

* les **conditions expérimentales** définies par l'utilisateur (onglet 01) — lipides, tampon,
  production — chacune portant un nom court qui servira d'étiquette de puits ;
* le **design de plaque** : la grille 8 × 12 qui associe chaque puits à une condition ou à un contrôle ;
* les **mesures** importées des classeurs Incucyte, agrégées par condition.

Deux provenances :

* ``"etape_01_1"`` — le projet livré par défaut, adossé aux 24 formulations de tampon mesurées à
  l'étape 01.1 sur HeLa, IHH et MDA-MB-231. Ses mesures de base sont relues depuis
  ``donnees/te_puits.csv`` à chaque ouverture, donc elles
  restent synchronisées ; les plaques ajoutées depuis l'application vivent à côté, dans le projet ;
* ``"vide"`` — un projet neuf, sans aucune mesure, que l'utilisateur remplit lui-même.

Les trois métriques d'efficacité sont calculées et stockées **en même temps** à l'import (colonnes
``y_auc_norm``, ``y_gcu_max_norm``, ``y_gcu_max``) : changer de métrique dans l'interface ne demande
donc pas de réimporter les classeurs.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import stat
import threading
import uuid
from pathlib import Path

import chemins
import numpy as np
import pandas as pd

import parametres as P
from bo_config import METRIQUES
from bo_donnees import charger_puits

DOSSIER = chemins.APPLICATION / "projets"
ID_DEFAUT = "demo-tampon"

#: étiquettes de puits qui ne sont pas des formulations à modéliser
CONTROLES_CONNUS = ("Media", "mRNA libre", "vide", "LNP référence (pont)")
#: « Media » est indispensable : c'est la référence de croissance qui définit la toxicité
CONTROLE_REFERENCE = "Media"

#: lipides de la formulation de l'étape 01.1 (voir bo2_config.REFERENCE) — ceux de Spikevax
LIPIDES_MCGILL = dict(P.SPIKEVAX["valeurs"])

LIGNES = "ABCDEFGH"
N_COL = 12
_verrou = threading.Lock()

#: Les mesures de l'étape 01.1 ne changent pas pendant l'exécution : on les relit une fois.
_BASE_011 = None
#: Table des mesures par projet, invalidée dès que le projet est réécrit.
#: Sans cela, chaque appel d'état relisait les CSV et réagrégeait trois métriques — c'est ce qui
#: rendait l'affichage lent.
_CACHE_MESURES: dict[str, tuple] = {}
_CACHE_BILANS: dict[str, tuple] = {}


def _id_depuis_nom(nom: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (nom or "projet").lower()).strip("-")[:40] or "projet"
    return f"{base}-{uuid.uuid4().hex[:6]}"


def grille_vide() -> list[list[str]]:
    return [["" for _ in range(N_COL)] for _ in range(8)]


# ---------------------------------------------------------------------------------------------------
#  agrégation des mesures
# ---------------------------------------------------------------------------------------------------
def colonnes_metriques() -> list[str]:
    return [f"y_{m}" for m in METRIQUES] + [f"y_sd_tech_{m}" for m in METRIQUES]


def agreger_toutes_metriques(puits: pd.DataFrame, cles: list[str]) -> pd.DataFrame:
    """Une ligne par condition, avec les trois métriques d'efficacité et la toxicité."""
    g = puits.groupby(cles, observed=True, dropna=False)
    out = g.agg(n_puits=("tox", "size"), tox=("tox", "mean"), tox_sd_tech=("tox", "std")).reset_index()
    for m, (col, _) in METRIQUES.items():
        a = g.agg(**{f"y_{m}": (col, "mean"), f"y_sd_tech_{m}": (col, "std")}).reset_index()
        out = out.merge(a, on=cles, how="left")
    for c in out.columns:
        if c.startswith("y_sd_tech_") or c == "tox_sd_tech":
            out[c] = out[c].fillna(0.0)
    return out


def _sd_technique(cond: pd.DataFrame, metrique: str) -> dict:
    """Écarts-types techniques poolés (racine de la moyenne des variances intra-condition)."""
    def pool(colonne: str, defaut: float) -> float:
        if colonne not in cond.columns:
            return defaut
        s = pd.to_numeric(cond.loc[cond["n_puits"] > 1, colonne], errors="coerce").dropna()
        s = s[s > 0]
        return float(np.sqrt((s ** 2).mean())) if len(s) else defaut
    return {"y": pool(f"y_sd_tech_{metrique}", 0.10), "tox": pool("tox_sd_tech", 0.10)}


# ---------------------------------------------------------------------------------------------------
#  projet
# ---------------------------------------------------------------------------------------------------
class Projet:
    def __init__(self, dossier: Path, meta: dict):
        self.dossier = Path(dossier)
        self.meta = meta
        self._base = None                       # mesures de l'étape 01.1 (projet par défaut)

    # ---- identité -------------------------------------------------------------------------------
    @property
    def id(self) -> str:
        return self.meta["id"]

    @property
    def nom(self) -> str:
        return self.meta.get("nom", self.id)

    @property
    def source(self) -> str:
        return self.meta.get("source", "vide")

    @property
    def est_defaut(self) -> bool:
        return self.id == ID_DEFAUT

    # ---- registre et formulation de base ---------------------------------------------------------
    @property
    def registre(self) -> P.Registre:
        """Les paramètres de l'application plus ceux que ce projet a déclarés."""
        perso = [P.depuis_dict(d) for d in self.meta.get("parametres_personnalises", [])]
        return P.BASE.avec(perso)

    @property
    def formulation_base(self) -> dict:
        """Valeur par défaut de chaque paramètre quand il n'est pas un axe actif."""
        base = dict(LIPIDES_MCGILL) if self.source == "etape_01_1" else {}
        base.update(self.meta.get("formulation_base") or {})
        return base

    def definir_formulation_base(self, valeurs: dict, personnalises=()) -> dict:
        """Enregistre la formulation de base et les paramètres déclarés avec elle."""
        connus = {d["nom"]: d for d in self.meta.get("parametres_personnalises", [])}
        for p in personnalises:
            connus[p.nom] = P.en_dict(p)
        self.meta["parametres_personnalises"] = list(connus.values())
        self.meta["formulation_base"] = {k: v for k, v in valeurs.items() if v is not None}
        self.sauver()
        return self.formulation_base

    # ---- persistance ----------------------------------------------------------------------------
    @property
    def fichier_meta(self) -> Path:
        return self.dossier / "projet.json"

    @property
    def fichier_mesures(self) -> Path:
        return self.dossier / "mesures.csv"

    def sauver(self) -> None:
        self.dossier.mkdir(parents=True, exist_ok=True)
        self.meta["modifie"] = dt.datetime.now().isoformat(timespec="seconds")
        self.fichier_meta.write_text(json.dumps(self.meta, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- conditions définies --------------------------------------------------------------------
    @property
    def conditions_definies(self) -> list[dict]:
        return list(self.meta.get("conditions_definies", []))

    def definir_condition(self, condition: dict) -> dict:
        """Ajoute ou met à jour une condition expérimentale (clé : son nom)."""
        nom = str(condition.get("nom", "")).strip()
        if not nom:
            raise ValueError("la condition doit avoir un nom (il servira d'étiquette de puits)")
        if nom in CONTROLES_CONNUS:
            raise ValueError(f"« {nom} » est un nom de contrôle réservé")
        c = {"nom": nom, **self.registre.normaliser(condition)}
        liste = [x for x in self.conditions_definies if x["nom"] != nom]
        liste.append(c)
        self.meta["conditions_definies"] = sorted(liste, key=lambda x: x["nom"])
        self.sauver()
        return c

    # ---- classeurs déposés ------------------------------------------------------------------------
    @property
    def dossier_classeurs(self) -> Path:
        return self.dossier / "classeurs"

    def classeurs(self, type_: str | None = None) -> list[dict]:
        """Les classeurs Excel déposés, du plus ancien au plus récent."""
        tout = list(self.meta.get("classeurs", []))
        return [c for c in tout if type_ is None or c.get("type") == type_]

    def enregistrer_classeur(self, type_: str, nom: str, octets: bytes, info: dict | None = None) -> dict:
        """Garde le classeur tel qu'il a été déposé, pour pouvoir le relire ou le retélécharger.

        Un projet n'a qu'**une** formulation de base : déposer la sienne remplace la précédente.
        Les plaques, elles, s'accumulent — un laboratoire en a souvent plusieurs d'avance.
        """
        self.dossier_classeurs.mkdir(parents=True, exist_ok=True)
        if type_ == "base":
            for ancien in self.classeurs("base"):
                self._effacer_fichier(ancien)
            self.meta["classeurs"] = [c for c in self.classeurs() if c.get("type") != "base"]
        entree = {
            "id": uuid.uuid4().hex[:10], "type": type_,
            "nom": re.sub(r"[\r\n\t]", " ", str(nom or "classeur.xlsx")).strip()[:120],
            "taille": len(octets), "depose": dt.datetime.now().isoformat(timespec="seconds"),
            **(info or {}),
        }
        (self.dossier_classeurs / f"{entree['id']}.xlsx").write_bytes(octets)
        self.meta.setdefault("classeurs", []).append(entree)
        self.sauver()
        return entree

    def chemin_classeur(self, classeur_id: str) -> tuple[Path, dict]:
        for c in self.classeurs():
            if c["id"] == str(classeur_id):
                f = self.dossier_classeurs / f"{c['id']}.xlsx"
                if not f.is_file():
                    raise KeyError(f"le fichier de « {c['nom']} » a disparu du disque")
                return f, c
        raise KeyError(f"classeur inconnu : {classeur_id}")

    def _effacer_fichier(self, entree: dict) -> None:
        f = self.dossier_classeurs / f"{entree['id']}.xlsx"
        if f.is_file():
            f.unlink()

    def supprimer_classeur(self, classeur_id: str) -> dict:
        """Retire un classeur, et avec lui les mesures qu'il avait apportées."""
        for c in self.classeurs():
            if c["id"] != str(classeur_id):
                continue
            self._effacer_fichier(c)
            self.meta["classeurs"] = [x for x in self.classeurs() if x["id"] != c["id"]]
            n = self.supprimer_lot(c["lot"]) if c.get("lot") else 0
            if c.get("lot"):
                self.supprimer_bilans_du_lot(c["lot"])
            self.sauver()
            return {**c, "mesures_retirees": n}
        raise KeyError(f"classeur inconnu : {classeur_id}")

    def declarer_parametres(self, personnalises) -> list[dict]:
        """Ajoute des paramètres déclarés par l'utilisateur, sans toucher à la formulation de base."""
        connus = {d["nom"]: d for d in self.meta.get("parametres_personnalises", [])}
        for p in personnalises:
            connus[p.nom] = P.en_dict(p)
        self.meta["parametres_personnalises"] = list(connus.values())
        self.sauver()
        return self.meta["parametres_personnalises"]

    def definir_conditions(self, conditions: dict) -> int:
        """Enregistre d'un coup les conditions lues dans un design de plate ({code: valeurs})."""
        registre = self.registre
        connues = {c["nom"]: c for c in self.conditions_definies}
        for nom, valeurs in conditions.items():
            connues[str(nom)] = {"nom": str(nom), **registre.normaliser(valeurs),
                                 "origine": "design de plate importé"}
        self.meta["conditions_definies"] = sorted(connues.values(), key=lambda x: x["nom"])
        self.sauver()
        return len(conditions)

    def supprimer_condition(self, nom: str) -> None:
        self.meta["conditions_definies"] = [x for x in self.conditions_definies if x["nom"] != nom]
        self.sauver()

    # ---- design de plaque -----------------------------------------------------------------------
    @property
    def design(self) -> dict:
        d = self.meta.get("design") or {}
        grille = d.get("grille") or grille_vide()
        grille = [[str(v or "") for v in (ligne + [""] * N_COL)[:N_COL]] for ligne in (grille + [[]] * 8)[:8]]
        return {"lignee": d.get("lignee", ""), "grille": grille}

    def definir_design(self, lignee: str, grille: list[list[str]]) -> dict:
        self.meta["design"] = {"lignee": str(lignee or ""),
                               "grille": [[str(v or "") for v in ligne] for ligne in grille]}
        self.sauver()
        return self.design

    def design_depuis_plan(self, plan: pd.DataFrame, lignee: str,
                           propositions: pd.DataFrame | None = None) -> dict:
        """Adopte le plan proposé : ses conditions deviennent des conditions du projet, et sa grille
        devient le design courant.

        Sans cela, le classeur Incucyte mesuré sur cette plaque ne pourrait pas être relu : les
        étiquettes N01, N02… ne correspondraient à aucune condition connue du projet.
        """
        if propositions is not None and len(propositions):
            connues = {c["nom"]: c for c in self.conditions_definies}
            registre = self.registre
            for r in propositions.to_dict("records"):
                nom = str(r.get("id", "")).strip()
                if not nom:
                    continue
                valeurs = {n: r.get(n) for n in registre.noms if n in r}
                connues[nom] = {"nom": nom, **registre.normaliser(valeurs),
                                "role": r.get("role"), "origine": "proposée par le modèle"}
            self.meta["conditions_definies"] = sorted(connues.values(), key=lambda x: x["nom"])
        g = grille_vide()
        for r in plan.itertuples():
            g[LIGNES.index(r.ligne)][r.colonne - 1] = "" if r.role == "vide" else str(r.etiquette)
        return self.definir_design(lignee, g)

    def conditions_du_design(self) -> dict:
        """Étiquettes de la grille réparties entre formulations connues, contrôles et inconnues."""
        etiquettes = [v for ligne in self.design["grille"] for v in ligne if v]
        connues = {c["nom"] for c in self.conditions_definies}
        compte: dict[str, int] = {}
        for e in etiquettes:
            compte[e] = compte.get(e, 0) + 1
        return {
            "formulations": {k: v for k, v in compte.items() if k in connues},
            "controles": {k: v for k, v in compte.items() if k in CONTROLES_CONNUS},
            "inconnues": {k: v for k, v in compte.items() if k not in connues and k not in CONTROLES_CONNUS},
            "puits_remplis": sum(compte.values()),
        }

    # ---- mesures --------------------------------------------------------------------------------
    def _mesures_fichier(self) -> pd.DataFrame:
        if not self.fichier_mesures.exists():
            return pd.DataFrame()
        d = pd.read_csv(self.fichier_mesures)
        return d

    def _mesures_base(self) -> pd.DataFrame:
        """Mesures de l'étape 01.1 (projet par défaut uniquement), lues une seule fois."""
        global _BASE_011
        if self.source != "etape_01_1":
            return pd.DataFrame()
        if _BASE_011 is None:
            puits = charger_puits()
            cond = agreger_toutes_metriques(puits, ["lignee", "condition", "espece", "pH", "molarite"])
            for k, v in LIPIDES_MCGILL.items():
                cond[k] = v
            cond["source"] = "étape 01.1"
            cond["lot"] = "01.1"
            _BASE_011 = cond
        return _BASE_011.copy()

    def signature(self) -> tuple:
        """Ce qui doit changer pour que les mesures du projet soient recalculées.

        Sert aussi à invalider les figures déjà rendues.
        """
        f = self.fichier_mesures
        return (self.meta.get("modifie"), f.stat().st_mtime_ns if f.exists() else 0)

    def mesures(self) -> pd.DataFrame:
        """Toutes les mesures du projet (base + imports), une ligne par (lignée, condition, lot)."""
        signature = self.signature()
        en_cache = _CACHE_MESURES.get(self.id)
        if en_cache is not None and en_cache[0] == signature:
            return en_cache[1].copy()

        noms = self.registre.noms
        morceaux = [d for d in (self._mesures_base(), self._mesures_fichier()) if len(d)]
        if not morceaux:
            d = pd.DataFrame(columns=["lignee", "condition"] + list(noms) + colonnes_metriques()
                             + ["n_puits", "tox", "tox_sd_tech", "source", "lot"])
        else:
            d = pd.concat(morceaux, ignore_index=True)
            for nom in noms:
                if nom not in d.columns:
                    d[nom] = None
        _CACHE_MESURES[self.id] = (signature, d)
        return d.copy()

    def lignees(self) -> list[str]:
        d = self.mesures()
        return sorted(d["lignee"].dropna().unique().tolist()) if len(d) else []

    def conditions(self, metrique: str = "auc_norm", lignee: str | None = None) -> tuple[pd.DataFrame, dict]:
        """Table de travail du modèle pour une lignée : colonnes ``y``, ``tox``, paramètres, bruit."""
        d = self.mesures()
        if lignee:
            d = d[d["lignee"] == lignee]
        d = d.copy().reset_index(drop=True)
        if not len(d):
            return d, {"y": 0.10, "tox": 0.10}
        col_y, col_sd = f"y_{metrique}", f"y_sd_tech_{metrique}"
        if col_y not in d.columns:
            raise ValueError(f"métrique « {metrique} » absente des mesures du projet")
        d["y"] = pd.to_numeric(d[col_y], errors="coerce")
        d["y_sd_tech"] = pd.to_numeric(d.get(col_sd, 0.0), errors="coerce").fillna(0.0)
        d = d[d["y"].notna() & pd.to_numeric(d["tox"], errors="coerce").notna()].reset_index(drop=True)
        d["tox"] = pd.to_numeric(d["tox"], errors="coerce")
        d["n_puits"] = pd.to_numeric(d["n_puits"], errors="coerce").fillna(1).clip(lower=1)
        return d, _sd_technique(d, metrique)

    def ajouter_mesures(self, nouvelles: pd.DataFrame) -> int:
        """Ajoute des conditions mesurées au fichier du projet."""
        if not len(nouvelles):
            return 0
        anciennes = self._mesures_fichier()
        tout = pd.concat([anciennes, nouvelles], ignore_index=True) if len(anciennes) else nouvelles.copy()
        self.dossier.mkdir(parents=True, exist_ok=True)
        tout.to_csv(self.fichier_mesures, index=False)
        self.meta["n_imports"] = int(self.meta.get("n_imports", 0)) + 1
        self.sauver()
        return int(len(nouvelles))

    def supprimer_lot(self, lot: str) -> int:
        d = self._mesures_fichier()
        if not len(d):
            return 0
        reste = d[d["lot"].astype(str) != str(lot)]
        n = len(d) - len(reste)
        reste.to_csv(self.fichier_mesures, index=False)
        return int(n)

    # ---- bilans de plaques et dernière proposition -------------------------------------------------
    # Deux fichiers JSON à côté des mesures. La proposition sert à comparer, à l'import suivant, ce
    # que le modèle avait prédit à ce que la plaque a mesuré ; les bilans gardent l'historique de la
    # campagne (ils survivent à un redémarrage du serveur).
    @property
    def fichier_bilans(self) -> Path:
        return self.dossier / "bilans.json"

    @property
    def fichier_proposition(self) -> Path:
        return self.dossier / "proposition.json"

    def bilans(self) -> list[dict]:
        # Relu à chaque réponse de l'état : le fichier pèse vite 100 ko et plus. On ne le relit que
        # s'il a changé (taille et date), et on rend toujours la même liste tant qu'il n'a pas bougé.
        f = self.fichier_bilans
        try:
            s = f.stat()
        except OSError:
            return []
        cle = (str(f), s.st_mtime_ns, s.st_size)
        en_cache = _CACHE_BILANS.get(cle[0])
        if en_cache is not None and en_cache[0] == cle[1:]:
            return en_cache[1]
        try:
            donnees = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        _CACHE_BILANS[cle[0]] = (cle[1:], donnees)
        return donnees

    def ajouter_bilan(self, bilan: dict) -> None:
        tout = [b for b in self.bilans() if b.get("id") != bilan.get("id")]
        tout.append(bilan)
        self.dossier.mkdir(parents=True, exist_ok=True)
        self.fichier_bilans.write_text(json.dumps(tout, ensure_ascii=False), encoding="utf-8")

    def supprimer_bilans_du_lot(self, lot: str) -> int:
        tout = self.bilans()
        reste = [b for b in tout if str(b.get("lot")) != str(lot)]
        if len(reste) != len(tout):
            self.fichier_bilans.write_text(json.dumps(reste, ensure_ascii=False), encoding="utf-8")
        return len(tout) - len(reste)

    def sauver_proposition(self, proposition: dict) -> None:
        self.dossier.mkdir(parents=True, exist_ok=True)
        self.fichier_proposition.write_text(json.dumps(proposition, ensure_ascii=False), encoding="utf-8")

    def proposition(self) -> dict | None:
        try:
            return json.loads(self.fichier_proposition.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    # ---- résumé ---------------------------------------------------------------------------------
    def resume(self) -> dict:
        d = self.mesures()
        registre = self.registre
        lots = sorted({str(x) for x in d["lot"].dropna().unique()}) if len(d) else []
        return {
            "id": self.id, "nom": self.nom, "description": self.meta.get("description", ""),
            "source": self.source, "defaut": self.est_defaut,
            "cree": self.meta.get("cree"), "modifie": self.meta.get("modifie"),
            "metrique": self.meta.get("metrique", "auc_norm"),
            "n_mesures": int(len(d)), "n_conditions_definies": len(self.conditions_definies),
            "lignees": self.lignees(), "lots": lots,
            "parametres_varies": [n for n in registre.noms
                                  if len(registre.valeurs_distinctes(d, n)) >= 2],
            "parametres_personnalises": [P.en_dict(p) for p in registre.personnalises()],
            "formulation_base": self.formulation_base,
            "n_formulation_base": len(self.formulation_base),
            "classeurs": self.classeurs(),
            "design": self.conditions_du_design(),
        }


# ---------------------------------------------------------------------------------------------------
#  registre
# ---------------------------------------------------------------------------------------------------
def _meta_defaut() -> dict:
    return {
        "id": ID_DEFAUT,
        "nom": "Démo — effet du tampon (données simulées)",
        "description": "72 conditions de tampon (acétate et citrate, plan space-filling sur le pH et la concentration) sur HeLa, IHH et MDA-MB-231, avec des mesures SIMULÉES (aucune donnée réelle). "
                       "Lipides SM-102 / DSPC / cholestérol / DMG-PEG2000 (50 : 10 : 38,5 : 1,5), "
                       "constants : seuls l'espèce, le pH et la molarité du tampon varient.",
        "source": "etape_01_1",
        "cree": "2026-10-01",
        "metrique": "auc_norm",
        "conditions_definies": [],
        "design": None,
    }


def _charger(dossier: Path) -> Projet | None:
    f = dossier / "projet.json"
    if not f.is_file():
        return None
    try:
        meta = json.loads(f.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    meta.setdefault("id", dossier.name)
    return Projet(dossier, meta)


def assurer_defaut() -> Projet:
    """Crée le projet par défaut s'il n'existe pas encore."""
    d = DOSSIER / ID_DEFAUT
    p = _charger(d)
    if p is None:
        p = Projet(d, _meta_defaut())
        p.sauver()
    return p


def lister() -> list[dict]:
    with _verrou:
        DOSSIER.mkdir(parents=True, exist_ok=True)
        assurer_defaut()
        out = []
        for d in sorted(DOSSIER.iterdir()):
            if not d.is_dir():
                continue
            p = _charger(d)
            if p is not None:
                out.append(p.resume())
    out.sort(key=lambda r: (not r["defaut"], r.get("modifie") or "", r["nom"]))
    return out


def ouvrir(projet_id: str) -> Projet:
    DOSSIER.mkdir(parents=True, exist_ok=True)
    if projet_id == ID_DEFAUT:
        return assurer_defaut()
    p = _charger(DOSSIER / str(projet_id))
    if p is None:
        raise KeyError(f"projet inconnu : {projet_id}")
    return p


def creer(nom: str, description: str = "", metrique: str = "auc_norm") -> Projet:
    """Nouveau projet **vide** : aucune mesure, à remplir depuis l'onglet 01."""
    nom = (nom or "").strip() or "Nouveau projet"
    with _verrou:
        DOSSIER.mkdir(parents=True, exist_ok=True)
        meta = {
            "id": _id_depuis_nom(nom), "nom": nom, "description": description.strip(),
            "source": "vide", "cree": dt.datetime.now().isoformat(timespec="seconds"),
            "metrique": metrique, "conditions_definies": [], "design": None,
        }
        p = Projet(DOSSIER / meta["id"], meta)
        p.sauver()
    return p


def _forcer(fonction, chemin, _erreur) -> None:
    """Retire l'attribut « lecture seule » puis réessaie.

    Sur Windows — et tout particulièrement dans un dossier synchronisé par OneDrive — un fichier
    fraîchement écrit peut refuser d'être effacé. Sans cela, la suppression d'un projet échoue avec
    un « Accès refusé » peu éclairant.
    """
    try:
        os.chmod(chemin, stat.S_IWRITE)
        fonction(chemin)
    except OSError:
        pass


def supprimer(projet_id: str) -> None:
    if projet_id == ID_DEFAUT:
        raise ValueError("le projet par défaut ne peut pas être supprimé")
    d = DOSSIER / str(projet_id)
    if not (d / "projet.json").is_file():
        raise KeyError(f"projet inconnu : {projet_id}")
    shutil.rmtree(d, onexc=_forcer)
    if d.exists():                           # un fichier verrouillé par un autre programme
        raise ValueError(f"le dossier du projet n'a pas pu être entièrement supprimé ({d.name}) : "
                         "un fichier est peut-être ouvert dans Excel ou en cours de synchronisation.")
