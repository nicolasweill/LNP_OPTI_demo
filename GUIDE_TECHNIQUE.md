# Guide technique

Application web locale d'apprentissage actif bayésien pour la formulation de LNP.
Elle propose la plaque suivante à partir des plaques déjà mesurées.

## Lancer

Utilisateur : double-clic sur `lancer.bat` (Windows) ou `lancer.sh` / `LNP-OPTI.desktop` (Linux), sans terminal.
Développeur : `python lancer.py`.

Les lanceurs (`lancer.bat` → `outils/demarrer.ps1`, `lancer.sh`) installent au premier démarrage, dans
`runtime/` (ignoré par git), l'outil `uv` (téléchargé depuis les releases d'Astral, somme SHA-256
vérifiée), un Python 3.12 privé (`runtime/python`) et un venv (`runtime/venv`) avec `requirements.txt`.
Rien n'est installé sur le système, aucun droit administrateur. Un fichier `runtime/bibliotheques.sha256`
mémorise l'empreinte de `requirements.txt` : modifier ce fichier réinstalle les bibliothèques au lancement
suivant. Désinstaller = supprimer `runtime/`. Un second double-clic sur le lanceur alors que l'application
tourne déjà rouvre simplement le navigateur (`deja_lance` dans `lancer.py`).

Distribution : `python outils/construire_zip.py` produit `dist/LNP-OPTI.zip` (dossier `LNP-OPTI/`, fins de
ligne LF pour `.sh`, CRLF pour `.bat`/`.ps1`, bit exécutable posé sur `lancer.sh`). Le workflow
`.github/workflows/release.yml` le construit et l'attache à la release quand on pousse un tag `v*`.
Le bouton « Download ZIP » de GitHub perd le bit exécutable : passer par la release.

Serveur `http://127.0.0.1:8765`. Options : `--port`, `--sans-navigateur`.
Dépendances : `numpy`, `pandas`, `scipy`, `scikit-learn`, `matplotlib`, `openpyxl`. Aucun framework web.

