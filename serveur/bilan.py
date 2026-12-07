"""Bilan d'une plaque mesurée : le modèle avait-il vu juste, la plaque est-elle fiable, qu'a-t-elle apporté ?

Appelé à chaque import d'une plaque (voir ``Session.enregistrer_mesures``). Trois volets.

1. **Prédit contre mesuré.** La proposition faite avant la plaque (``projets/<id>/proposition.json``)
   est comparée à ce qui a été mesuré. C'est une validation *prospective* : sur des conditions que le
   modèle n'avait jamais vues, avec les prédictions telles qu'elles étaient avant la mesure.
2. **Contrôle qualité.** Contrôles (Media, mRNA libre, pont), réplicats, effet de bord, semis. Elle dit
   si la plaque est fiable *avant* de l'interpréter.
3. **Apport.** Photo du modèle avant et après l'import : meilleure condition, incertitude moyenne sur
   l'espace de conception, qualité en validation croisée, pente du modèle global.

Rien ici n'est bloquant : si le bilan échoue, l'import reste valide (l'erreur est notée).
"""
from __future__ import annotations

import datetime as dt
import uuid

import chemins  # noqa: F401
import numpy as np
import pandas as pd

import modeles_io
import modeles_litterature as ML
from bo_config import METRIQUES

Z90 = 1.645                                   # |z| de l'intervalle à 90 %
SURPRISE = 2.0                                # |z| au-delà duquel une condition est une « surprise »
#: noms lisibles des contrôles (étiquettes de l'application)
NOM_CONTROLE = {"Media": "Media", "MRN": "mRNA libre", "REF": "LNP de référence (pont)",
                "H2O": "LNP dans l'eau", **{v: v for v in modeles_io.CONTROLES.values()}}
#: seuils du contrôle qualité : (attention, problème)
SEUIL_CV_MEDIA = (0.20, 0.35)                 # CV de la croissance des puits Media
SEUIL_Z_PRIME = (0.5, 0.0)                    # en dessous : attention ; en dessous de 0 : problème
SEUIL_REPLICATS = (1.5, 2.5)                  # écart-type poolé mesuré / supposé
SEUIL_PONT = (1.0, 2.0)                       # dérive du pont, en multiples de sd_lot
SEUIL_SEMIS = (0.10, 0.25)                    # part de puits dont le semis est suspect


def _f(x):
    """Flottant JSON : ``None`` pour tout ce qui n'est pas un nombre fini."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def nettoyer(o):
    """Convertit récursivement un résultat en types JSON (NaN -> None, numpy -> Python)."""
    if isinstance(o, dict):
        return {str(k): nettoyer(v) for k, v in o.items()}
    if isinstance(o, np.ndarray):
        return nettoyer(o.tolist())
    if isinstance(o, (list, tuple)):
        return [nettoyer(v) for v in o]
    if isinstance(o, (np.bool_, bool)):
        return bool(o)
    if isinstance(o, (np.integer, int)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        return _f(o)
    if o is None or isinstance(o, str):
        return o
    if isinstance(o, (pd.Timestamp, dt.datetime, dt.date)):
        return str(o)
    return str(o)


# ---------------------------------------------------------------------------------------------------
#  avant / après : photo du modèle
# ---------------------------------------------------------------------------------------------------
def _pente(modele) -> dict | None:
    """Pente du modèle global (modèles de la littérature) et son incertitude, sinon ``None``."""
    try:
        h = modele.hyperparametres()
    except Exception:
        return None
    cle = next((k for k in h if str(k).startswith("pente_global_a_posteriori")), None)
    if cle is None:
        return None
    return {"valeur": _f(h[cle]), "sd": _f(h.get("pente_sd_a_posteriori"))}


N_CARTE_2D, N_CARTE_1D = 25, 61               # points par axe des cartes avant / après


def _valeurs_axe(s, a: str, n: int) -> np.ndarray:
    """Points d'un axe continu : l'étendue des mesures, ou les bornes du registre si l'axe est constant."""
    p = s.registre.par_nom[a]
    v = pd.to_numeric(s.cond[a], errors="coerce").dropna() if a in s.cond.columns else pd.Series(dtype=float)
    lo, hi = (float(v.min()), float(v.max())) if len(v) else (0.0, 0.0)
    if not hi > lo:
        lo, hi = (float(p.bornes[0]), float(p.bornes[1])) if p.bornes else (0.0, 1.0)
    return np.geomspace(max(lo, 1e-9), hi, n) if p.type == "log" else np.linspace(lo, hi, n)


