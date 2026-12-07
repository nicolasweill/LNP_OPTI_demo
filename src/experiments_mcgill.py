"""Protocole d'évaluation sans fuite pour le jeu expérimental McGill (étape 01).

Trois découpages, qui répondent chacun à une question de transfert :

* `concentration` — tenir une concentration lipidique entière en dehors de
  l'entraînement (6 plis). Les plis 0,3 mM et 20 mM sont des extrapolations,
  les quatre autres des interpolations.
* `cargo` — entraîner sur les LNP vides et tester sur les LNP-ARNm, puis
  l'inverse. Restreint à H₂O, seul milieu où les deux cargos existent.
* `tampon` — tenir un milieu aqueux entier en dehors de l'entraînement
  (3 plis). Restreint aux LNP-ARNm, seul cargo présent dans les trois milieux.

Garde-fous contre les fuites :

1. Les cibles et les grandeurs qui en dérivent (`stddev`,
   `particle_concentration`) ne peuvent jamais être des variables d'entrée —
   `verifier_absence_de_fuite` lève une exception sinon. En particulier
   PDI = (stddev / mean_size)², donc `mean_size` est interdit pour le PDI.
2. Tout le prétraitement (centrage-réduction) est dans un `Pipeline` ajusté
   sur le seul pli d'entraînement.
3. Les 5 réplicats d'un même groupe partent toujours ensemble du même côté
   du découpage, puisque les découpages portent sur la concentration, le
   cargo ou le tampon.
4. Le Q² est calculé contre la moyenne d'**entraînement**, pas celle du pli
   de test : c'est la seule référence que connaîtrait un utilisateur devant
   une condition nouvelle.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterator

import numpy as np
import pandas as pd
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import RBF, ConstantKernel, WhiteKernel
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LinearRegression, RidgeCV
from sklearn.neighbors import KNeighborsRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .data_mcgill import TARGETS, TARGET_LEAKS

#: grandeurs mesurées : jamais des variables d'entrée
MESURES = set(TARGETS) | {"stddev", "particle_concentration"}


# --------------------------------------------------------------------------
# modèles
# --------------------------------------------------------------------------


def _gp() -> GaussianProcessRegressor:
    noyau = ConstantKernel(1.0, (1e-3, 1e3)) * RBF(1.0, (1e-2, 1e2)) + WhiteKernel(
        1e-2, (1e-6, 1e1)
    )
    return GaussianProcessRegressor(kernel=noyau, normalize_y=True, random_state=0)


MODELES: dict[str, Callable[[], object]] = {
    "Moyenne d'entraînement": lambda: DummyRegressor(strategy="mean"),
    "Régression linéaire": lambda: Pipeline(
        [("ech", StandardScaler()), ("mod", LinearRegression())]
    ),
    "Ridge": lambda: Pipeline(
        [("ech", StandardScaler()), ("mod", RidgeCV(alphas=np.logspace(-3, 3, 25)))]
    ),
    "k plus proches voisins": lambda: Pipeline(
        [("ech", StandardScaler()), ("mod", KNeighborsRegressor(n_neighbors=5))]
    ),
    # n_jobs laissé à 1 : sur 100 échantillons, le coût de mise en place du
    # parallélisme dépasse largement le calcul, et l'importance par
    # permutation appelle `predict` des milliers de fois.
    "Forêt aléatoire": lambda: RandomForestRegressor(
        n_estimators=400, min_samples_leaf=2, random_state=0
    ),
    "Gradient boosting": lambda: GradientBoostingRegressor(
        n_estimators=300, max_depth=2, learning_rate=0.05, random_state=0
    ),
    "Processus gaussien": lambda: Pipeline(
        [("ech", StandardScaler()), ("mod", _gp())]
    ),
}


# --------------------------------------------------------------------------
# découpages
# --------------------------------------------------------------------------


@dataclass
class Decoupage:
    """Un protocole de test : son nom, son sous-ensemble, ses plis."""

    nom: str
    question: str
    filtre: Callable[[pd.DataFrame], pd.Series]
    colonne: str
    #: variables d'entrée sans variance dans l'entraînement de chaque pli
    constantes_en_train: list[str] = field(default_factory=list)

    def plis(self, d: pd.DataFrame) -> Iterator[tuple[str, np.ndarray, np.ndarray]]:
        sous = d[self.filtre(d)]
        for valeur in sorted(sous[self.colonne].unique()):
            test = sous.index[sous[self.colonne] == valeur]
            train = sous.index[sous[self.colonne] != valeur]
            if len(train) == 0 or len(test) == 0:
                continue
            yield str(valeur), np.asarray(train), np.asarray(test)


DECOUPAGES = {
    "concentration": Decoupage(
        nom="Nouvelle concentration (LOOCV)",
        question="prédire à une concentration lipidique jamais vue",
        filtre=lambda d: pd.Series(True, index=d.index),
        colonne="concentration_mM",
        constantes_en_train=[],
    ),
    "cargo": Decoupage(
        nom="Nouveau cargo",
        question="passer des LNP vides aux LNP-ARNm (et l'inverse), dans H₂O",
        filtre=lambda d: d["buffer"] == "H20",
        colonne="lnp_type",
        constantes_en_train=["cargo_mRNA"],
    ),
    "tampon": Decoupage(
        nom="Nouveau tampon (LOOCV)",
        question="prédire dans un milieu aqueux jamais vu, sur LNP-ARNm",
        filtre=lambda d: d["lnp_type"] == "mRNA",
        colonne="buffer",
        constantes_en_train=["buffer_H20", "buffer_Acetate", "buffer_Citrate"],
    ),
}

#: Découpage réservé à l'analyse d'importance, à ne pas confondre avec les
#: trois tests de transfert ci-dessus : tenir un réplicat à l'écart laisse le
#: modèle voir toutes les conditions, c'est donc un test facile. Mais c'est
#: le seul découpage où *toutes* les variables varient encore dans le pli de
#: test — condition nécessaire pour que l'importance par permutation ait un
#: sens. Dans un pli « nouvelle concentration », la concentration est
#: constante dans le test : la permuter ne change rien et son importance
#: mesurée serait nulle par construction.
DECOUPAGE_IMPORTANCE = Decoupage(
    nom="Réplicat tenu à l'écart",
    question="mesurer sur quoi le modèle s'appuie réellement",
    filtre=lambda d: pd.Series(True, index=d.index),
    colonne="replicate",
)


# --------------------------------------------------------------------------
# métriques
# --------------------------------------------------------------------------


def mae(y: np.ndarray, yhat: np.ndarray) -> float:
    return float(np.mean(np.abs(y - yhat)))


def q2_depuis_sommes(sse: float, sst: float) -> float:
    """Q² = 1 − SSE / SST, SST mesuré contre la moyenne d'entraînement."""
    return float("nan") if sst <= 0 else float(1.0 - sse / sst)