Le dépôt est autonome : les modules `bo_*` (moteur d'optimisation bayésienne) sont dans `bo/`, les
modules de traitement des mesures dans `src/`. `serveur/chemins.py` vérifie et pose `sys.path` ;
tous les autres modules l'importent en premier.

## Arborescence

```
LNP_OPTI/
  lancer.py              point d'entrée
  reinitialiser.py       efface les projets, remet le projet de démonstration à zéro
  generer_modeles.py     écrit les deux modèles Excel vierges de modeles/
  generer_exemples.py    écrit les classeurs pré-remplis de modeles/exemples/
  serveur/               tout le code métier
  bo/                    moteur d'optimisation bayésienne : processus gaussiens, acquisition, plan de plaque
  src/                   lecture des exports Incucyte, cinétique, jeux de la littérature
  donnees/               mesures SIMULÉES du projet par défaut, pentes et calibrations des modèles
  web/                   interface (HTML/CSS/JS sans dépendance)
  modeles/               modèles Excel distribués par l'application
  projets/               données : un dossier par projet
  cache_modeles/         modèles de la littérature entraînés (.joblib), régénérés si périmés
```

## Le serveur

Un module, une responsabilité.

| Module | Rôle |
|---|---|
| `chemins.py` | chemins du projet, mise en place de `sys.path` |
| `parametres.py` | registre des paramètres d'une condition ; types, unités, échelles |
| `projets.py` | persistance d'un projet ; agrégation des mesures |
| `modeles_io.py` | lecture et validation des deux modèles Excel (dont le design de plate) |
| `incucyte.py` | lecture des feuilles GCU / confluence ; calcul des métriques par puits |
| `espace_generique.py` | espace de conception et processus gaussien génériques |
| `modeles_litterature.py` | modèles entraînés sur la littérature, branchés sur le moteur |
| `moteur.py` | session : ajuste les modèles, choisit celui de la plate, la propose |
| `cartes_generiques.py` | figures matplotlib |
| `figures.py` | rendu PNG, cache |
| `bilan.py` | bilan d'une plaque mesurée : contrôle qualité, prédit contre mesuré, apport |
| `traduction.py` | français → anglais des textes des figures (même dictionnaire que l'interface) |
| `plaque_io.py` | classeur de la plaque proposée au format du modèle 02 ; version simulée |
| `app.py` | serveur HTTP, routes JSON |

## Les paramètres

`parametres.py` est la source unique. Chaque paramètre y est déclaré une fois.
Le modèle Excel, sa relecture, le choix des axes, le noyau du processus gaussien et les tableaux en
découlent.

Un `Parametre` porte : nom interne, libellé, groupe, type, unité, bornes ou choix, défaut, pas,
échelle, en-tête Excel.

Trois types.

* `categoriel` — un choix dans une liste. Encodé en indicatrices.
* `continu` — une grandeur réelle. Encodé tel quel.
* `log` — une grandeur réelle traitée en log10. Pour la concentration du tampon : 25 → 50 mM compte
  comme 50 → 100.

`echelle` est l'écart qui compte comme notable. Elle fixe l'échelle de longueur initiale du noyau.

L'utilisateur déclare ses propres paramètres dans le bloc libre du modèle 01. Tout en-tête inconnu
devient un paramètre de plein droit, préfixé `x_`. C'est ce qui rend l'outil générique.

## Les données d'un projet

```
projets/<id>/
  projet.json      métadonnées, formulation de base, design, paramètres déclarés
  mesures.csv      conditions importées
  bilans.json      bilan de chaque plaque importée
  proposition.json dernière plate proposée, avec ses prédictions
  classeurs/       classeurs Excel déposés, conservés tels quels
```

Le projet `demo-tampon` est particulier. Sa source vaut `etape_01_1`. Ses 72 conditions de tampon × 3 lignées
viennent de `donnees/te_puits.csv` (mesures simulées), lu en seule lecture. `mesures.csv` ne porte que les imports faits depuis
l'application. Effacer `mesures.csv` remet donc le projet à son état d'origine.

`Projet.mesures()` concatène la base et les imports. Le résultat est mis en cache, invalidé par
`Projet.signature()`.

Trois métriques d'efficacité sont calculées à chaque import, pas une seule : `auc_norm`,
`gcu_max_norm`, `gcu_max`. Changer de métrique ne demande donc pas de réimporter.

## Les deux modèles Excel

`modeles/01_base_formulation.xlsx` — une ligne de valeurs par défaut. S'applique à tout paramètre qui
n'est pas un axe actif. Bloc vert libre pour déclarer ses propres paramètres.

`modeles/02_incucyte_data_template.xlsx` — **le format unique** d'échange d'une plaque, en import
comme en export : trois feuilles, `GCU`, `Confluence` et `Plate design` (grille 8 × 12 des codes de
puits et tables de correspondance). Le design est donc lu en même temps que les mesures. Une feuille
d'instructions et un exemple de design l'accompagnent dans le modèle vierge.

Code de puits : `XXX-XXX-XXX`. Une position par paramètre qui varie sur la plaque, séparées par des
traits d'union. Chaque position est décrite par une table de correspondance dans la feuille de
design. La table porte la valeur brute, pas le libellé : c'est elle qui est relue.
Ce que le code ne mentionne pas vient de la formulation de base. Un code sans trait d'union est un
contrôle : `MED`, `MRN`, `REF`, `H2O`, `VID`. Exception : avec **une seule** position déclarée, un
code présent dans sa table est une condition. Tout autre code sans trait d'union est traité comme
un contrôle, avec un avertissement.

Le plan de plaque proposé (`/api/plan`) et l'export simulé (`/api/demo`) sont écrits dans ce même
format par `plaque_io.ecrire_classeur_plaque`. Le plan porte un design rempli et des feuilles de
mesure vides ; la version simulée porte aussi des mesures fictives. Les codes sont générés
(`A`, `B`, … par position) et les tables ne sont pas limitées à 12 lignes.

Les feuilles GCU et Confluence sont recopiées de `20261117_TE_data (1).xlsx` sans modification ; la
feuille Plate design est fabriquée depuis `design de plates.xlsx`. Contrôles : `Media` → `MED`,
`free mRNA` → `MRN`, LNP dans l'eau (20 mM et 300 µM, fusionnées) → `H2O`, `300 acetate` / `300 citrate`
→ `A-50-A` / `C-40-A` (même formulation que A5A et C4A, confirmé au laboratoire : l'application les
traite comme un réplicat de lot de ces deux conditions) et `20mM acetate` / `20mM citrate` → `VID`
(aucun équivalent dans le modèle ; leurs cinétiques restent dans les feuilles). Relues par l'application,
les valeurs par puits sont identiques à celles du notebook (88 puits sur IHH et MDA-MB-231, 85 sur HeLa).

Régénérer les modèles après avoir touché au registre :

```
python generer_modeles.py
```

## Lecture d'un export Incucyte

Les feuilles `GCU` et `Confluence` du modèle 02 sont lues par `PUT /api/plaque` (onglets 01 et 05),
qui lit aussi le design et enregistre les mesures. Dans chaque feuille, un en-tête puis un bloc par
pas de temps.

```
Time Stamp: | <date> | Elapsed: | <heures> | hours
(ligne vide)
(vide)      | 1 | 2 | ... | 12
A           | valeur | ...
...
H           | ...
```

Les rangées sont lues **par position**, pas par leur étiquette. Les puits entièrement vides sont
écartés, avec un avertissement.

Par condition, l'application agrège les réplicats : moyenne, écart-type technique, nombre de puits.

L'ancien import « brut » (`PUT /api/classeur`, `POST /api/importer`, sans design) existe encore côté
serveur mais plus aucun écran ne l'appelle.

## Le modèle

Deux processus gaussiens par lignée : un pour l'efficacité de transfection (log10), un pour la
toxicité. Noyau Matérn 5/2 ARD. `GaussianProcessRegressor` de scikit-learn.

Le modèle **local** n'apprend que des données du projet. Les modèles de la littérature (section
suivante) y ajoutent une moyenne a priori issue de la LNPDB.

Validation croisée « une condition laissée de côté » (LOO), indicateurs affichés à l'onglet 02 :
Q², MAE, couverture à 90 % (part des mesures dans l'intervalle prédit à 90 %) et |z| moyen
(erreur en unités d'incertitude annoncée, environ 0,8 si le modèle est bien calibré).

Le bruit d'observation est **connu et fixé**, pas ajusté :

```
var = sd_lot² + sd_tech² / n
```

`sd_lot` est la variation attendue entre deux productions identiques. Valeur par défaut 0,22 en
log10, mesurée à l'étape 01.1. C'est le réglage le plus lourd de l'application. Trop haut, le
processus gaussien conclut que rien ne varie. Trop bas, il prend le bruit de production pour du
signal.

## Les deux moteurs

`espace_generique.construire()` choisit.

* Si le projet ne fait varier que `espece`, `pH` et `molarite`, l'application utilise
  `bo_espace.EspaceConception` et `bo_gp.ModeleGP` de l'étape 05, **tels quels**. Les résultats sont
  alors identiques à ceux du notebook.
* Sinon, `EspaceGenerique` et `ModeleGPGenerique` prennent le relais, sur les mêmes principes.

L'acquisition est commune aux deux : `bo_acquisition.proposer`. Les deux modèles exposent
`predire`, `meilleur_faisable` et `avec_fantomes` — l'acquisition les appelle en canard.

## Les modèles de la littérature

Ce sont ceux de l'approche 2 (`05_bayesian_optimisation_globale.ipynb`, modules `bo2_*`), repris
sans modification par `modeles_litterature.py`. Un modèle global, entraîné sur la LNPDB et les lignes
in vitro du custom dataset, sert de moyenne a priori au processus gaussien local.

| Modèle | Principe |
|---|---|
| `lion_recalage` | arbres extrêmes sur variables LNPDB + empreintes LiON du lipide ionisable |
| `rf_ridge` | forêt aléatoire (variables LNPDB + chimie) + ridge local sur le tampon |
| `prior_effets` | pentes des rapports molaires issues d'une méta-analyse, sans arbre |

Le global prédit un **classement intra-publication** (z-score), jamais un niveau absolu. Une pente
`b` le recale sur les mesures locales ; elle est affichée avant et après les mesures.

**Ce que le global sait faire.** Il ne connaît que le lipide ionisable (SM-102, DLin-MC3-DMA,
ALC-0315), les rapports molaires et, pour `rf_ridge`, un terme linéaire sur le tampon. La LNPDB ne
renseigne jamais le pH ni la molarité : le global les ignore. Il ne prédit pas la toxicité (constante
+ résidus). `modeles_litterature.disponibilite()` refuse donc tout projet qui fait varier un autre
paramètre (TFR, FRR, N/P, helper…) ; la raison est affichée dans l'interface.

**Choix du modèle.** Deux réglages de session, `modele_evaluation` (onglet 02, ce dont on regarde la
validation) et `modele_plaque` (onglet 03, ce qui dessine la plate). `modele_plaque` vaut `local`
par défaut. Avec `auto`, `Session.meilleur_modele()` retient le plus fort Q² LOO sur le TE, le modèle
local à égalité (écart inférieur à 0,01).

**Axes lipidiques.** Tant que `modele_plaque` n'est pas `local` (donc à partir du moment où l'on
choisit Auto ou un modèle de la littérature à l'onglet 03), les axes `IL`, `pct_IL`, `pct_HL`,
`pct_PEG` sont proposables même si aucune mesure ne les fait varier. Le modèle local, lui, ne
reçoit que les axes qui varient dans les mesures (`Session.axes_locaux`).

**Données dont ces modèles dépendent.** Elles ne sont **pas distribuées** avec le dépôt (taille, licences) :
à déposer dans `donnees/litterature/`. Sans elles, les modèles `lion_recalage` et `rf_ridge` sont marqués
indisponibles et seul le modèle local reste utilisable.

| Donnée | Chemin | Utilisée par |
|---|---|---|
| LNPDB et empreintes LiON | `donnees/litterature/LNPDB_for_LiON/` (chemin posé dans `src/data_litterature.py`) | `lion_recalage`, `rf_ridge` |
| LNP Atlas, custom dataset | `donnees/litterature/` (`LNP_Atlas_additional_features_corrected.xlsx`, `custom_dataset_final.xlsx`) | `lion_recalage`, `rf_ridge` |
| Pentes de la méta-analyse | `donnees/priors_effets.json` (distribué) | `prior_effets` |
| Calibrations hors publication | `donnees/calibration_global_*_custom5_100.json` (distribuées) | `lion_recalage`, `rf_ridge` (recalculées si absentes, plusieurs minutes) |

Aucun checkpoint n'est distribué : les modèles sont **entraînés** par l'application (une fois, puis
gardés dans `cache_modeles/`). Quand `donnees/litterature/LNPDB_for_LiON` est absent,
`modeles_litterature.disponibilite()` marque `lion_recalage` et `rf_ridge` indisponibles, avec la
raison, et le mode Auto ne retient que les modèles restants : le dépôt seul fonctionne avec le modèle
local et l'a priori d'effets. Le cas où les jeux sont présents mais incomplets n'a pas été testé.

**Modèles entraînés gardés sur disque.** Le premier chargement d'un modèle global coûte environ 35 s :
LNPDB, descripteurs RDKit des 19 000 formulations, custom dataset, entraînement. Le modèle entraîné
(avec ses données préparées) est ensuite écrit dans `cache_modeles/` (`global_<modèle>_100_custom5.joblib`,
environ 30 à 50 Mo chacun) ; les lancements suivants le relisent en 1 à 2 s. Mesures : 38 s puis
1,8 s pour `lion_recalage`, mêmes résultats.

Le fichier porte une **signature** : taille et date des fichiers de données ci-dessus, du code
`bo2_*`, `data_litterature`, `data_augmentation`, `generalisation_centree`, `baseline_commune` et de
`modeles_litterature.py`, réglages du modèle, version de scikit-learn. Si l'une change, le fichier est
ignoré et le modèle est ré-entraîné puis réécrit. Une donnée modifiée sans changer de taille ni de
date ne serait pas détectée : pour forcer, supprimer `cache_modeles/`. `prior_effets`, sans arbre,
n'a rien à garder.

Seul l'état « de base » est gardé. Quand les lipides ont varié dans les mesures, la forêt est
ré-entraînée avec les lignes McGill (quelques secondes), sans écriture sur disque.

**Coûts.** Les modèles globaux sont aussi gardés en mémoire par processus. Les modèles de session sont
conservés tant que la lignée, les mesures, les axes, `sd_lot` et le seuil de toxicité ne changent
pas : bouger un curseur de plaque ne les ré-ajuste pas.

## Le bilan d'une plaque

À chaque import d'une plaque (`PUT /api/plaque`, hors aperçu), `bilan.py` répond à trois questions et
l'écran « Bilan de la plaque » (étape 05) les montre dans cet ordre.

1. **Contrôle qualité** — la plaque est-elle fiable ?
   * croissance des puits Media (CV) : c'est la référence de la toxicité ;
   * fenêtre du test, **Z′** entre le pont (`REF`) et le mRNA libre (`MRN`), calculé sur la métrique
     d'efficacité en log10 ;
   * dérive du pont par rapport aux plaques précédentes de la même lignée, en multiples de `sd_lot` ;
   * bruit entre réplicats (écart-type poolé) contre celui qu'on supposait avant la plaque ;
   * effet de bord (rangées A/H, colonnes 1/12 contre l'intérieur, sur les résidus à leur condition) ;
   * part de puits au semis suspect.
   Chaque indicateur est `ok`, `attention`, `probleme` ou `inconnu` ; le pire niveau donne le verdict
   (plaque fiable / à interpréter avec réserve / douteuse). Les seuils sont des constantes en tête de
   `bilan.py` ; ce sont des repères, pas des normes.
2. **Prédit contre mesuré** — le modèle avait-il vu juste ? La dernière plate proposée est gardée sur
   disque à la génération (`projets/<id>/proposition.json`, avec ses prédictions, ses axes et le
   modèle utilisé). À l'import, chaque condition mesurée est rapprochée de sa proposition par les
   **valeurs de ses axes** (les codes de puits sont regénérés, ils ne servent pas à l'appariement).
   Une plaque qui n'est pas celle qu'on avait proposée donne des conditions « hors proposition ».
   Comparaison **prospective** : MAE, biais, couverture à 90 %, |z| moyen, ρ de Spearman, Q² (contre la
   moyenne des mesures d'avant), pour le TE et la toxicité, puis par rôle. L'incertitude d'une nouvelle
   observation est celle du modèle plus le bruit de lot et le bruit technique. Une condition est une
   « surprise » au-delà de 2 incertitudes.
3. **Apport** — photo du modèle (celui qui a dessiné la plate) **avant** l'ajout des mesures, puis
   après : meilleur TE prédit, meilleur TE mesuré faisable et nombre de nouvelles conditions qui le
   battent, incertitude moyenne sur une **même grille** de conditions candidates (1 200 points au
   plus), Q² et MAE en validation croisée, pente du modèle global.

**Cartes avant / après** (figure `bilan_cartes`, sous l'apport). Où le modèle a changé d'avis : TE prédit
avant et après la plaque, différence (rouge : la prédiction a monté), changement d'incertitude (bleu :
le modèle est plus sûr), avec les conditions mesurées par-dessus (colorées par leur TE mesuré, sur la
même échelle que le fond). `_plan_carte` choisit les axes de la proposition : deux axes continus au
plus (de préférence ceux qui varient dans les mesures) et un axe catégoriel, une ligne par valeur ;
avec un seul axe continu, des courbes ; sans axe continu, pas de cartes. La grille est construite **une
fois, avant la plaque**, puis évaluée par le même modèle avant et après : la différence est comparable
point pour point. Le reste de la formulation est figé à sa valeur la plus fréquente. Les tableaux (25 × 25
par carte) sont stockés dans le bilan : la figure se redessine sans modèle, mais l'état renvoyé à
l'écran n'en porte que l'indicateur `a_cartes` (ils sont lourds). Un bilan fait avant l'ajout des cartes
n'en a pas : retirer le classeur et le réimporter les régénère.

Les bilans sont gardés dans `projets/<id>/bilans.json` : ils survivent à un redémarrage du serveur et
alimentent la dérive du pont. Retirer un classeur retire son bilan ; `reinitialiser.py` efface les deux
fichiers. Un bilan qui échoue n'empêche jamais l'import (l'erreur est notée dans `bilan_erreur`).

Limites connues. Le Q² et le ρ d'une plaque de 24 conditions sont bruités : les lire comme des ordres
de grandeur. L'effet de lot se confond avec la qualité du modèle (le pont le mesure mais ne corrige pas
les valeurs). L'apport n'a de sens que pour la lignée du modèle de la session : pour une autre lignée,
il n'est pas calculé. Les puits de contrôle ne sont gardés que dans les bilans, pas dans les mesures du
projet.

## La proposition

Les 96 puits sont partagés en trois parts réglables : exploration, optimisation, contrôles.

* Optimisation — amélioration espérée sous contrainte, `ei × P(survie)`.
* Exploration — `sd × √P(survie)`.
* Re-productions de lot — conditions déjà mesurées, reproduites pour mesurer `sd_lot`.

Après chaque choix, un point « fantôme » (croyance du krigeage) abaisse l'incertitude autour de la
condition retenue. Un lot de conditions ne se concentre donc pas au même endroit.

`distance_min` écarte deux conditions trop proches dans l'espace encodé. Avec un seul axe actif, cela
limite vite le nombre de conditions distinctes proposables.

Composition par défaut des contrôles (`bo_config.CONTROLES_PAR_DEFAUT`, étape 05) : Media 3,
mRNA libre 3, vides 3, le reste en « LNP référence (pont) ». Les contrôles « LNP01 20mM acetate /
citrate / H2O » de l'étape 01.1 sont à 0 : ils n'ont pas de code dans le format du modèle 02.

## L'interface

Cinq onglets, un seul document HTML. Pas de framework.

| Fichier | Rôle |
|---|---|
| `web/index.html` | les cinq onglets, en sections masquées |
| `web/commun/bal.js` | appels API, état partagé, rendu des figures et tableaux |
| `web/commun/app.js` | câblage de l'interface |
| `web/commun/style.css` | styles |
| `web/commun/fond.js` | fond animé |
| `web/commun/i18n.js` | bascule français / anglais |
| `web/commun/traductions.json` | dictionnaire français → anglais |

## Langue

Anglais par défaut, français au clic sur le bouton **EN / FR** en haut à droite ; le choix est
gardé dans le navigateur (`localStorage`). Le code et les messages du serveur restent en français :
l'anglais est un **dictionnaire**, pas une réécriture.

* `i18n.js` traduit les textes du DOM (et les attributs `title`, `placeholder`, `alt`) à mesure
  qu'ils apparaissent, grâce à un `MutationObserver`. Il garde l'original pour revenir au français.
  Il traduit aussi les `confirm()`.
* `traductions.json` : `exact` (clé = texte français, apostrophes droites, espaces simples),
  `regex` (phrases à trous ; `$1` = groupe traduit s'il est connu, `$L1` = liste « a, b, c »,
  ancrées automatiquement) et `glossaire` (mots remplacés partout dans ce qui reste). Les textes
  composés « a · b · c » sont traduits morceau par morceau.
* Les **figures** sont des PNG dessinés en français par matplotlib : `/api/figure?langue=en` fait
  passer chaque texte de la figure par `traduction.py` avant l'écriture du PNG. Le code de l'étape 05
  n'est pas touché. Changer de langue redessine les figures.
* Un texte absent du dictionnaire reste en français. Dans la console du navigateur,
  `I18N.manquants()` liste ceux qui ont été rencontrés sans traduction (les noms propres de la
  ligne de sources y figurent : ils sont identiques en anglais).
* Ajouter un texte : l'ajouter dans `traductions.json`, puis recharger la page ; redémarrer le
  serveur si c'est une figure (le dictionnaire est lu une fois par processus).

Ne sont pas traduits : les messages d'erreur rares du serveur qui ne figurent pas dans le
dictionnaire, les noms et descriptions de projets créés par l'utilisateur, et les classeurs Excel
(déjà en anglais).

L'état complet de la session est renvoyé par `/api/etat`. Le JS le ré-applique à chaque réponse.

* Onglet 01 : dépôt de la formulation de base et des classeurs de plaque (modèle 02).
* Onglet 02 : planche des mesures ; encadré de validation avec deux menus compacts, **Lignée** et
  **Modèle** (la lignée du menu est celle du modèle actif, la même qu'à l'onglet 03).
* Onglet 03 : quatre **scénarios** de départ, un **donut** pour la part des puits (exploration,
  optimisation, contrôles), la lignée, trois listes de **paramètres à varier** (plus un bouton « Ajouter
  un paramètre »), un aperçu indicatif de la plaque avec ses compteurs, et des **réglages avancés**
  repliés (modèle de la plate, réplicats, re-productions de lot, disposition, puits de contrôle,
  graine, seuil de toxicité, écart-type de lot).
  * Le donut écrit dans les mêmes champs qu'avant (`poids_exploration`, `poids_optimisation`,
    `poids_controles`, en 0–1) avec un délai de 500 ms. Pas de 5 points ; deux poignées : l'une fait
    varier exploration et optimisation (les contrôles restent), l'autre optimisation et contrôles.
    Souris, toucher (`touch-action: none`) et clavier (poignées `role="slider"`, flèches ±5 points).
    Pendant un glisser, l'écran n'est pas reconstruit (sinon la poignée serait perdue).
  * Les compteurs sont calculés côté navigateur **avec la formule de `ConfigPlaque.repartition()`**
    (`bo_config.py`), arrondi de Python compris (moitié vers le pair). Vérifié contre les compteurs
    renvoyés par le serveur sur trois réglages. Si cette formule change côté Python, la répliquer dans
    `repartition()` de `app.js`.
  * Les scénarios sont des raccourcis : seul « Équilibré » (40 / 35 / 25) est le réglage par défaut de
    l'application ; les trois autres (60/25/15, 20/60/20, 30/30/40) sont des valeurs de départ choisies
    avec l'équipe.
  * L'aperçu de la plaque est **indicatif** (mélange à graine fixe, sans le modèle) ; l'implantation
    réelle des puits est générée à l'étape 04.
* Onglet 04 : cartes, plan de la plaque, téléchargement du plan et de l'export simulé. Il n'y a plus
  de bouton « Adopter comme design » : le design voyage avec le classeur.
* Onglet 05 : dépôt du classeur mesuré (même format, même route que l'onglet 01).

## Les routes

Toutes en JSON. Erreur attendue : `{"erreur": "..."}` avec un code 400.

| Route | Rôle |
|---|---|
| `GET /api/choix` | registre des paramètres, métriques, valeurs par défaut |
| `GET/POST /api/projets` | liste, création |
| `POST /api/projets/supprimer` | suppression |
| `POST /api/session` | ouvre un projet, renvoie l'état |
| `POST /api/configurer` | lignée, métrique, axes, `modele_evaluation`, `modele_plaque`, réglages de plaque |
| `GET /api/etat` | état complet (dont `modeles`, `modele_plaque_utilise`) |
| `POST /api/conditions` | ajoute ou modifie une condition |
| `POST /api/design` | enregistre la grille 8 × 12 |
| `GET /api/modele` | télécharge un modèle Excel vierge |
| `PUT /api/formulation` | dépose le modèle 01 rempli |
| `PUT /api/plaque` | dépose le modèle 02 rempli : design + mesures ; `apercu=1` n'enregistre pas |
| `POST /api/proposer` | génère la plaque avec le modèle choisi |
| `GET /api/figure` | PNG : `mesures`, `diagnostic`, `cartes`, `plaque`, `bilan`, `bilan_cartes` (`&bilan=<id>`) |
| `GET /api/plan` | plan de plaque au format du modèle 02 |
| `GET /api/demo` | même classeur avec mesures simulées |

Routes conservées mais sans écran : `PUT /api/classeur`, `POST /api/importer` (ancien import brut),
`POST /api/simuler` (boucle illustrée avec des résultats fictifs).

Les sessions vivent en mémoire, repérées par `sid`. Redémarrer le serveur les perd. Les projets, eux,
sont sur disque.

## Les figures

Quatre : `mesures`, `diagnostic`, `cartes`, `plaque`.

`diagnostic` porte le **mesuré en abscisse et le prédit en ordonnée**, l'inverse du notebook. Il
montre le modèle choisi à l'onglet 02.

Ordre de tracé : la grille est derrière les points, les points au-dessus des lignes ; sinon les
disques des mesures sont rayés par la grille.

Les cartes de l'espace de conception sont dessinées par `bo_cartes.cartes_espace` quand le projet ne
varie que sur le tampon, par `cartes_generiques.cartes_espace` sinon.

Trois précautions de performance, à ne pas défaire.

* `figures.py` garde un cache PNG de 32 entrées. La clé porte tout ce qui change le dessin.
* Pas de `bbox_inches="tight"` : il impose un second rendu complet. Les figures appellent
  `tight_layout`.
* Les réglages d'affichage passent par l'URL de `/api/figure`, pas par `/api/configurer`. Changer
  d'axe affiché ne doit pas ré-ajuster le processus gaussien.

## Lire une carte des mesures

Un disque porte la valeur mesurée. S'il porte aussi `×n`, c'est que **n conditions tombent sur ce
point** : elles diffèrent par un paramètre qui n'est pas sur les axes. Le disque affiche leur
moyenne. Un `×26` écrase donc 26 conditions réelles. Une note sous la figure liste les paramètres qui
varient sans être représentés.

## Performance

Chaque action de l'interface renvoie l'état complet de la session (`/api/etat`, 35 ko). Il coûtait
215 ms (mesure sur le projet McGill) parce qu'il recalculait à chaque fois les mêmes choses ; il en
coûte 4 ms. À ne pas défaire.

* **Mémoïsation dans `Session`** (`_memo`) : le meilleur TE et les prédictions des conditions, les
  hyperparamètres, le tableau de validation, les quatre calculs de l'onglet 02 (axes affichables,
  colonnes, mesures affichées), le résumé du projet et le tableau de la proposition. Chaque clé porte ce
  dont la valeur dépend (signature des mesures, lignée, axes…) ; les valeurs liées à un modèle ou à une
  proposition gardent une référence à cet objet, pour qu'un `id()` réutilisé ne serve jamais une
  valeur périmée.
* **Jeux de modèles gardés par réglage** (`_lru`, 8 entrées) : ajuster le processus gaussien local coûte
  0,3 à 0,7 s. Revenir à une lignée ou à des axes déjà vus (400 ms avant) est instantané (9 ms). Un
  nouvel import change la signature des mesures : les modèles sont alors recalculés.
* **Bilans** : `Projet.bilans()` ne relit `bilans.json` que si le fichier a changé.
* **Échauffement** : au lancement, un fil d'arrière-plan ouvre une session à blanc (imports de
  scikit-learn et matplotlib, premier ajustement). La première ouverture d'un projet passe d'environ 2 s
  à 0,5 s, le temps qui reste étant l'ajustement du modèle lui-même. Il n'écrit rien sur le disque.
* **Navigateur** : une figure déjà affichée reste à l'écran (atténuée) pendant que la nouvelle se
  calcule, au lieu de vider la page ; le fond animé tourne à 30 images par seconde ; plus de
  `backdrop-filter` sur les cadres ni sur l'en-tête (le flou est recalculé à chaque image du fond).
* Ce qui reste lent et n'a pas été touché : la proposition d'une plate (environ 1 s, code
  d'acquisition de l'étape 05) et le premier rendu de chaque figure matplotlib (0,15 à 0,75 s, mis en
  cache ensuite).

## Remettre à zéro

```
python reinitialiser.py
```

Supprime tous les projets créés depuis l'application. Vide les imports et le design du projet de démonstration.
Ses 72 conditions de tampon reviennent de `donnees/te_puits.csv` (mesures simulées), qui n'est jamais modifié.

## Pièges

* Un classeur ouvert dans Excel bloque sa suppression sous Windows. Fermer Excel.
* OneDrive marque parfois un fichier neuf en lecture seule. `projets._forcer` retire l'attribut.
* Deux serveurs peuvent écouter le port 8765 sous Windows sans erreur. Vérifier qu'un seul tourne.
* Un code de puits absent des tables de correspondance est signalé, pas deviné.
* Un contrôle du plan sans code réservé et sans trait d'union (par exemple un nom libre) déclenche
  l'avertissement « traitée(s) comme des contrôles » : à l'export il doit être écrit en `X-X-X`
  (condition) ou avec un code réservé.
* Changer le modèle de la plate ou la lignée recalcule les modèles. Le tout premier chargement d'un
  modèle à arbres est long (environ 35 s, puis relecture de `cache_modeles/` en 1 à 2 s). La page
  affiche « ajustement du modèle » pendant ce temps.
* `cache_modeles/` pèse environ 80 Mo et se trouve dans OneDrive : le synchroniser prend du temps, et
  un fichier verrouillé n'est pas écrit (le modèle reste alors en mémoire seulement).