def _plan_carte(s, axes: list[str]) -> dict | None:
    """Grille des cartes avant / après : deux axes continus au plus, une carte par valeur d'un axe catégoriel.

    La grille est construite **une fois**, avant la plaque, puis évaluée par le modèle avant et après :
    c'est ce qui rend la différence de deux cartes comparable, point pour point.
    """
    reg, cond = s.registre, s.cond
    axes = [a for a in axes if a in reg.par_nom]

    def varie(a):
        return len(reg.valeurs_distinctes(cond, a)) >= 2

    num = sorted([a for a in axes if reg.par_nom[a].numerique], key=lambda a: not varie(a))
    if not num:
        return None
    x, y = num[0], (num[1] if len(num) > 1 else None)
    cats = [a for a in axes if not reg.par_nom[a].numerique and varie(a)]
    cat = cats[0] if cats else None
    categories = [str(v) for v in reg.valeurs_distinctes(cond, cat)] if cat else [None]

    base = {}
    for n in reg.noms:                         # le reste de la formulation : valeur la plus fréquente
        col = cond[n].dropna() if n in cond.columns else pd.Series(dtype=object)
        base[n] = col.mode().iloc[0] if len(col) else reg.par_nom[n].defaut
    xs = _valeurs_axe(s, x, N_CARTE_2D if y else N_CARTE_1D)
    ys = _valeurs_axe(s, y, N_CARTE_2D) if y else np.array([np.nan])
    gx, gy = np.meshgrid(xs, ys)
    dfs = {}
    for c in categories:
        d = pd.DataFrame({n: [base[n]] * gx.size for n in reg.noms})
        d[x] = gx.ravel()
        if y:
            d[y] = gy.ravel()
        if cat:
            d[cat] = c
        dfs[c] = d
    return {"x": x, "y": y, "cat": cat, "categories": categories, "xs": xs, "ys": ys, "dfs": dfs}


def _predire_carte(modele, plan: dict) -> dict:
    """{catégorie -> {mu, sd}} : tableaux (ny, nx) du TE prédit et de son incertitude."""
    out = {}
    forme = (len(plan["ys"]), len(plan["xs"]))
    for c, d in plan["dfs"].items():
        p = modele.predire(d)
        out[c] = {"mu": p["mu"].to_numpy().reshape(forme), "sd": p["sd"].to_numpy().reshape(forme)}
    return out


def _photo(s, nom: str, cand: pd.DataFrame | None = None, carte: dict | None = None,
           axes: list[str] | None = None) -> dict:
    """Ce qu'on sait du modèle ``nom`` à cet instant. ``cand`` et ``carte`` : grilles de comparaison, à garder."""
    espace, modele, _ = s.modele_de(nom)
    if cand is None:
        cand = espace.candidats()
        if len(cand) > 1200:                  # vectorisé et rapide en dessous de 1500 points
            cand = cand.sample(1200, random_state=0).reset_index(drop=True)
    p = modele.predire(cand)
    if carte is None:
        carte = _plan_carte(s, axes or list(s.axes))
    pred_carte = _predire_carte(modele, carte) if carte else None
    rs = s.validation_de(nom)[1].set_index("grandeur")
    meilleur, ref = modele.meilleur_faisable()
    cond = s.cond
    faisables = cond[pd.to_numeric(cond["tox"], errors="coerce") <= s.cfg_obj.seuil_tox]
    return {
        "modele": nom, "cand": cand, "carte": carte, "pred_carte": pred_carte,
        "n_conditions": int(len(cond)),
        "sd_te": _f(p["sd"].mean()), "sd_tox": _f(p["sd_tox"].mean()),
        "q2": {g: _f(rs.loc[g, "Q2_LOO"]) for g in rs.index},
        "mae": {g: _f(rs.loc[g, "MAE_LOO"]) for g in rs.index},
        "meilleur_te": _f(meilleur),
        "meilleure_condition": s.registre.resume_condition(ref, tuple(s.axes)) if ref is not None else "",
        "meilleur_mesure": _f(faisables["y"].max()) if len(faisables) else None,
        "pente": _pente(modele),
        "moyenne_y": _f(cond["y"].mean()), "moyenne_tox": _f(pd.to_numeric(cond["tox"], errors="coerce").mean()),
        "sd_tech": {k: _f(v) for k, v in s.sd_tech.items()},
    }