# --------------------------------------------------------------------------
# garde-fou
# --------------------------------------------------------------------------


def verifier_absence_de_fuite(cible: str, variables: list[str]) -> None:
    """Interdit toute variable d'entrée qui est, ou détermine, la cible."""
    interdites = MESURES | set(TARGET_LEAKS.get(cible, []))
    fautives = sorted(set(variables) & interdites)
    if fautives:
        raise ValueError(
            f"Fuite de données pour « {cible} » : "
            f"les variables {fautives} sont des mesures de sortie."
        )


# --------------------------------------------------------------------------
# boucle d'évaluation
# --------------------------------------------------------------------------


def evaluer(
    d: pd.DataFrame,
    variables: list[str],
    cibles: list[str] = TARGETS,
    decoupages: dict[str, Decoupage] | None = None,
    modeles: dict[str, Callable[[], object]] | None = None,
    nom_jeu: str = "original",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Évalue chaque (découpage × cible × modèle). Renvoie (résumé, par pli)."""
    decoupages = decoupages or DECOUPAGES
    modeles = modeles or MODELES

    lignes_resume, lignes_plis = [], []
    for cible in cibles:
        verifier_absence_de_fuite(cible, variables)
        dc = d.dropna(subset=[cible] + variables)

        for cle, dec in decoupages.items():
            plis = list(dec.plis(dc))
            for nom_modele, fabrique in modeles.items():
                sse = sst = 0.0
                erreurs: list[float] = []
                for nom_pli, i_tr, i_te in plis:
                    X_tr = dc.loc[i_tr, variables].to_numpy(float)
                    X_te = dc.loc[i_te, variables].to_numpy(float)
                    y_tr = dc.loc[i_tr, cible].to_numpy(float)
                    y_te = dc.loc[i_te, cible].to_numpy(float)

                    mod = fabrique()
                    mod.fit(X_tr, y_tr)
                    yhat = np.asarray(mod.predict(X_te), dtype=float)

                    sse += float(np.sum((y_te - yhat) ** 2))
                    sst += float(np.sum((y_te - y_tr.mean()) ** 2))
                    erreurs.extend(np.abs(y_te - yhat))
                    lignes_plis.append(
                        dict(
                            jeu=nom_jeu, cible=cible, decoupage=cle,
                            modele=nom_modele, pli=nom_pli,
                            n_test=len(y_te), mae=mae(y_te, yhat),
                            q2=q2_depuis_sommes(
                                float(np.sum((y_te - yhat) ** 2)),
                                float(np.sum((y_te - y_tr.mean()) ** 2)),
                            ),
                        )
                    )
                lignes_resume.append(
                    dict(
                        jeu=nom_jeu, cible=cible, decoupage=cle,
                        modele=nom_modele, n_plis=len(plis),
                        n_test=len(erreurs),
                        mae=float(np.mean(erreurs)), q2=q2_depuis_sommes(sse, sst),
                    )
                )
    return pd.DataFrame(lignes_resume), pd.DataFrame(lignes_plis)


def importance_variables(
    d: pd.DataFrame,
    variables: list[str],
    cible: str,
    nom_modele: str,
    cle_decoupage: str = "replicat",
    n_repetitions: int = 30,
    nom_jeu: str = "original",
) -> pd.DataFrame:
    """Importance par permutation, mesurée sur le pli de test, moyennée.

    Par défaut sur `DECOUPAGE_IMPORTANCE` (un réplicat tenu à l'écart) : voir
    le commentaire de cette constante pour la raison.
    """
    verifier_absence_de_fuite(cible, variables)
    dec = DECOUPAGE_IMPORTANCE if cle_decoupage == "replicat" else DECOUPAGES[cle_decoupage]
    dc = d.dropna(subset=[cible] + variables)

    cumul = []
    for nom_pli, i_tr, i_te in dec.plis(dc):
        X_tr = dc.loc[i_tr, variables].to_numpy(float)
        X_te = dc.loc[i_te, variables].to_numpy(float)
        y_tr = dc.loc[i_tr, cible].to_numpy(float)
        y_te = dc.loc[i_te, cible].to_numpy(float)

        mod = MODELES[nom_modele]()
        mod.fit(X_tr, y_tr)
        imp = permutation_importance(
            mod, X_te, y_te, n_repeats=n_repetitions,
            random_state=0, scoring="neg_mean_absolute_error",
        )
        for nom_var, moy in zip(variables, imp.importances_mean):
            cumul.append(
                dict(jeu=nom_jeu, cible=cible, decoupage=cle_decoupage,
                     modele=nom_modele, pli=nom_pli, variable=nom_var,
                     importance=float(moy))
            )
    return pd.DataFrame(cumul)