def instantane(s) -> dict | None:
    """Photo « avant » : à prendre **avant** d'ajouter les mesures de la plaque."""
    if not s.pret:
        return None
    prop = s.proposition_enregistree() or {}
    nom = prop.get("modele") or ML.LOCAL
    if nom not in s.modeles_disponibles():
        nom = ML.LOCAL
    return _photo(s, nom, axes=prop.get("axes"))


# ---------------------------------------------------------------------------------------------------
#  1 · prédit contre mesuré
# ---------------------------------------------------------------------------------------------------
def _egal(a, b, numerique: bool) -> bool:
    if numerique:
        try:
            return bool(np.isclose(float(a), float(b), rtol=2e-3, atol=1e-6))
        except (TypeError, ValueError):
            return False
    return str(a) == str(b)


def _apparier(s, nouvelles: pd.DataFrame, prop: pd.DataFrame, axes: list[str]) -> dict[int, int]:
    """{ligne mesurée -> ligne proposée} : mêmes valeurs sur chaque axe de la proposition."""
    reg = s.registre
    axes = [a for a in axes if a in prop.columns and a in nouvelles.columns]
    if not axes:
        return {}
    pris, out = set(), {}
    for i, m in nouvelles.reset_index(drop=True).iterrows():
        for j, p in prop.iterrows():
            if j in pris:
                continue
            if all(_egal(m[a], p[a], reg.par_nom[a].numerique) for a in axes):
                out[i] = j
                pris.add(j)
                break
    return out


def _stats(err: np.ndarray, z: np.ndarray, pred: np.ndarray, obs: np.ndarray, ref: float | None) -> dict:
    n = int(len(err))
    if n == 0:
        return {"n": 0}
    sse = float((err ** 2).sum())
    sst = float(((obs - ref) ** 2).sum()) if ref is not None else None
    rho = None
    if n >= 5 and np.std(pred) > 1e-12 and np.std(obs) > 1e-12:
        rho = _f(pd.Series(pred).corr(pd.Series(obs), method="spearman"))
    return {"n": n, "mae": _f(np.abs(err).mean()), "biais": _f(err.mean()),
            "couverture": _f((np.abs(z) <= Z90).mean()), "z_abs": _f(np.abs(z).mean()),
            "rho": rho, "q2": _f(1 - sse / sst) if sst and sst > 1e-12 else None}


def _prospectif(s, nouvelles: pd.DataFrame, prop_enreg: dict | None, avant: dict | None) -> tuple[dict, list]:
    """Comparaison des conditions mesurées à ce que le modèle en prédisait avant la plaque."""
    nouvelles = nouvelles.reset_index(drop=True)
    vide = {"disponible": False, "n_proposees": 0, "n_appariees": 0,
            "n_hors_proposition": int(len(nouvelles)), "non_mesurees": [], "globale": {}, "par_role": [],
            "conditions": [], "surprises": []}
    if not prop_enreg or not prop_enreg.get("prop"):
        return vide, []
    prop = pd.DataFrame(prop_enreg["prop"])
    lignee = str(nouvelles["lignee"].iloc[0]) if "lignee" in nouvelles.columns and len(nouvelles) else None
    if prop_enreg.get("lignee") and lignee and prop_enreg["lignee"] != lignee:
        return {**vide, "autre_lignee": prop_enreg["lignee"]}, []
    axes = prop_enreg.get("axes") or list(s.axes)
    lien = _apparier(s, nouvelles, prop, axes)
    metrique = s.cfg_obj.metrique
    col_y = f"y_{metrique}"
    sd_lot, sd_lot_tox = s.cfg_obj.sd_lot, s.cfg_obj.sd_lot_tox
    sd_tech = (avant or {}).get("sd_tech") or s.sd_tech
    sd_te, sd_tx = sd_tech.get("y") or 0.1, sd_tech.get("tox") or 0.1
    ref = (avant or {}).get("moyenne_y")

    lignes = []
    for i, j in lien.items():
        m, p = nouvelles.iloc[i], prop.iloc[j]
        n = max(float(m.get("n_puits") or 1), 1.0)
        # incertitude d'une NOUVELLE observation : modèle + bruit de lot + bruit technique
        tot_te = float(np.sqrt(float(p["sd"]) ** 2 + sd_lot ** 2 + sd_te ** 2 / n))
        tot_tx = float(np.sqrt(float(p["sd_tox"]) ** 2 + sd_lot_tox ** 2 + sd_tx ** 2 / n))
        y, tox = float(m[col_y]), float(m["tox"])
        lignes.append({
            "id": str(p["id"]), "role": str(p["role"]), "condition": str(m.get("condition", "")),
            "resume": s.registre.resume_condition(p.to_dict(), tuple(axes)),
            "mu": float(p["mu"]), "sd": float(p["sd"]), "y": y, "err": y - float(p["mu"]),
            "z": (y - float(p["mu"])) / tot_te, "sd_total": tot_te,
            "mu_tox": float(p["mu_tox"]), "sd_tox": float(p["sd_tox"]), "tox": tox,
            "err_tox": tox - float(p["mu_tox"]), "z_tox": (tox - float(p["mu_tox"])) / tot_tx,
            "sd_total_tox": tot_tx, "n_puits": int(n),
        })
    d = pd.DataFrame(lignes)

    def groupe(t: pd.DataFrame) -> dict:
        if not len(t):
            return {"TE": {"n": 0}, "tox": {"n": 0}}
        return {
            "TE": _stats(t["err"].to_numpy(), t["z"].to_numpy(), t["mu"].to_numpy(), t["y"].to_numpy(), ref),
            "tox": _stats(t["err_tox"].to_numpy(), t["z_tox"].to_numpy(), t["mu_tox"].to_numpy(),
                          t["tox"].to_numpy(), (avant or {}).get("moyenne_tox")),
        }

    par_role = []
    for role, t in (d.groupby("role") if len(d) else []):
        g = groupe(t)
        par_role.append({"role": role, "n": int(len(t)), "mae": g["TE"].get("mae"), "z_abs": g["TE"].get("z_abs"),
                         "y_moyen": _f(t["y"].mean()), "y_max": _f(t["y"].max()), "mu_moyen": _f(t["mu"].mean())})
    surprises = [r["id"] for r in lignes if abs(r["z"]) > SURPRISE or abs(r["z_tox"]) > SURPRISE]
    mesurees = {str(prop.iloc[j]["id"]) for j in lien.values()}
    non_mesurees = [{"id": str(r["id"]), "role": str(r["role"])} for _, r in prop.iterrows()
                    if str(r["id"]) not in mesurees]
    res = {
        "disponible": True, "date_proposition": prop_enreg.get("date"), "modele": prop_enreg.get("modele"),
        "n_proposees": int(len(prop)), "n_appariees": int(len(lien)),
        "n_hors_proposition": int(len(nouvelles) - len(lien)), "non_mesurees": non_mesurees,
        "globale": groupe(d), "par_role": par_role, "conditions": lignes, "surprises": surprises,
    }
    return res, lignes


# ---------------------------------------------------------------------------------------------------
#  2 · contrôle qualité
# ---------------------------------------------------------------------------------------------------
def _niveau(valeur: float | None, seuils: tuple[float, float], plus_haut_est_pire: bool = True) -> str:
    if valeur is None:
        return "inconnu"
    a, p = seuils
    if plus_haut_est_pire:
        return "ok" if valeur <= a else ("attention" if valeur <= p else "probleme")
    return "ok" if valeur >= a else ("attention" if valeur >= p else "probleme")


def _qc(s, puits: pd.DataFrame, nouvelles: pd.DataFrame, avant: dict | None, avertissements: list[str]) -> dict:
    metrique = s.cfg_obj.metrique
    col_y = METRIQUES[metrique][0]
    p = puits.copy()
    ctrl = p[p["role"] == "controle"]
    controles = []
    for nom, t in ctrl.groupby("condition"):
        y = pd.to_numeric(t[col_y], errors="coerce").dropna()
        g = pd.to_numeric(t["croissance"], errors="coerce").dropna()
        controles.append({
            "controle": NOM_CONTROLE.get(str(nom), str(nom)), "code": str(nom), "n": int(len(t)),
            "y_moyen": _f(y.mean()) if len(y) else None, "y_sd": _f(y.std()) if len(y) > 1 else None,
            "croissance": _f(g.mean()) if len(g) else None,
            "croissance_cv": _f(g.std() / g.mean()) if len(g) > 1 and g.mean() else None,
            "tox": _f(pd.to_numeric(t["tox"], errors="coerce").mean()),
        })
    par_code = {c["code"]: c for c in controles}
    indic = []

    def ajouter(cle, valeur, niveau, detail=""):
        indic.append({"id": cle, "valeur": _f(valeur), "niveau": niveau, "detail": detail})

    # --- Media : croissance de référence de la toxicité
    media = par_code.get("Media") or par_code.get("MED")
    if media and media["croissance_cv"] is not None:
        ajouter("media_cv", media["croissance_cv"], _niveau(media["croissance_cv"], SEUIL_CV_MEDIA),
                f"{media['n']} puits")
    else:
        ajouter("media_cv", None, "inconnu", "moins de 2 puits")

    # --- fenêtre du test : pont contre mRNA libre (Z′)
    ref_c, mrn = par_code.get("REF"), par_code.get("MRN")
    z_prime = None
    if ref_c and mrn and ref_c["n"] >= 3 and mrn["n"] >= 3 and ref_c["y_sd"] is not None and mrn["y_sd"] is not None:
        ecart = abs(ref_c["y_moyen"] - mrn["y_moyen"])
        z_prime = 1 - 3 * (ref_c["y_sd"] + mrn["y_sd"]) / ecart if ecart > 1e-9 else None
    ajouter("z_prime", z_prime, _niveau(z_prime, SEUIL_Z_PRIME, plus_haut_est_pire=False),
            "pont contre mRNA libre" if z_prime is not None else "il faut ≥ 3 puits de pont et de mRNA libre")

    # --- dérive du pont par rapport aux plaques précédentes
    lignee = str(nouvelles["lignee"].iloc[0]) if "lignee" in nouvelles.columns and len(nouvelles) else None
    precedents = [b for b in s.projet.bilans() if (b.get("qc") or {}).get("pont_y") is not None
                  and b.get("lignee") == lignee]
    pont = ref_c["y_moyen"] if ref_c else None
    if pont is not None and precedents:
        derive = pont - float(np.mean([b["qc"]["pont_y"] for b in precedents]))
        rel = abs(derive) / max(s.cfg_obj.sd_lot, 1e-9)
        ajouter("pont_derive", derive, _niveau(rel, SEUIL_PONT), f"{len(precedents)} plaque(s) précédente(s)")
    else:
        ajouter("pont_derive", None, "inconnu",
                "pas de pont mesuré" if pont is None else "aucune plaque précédente avec un pont")

    # --- bruit entre réplicats
    col_sd = f"y_sd_tech_{metrique}"
    rep = nouvelles[nouvelles["n_puits"] > 1] if len(nouvelles) else nouvelles
    sd_mesure = None
    if len(rep) and col_sd in rep.columns:
        s2 = pd.to_numeric(rep[col_sd], errors="coerce").dropna() ** 2
        sd_mesure = float(np.sqrt(s2.mean())) if len(s2) else None
    sd_suppose = ((avant or {}).get("sd_tech") or s.sd_tech).get("y")
    ratio = sd_mesure / sd_suppose if sd_mesure is not None and sd_suppose else None
    ajouter("replicats", sd_mesure, _niveau(ratio, SEUIL_REPLICATS),
            f"supposé {sd_suppose:.2f}" if sd_suppose else "")

    # --- effet de bord : écart des puits de bord à leur condition, comparé à l'intérieur
    exp = p[p["role"] == "experimental"].copy()
    exp["y"] = pd.to_numeric(exp[col_y], errors="coerce")
    exp = exp.dropna(subset=["y"])
    exp["res"] = exp["y"] - exp.groupby("condition")["y"].transform("mean")
    bord = exp["ligne"].isin(["A", "H"]) | exp["colonne"].isin([1, 12])
    diff, niveau_bord = None, "inconnu"
    if bord.sum() >= 4 and (~bord).sum() >= 4:
        a, b = exp.loc[bord, "res"], exp.loc[~bord, "res"]
        diff = float(a.mean() - b.mean())
        se = float(np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b)))
        niveau_bord = "attention" if abs(diff) > 2 * se and abs(diff) > 0.05 else "ok"
    ajouter("effet_bord", diff, niveau_bord, f"{int(bord.sum())} puits de bord" if diff is not None else "trop peu de puits")

    # --- semis suspect
    if "semis_suspect" in p.columns and len(p):
        part = float(p["semis_suspect"].astype(bool).mean())
        ajouter("semis", part, _niveau(part, SEUIL_SEMIS), f"{int(p['semis_suspect'].astype(bool).sum())} puits")

    niveaux = [i["niveau"] for i in indic]
    niveau = "probleme" if "probleme" in niveaux else ("attention" if "attention" in niveaux else "ok")
    return {"controles": controles, "indicateurs": indic, "niveau": niveau, "pont_y": pont,
            "avertissements": list(avertissements or []), "n_puits": int(len(p))}


# ---------------------------------------------------------------------------------------------------
#  3 · apport
# ---------------------------------------------------------------------------------------------------
def _apport(s, avant: dict | None, pro: dict, nouvelles: pd.DataFrame) -> dict:
    if avant is None:
        return {"disponible": False}
    try:
        apres = _photo(s, avant["modele"], cand=avant["cand"], carte=avant.get("carte"))
    except ValueError:
        return {"disponible": False}
    seuil = s.cfg_obj.seuil_tox
    col_y = f"y_{s.cfg_obj.metrique}"
    nv = nouvelles[pd.to_numeric(nouvelles["tox"], errors="coerce") <= seuil]
    meilleur_nouveau = _f(nv[col_y].max()) if len(nv) else None
    ancien = avant.get("meilleur_mesure")
    battent = int((pd.to_numeric(nv[col_y], errors="coerce") > ancien).sum()) if ancien is not None and len(nv) else None

    def delta(a, b):
        return None if a is None or b is None else b - a

    def red(a, b):
        return None if not a or b is None else (a - b) / a

    return {
        "_apres": apres,                      # photo « après », pour les cartes (retirée par calculer)
        "disponible": True, "modele": avant["modele"],
        "meilleur_te": {"avant": avant["meilleur_te"], "apres": apres["meilleur_te"],
                        "gain": delta(avant["meilleur_te"], apres["meilleur_te"]),
                        "condition": apres["meilleure_condition"]},
        "meilleur_mesure": {"avant": ancien, "nouveau": meilleur_nouveau, "gain": delta(ancien, meilleur_nouveau),
                            "n_battent": battent, "n_faisables": int(len(nv)), "n_total": int(len(nouvelles))},
        "incertitude": {"te": {"avant": avant["sd_te"], "apres": apres["sd_te"], "reduction": red(avant["sd_te"], apres["sd_te"])},
                        "tox": {"avant": avant["sd_tox"], "apres": apres["sd_tox"], "reduction": red(avant["sd_tox"], apres["sd_tox"])}},
        "q2": {g: {"avant": avant["q2"].get(g), "apres": apres["q2"].get(g)} for g in apres["q2"]},
        "mae": {g: {"avant": avant["mae"].get(g), "apres": apres["mae"].get(g)} for g in apres["mae"]},
        "pente": ({"avant": avant["pente"], "apres": apres["pente"]} if avant.get("pente") and apres.get("pente") else None),
        "n_conditions": {"avant": avant["n_conditions"], "apres": apres["n_conditions"]},
    }


# ---------------------------------------------------------------------------------------------------
#  cartes avant / après
# ---------------------------------------------------------------------------------------------------
def _cartes(s, avant: dict, apres: dict, nouvelles: pd.DataFrame, pro: dict) -> dict | None:
    """Prédictions du TE avant et après la plaque sur la même grille, et points mesurés.

    Stockées dans le bilan (tableaux arrondis) : la figure se redessine sans modèle, donc aussi après
    un redémarrage du serveur.
    """
    plan, pa, pb = avant.get("carte"), avant.get("pred_carte"), apres.get("pred_carte")
    if not plan or not pa or not pb:
        return None
    col_y = f"y_{s.cfg_obj.metrique}"
    roles = {str(c["condition"]): c["role"] for c in (pro.get("conditions") or [])}
    cle = lambda c: "" if c is None else str(c)
    points = []
    for _, r in nouvelles.iterrows():
        c = cle(r[plan["cat"]]) if plan["cat"] else ""
        if c not in {cle(k) for k in plan["categories"]}:
            continue
        points.append({"x": r.get(plan["x"]), "y": r.get(plan["y"]) if plan["y"] else None, "cat": c,
                       "te": r.get(col_y), "role": roles.get(str(r.get("condition")), "hors_proposition")})
    grilles = {cle(c): {"mu_avant": np.round(pa[c]["mu"], 4), "mu_apres": np.round(pb[c]["mu"], 4),
                        "sd_avant": np.round(pa[c]["sd"], 4), "sd_apres": np.round(pb[c]["sd"], 4)}
               for c in plan["categories"]}
    return {"x": plan["x"], "y": plan["y"], "cat": plan["cat"], "categories": [cle(c) for c in plan["categories"]],
            "xs": np.round(plan["xs"], 6), "ys": None if plan["y"] is None else np.round(plan["ys"], 6),
            "grilles": grilles, "points": points, "modele": avant["modele"]}


# ---------------------------------------------------------------------------------------------------
#  point d'entrée
# ---------------------------------------------------------------------------------------------------
def calculer(s, avant: dict | None, nouvelles: pd.DataFrame, puits: pd.DataFrame, avertissements: list[str],
             lot: str, source: str, nom_fichier: str | None) -> dict:
    """Bilan complet d'une plaque. À appeler une fois les mesures ajoutées et le modèle ré-ajusté."""
    prop_enreg = s.proposition_enregistree()
    lignee = str(nouvelles["lignee"].iloc[0]) if "lignee" in nouvelles.columns and len(nouvelles) else None
    pro, _ = _prospectif(s, nouvelles, prop_enreg, avant)
    qc = _qc(s, puits, nouvelles, avant, avertissements)
    # le modèle de la session est celui d'UNE lignée : l'apport n'a de sens que pour celle-là
    if lignee and lignee != s.parametres.get("lignee"):
        apport = {"disponible": False, "autre_lignee": lignee}
    else:
        apport = _apport(s, avant, pro, nouvelles)
    apres = apport.pop("_apres", None)
    try:
        cartes = _cartes(s, avant, apres, nouvelles, pro) if (avant and apres) else None
    except Exception:                         # les cartes sont un plus : jamais au prix du reste du bilan
        cartes = None
    return nettoyer({
        "cartes": cartes,
        "id": uuid.uuid4().hex[:10], "lot": lot, "source": source, "fichier": nom_fichier,
        "date": dt.datetime.now().isoformat(timespec="seconds"),
        "lignee": lignee,
        "metrique": s.cfg_obj.metrique, "seuil_tox": s.cfg_obj.seuil_tox, "sd_lot": s.cfg_obj.sd_lot,
        "n_conditions": int(len(nouvelles)),
        "prospectif": pro, "qc": qc, "apport": apport,
    })
