# LNP·OPTI

**Bayesian active learning for lipid nanoparticle (LNP) formulation plates.**

LNP·OPTI is a local web application that proposes the conditions of the next 96-well Incucyte plate,
learns from the plate once it is measured, and tells you how much that plate taught the model. It was
developed at the Research Institute of the McGill University Health Centre (RI-MUHC) with the École de
technologie supérieure (ÉTS). It is built for biologists: no machine-learning knowledge and no terminal
beyond the first launch.

![Choose a project](docs/img/01-projets.png)

## What it does

Two Gaussian processes (transfection efficiency and toxicity) are fitted on the measurements of a
project. A constrained expected-improvement criterion then picks the conditions that are most worth
measuring, and the app lays them out on a 96-well plate. You measure the plate, drop the Incucyte
workbook back, and the loop starts again.

- **Five-step workflow**: initial information → data and models → new plate → proposal → results feedback.
- **One exchange format**: the proposed plan and the measured results travel in the same three-sheet Excel
  workbook (`GCU`, `Confluence`, `Plate design`). The design is read together with the measurements, so
  there is nothing to re-enter.
- **Honest models**: before proposing anything, the app reports what the model is worth (leave-one-out
  Q², MAE, 90 % coverage, mean |z|).
- **Plate assessment** after every measured plate: quality control, predicted versus measured, and what the
  plate brought to the model.
- **Generic**: the parameters of a formulation (lipids and molar ratios, buffer species / pH / molarity,
  flow-rate ratio, N/P ratio, mixer…) live in one registry. You can add your own parameters.
- **Bilingual** interface (English by default, French on a click), figures included.
- **Private**: everything runs on your computer; no data leaves it.

## Quick start

No terminal, no Python installation, no administrator rights.

1. Download **`LNP-OPTI.zip`** from the [Releases](../../releases/latest) page and unzip it anywhere
   (a folder you can write to: not `Program Files`).
2. Double-click **`lancer.bat`** (Windows) or **`lancer.sh`** (Linux; or `LNP-OPTI.desktop`).
3. The **first launch** downloads a private Python 3.12 and the libraries into the `runtime/` folder
   (about 300 MB, 3–5 minutes, internet needed). Later launches take a few seconds.
4. Your browser opens on <http://127.0.0.1:8765/>. Close the black window to stop the app.

Notes:

- *Windows SmartScreen* may warn about `lancer.bat` ("Windows protected your PC"): click **More info → Run
  anyway**. The script is plain text; read it if in doubt.
- *Linux*: if double-clicking opens a text editor, set the file manager to run executable text files
  (Files → Preferences → Behavior), or right-click `LNP-OPTI.desktop` → *Allow Launching*. `curl` or `wget` must be present.
- Behind a corporate proxy that blocks `github.com` or `pypi.org`, the first launch fails with an
  explicit message; unzip on a network that allows it, the `runtime/` folder can then be copied as is.
- To uninstall, delete the folder. Nothing is installed elsewhere. To update, unzip the new version and
  copy your `projets/` folder into it.
- Options: `lancer.bat --port 9000`, `--sans-navigateur` (do not open the browser).

Developers can also run it with their own Python: `pip install -r requirements.txt` then `python lancer.py`.
The pages do not work when opened as a file (`file://`): figures and data come from the Python server.

## The five steps

### 1 · Initial information
Download the Excel template, fill in the base formulation (the value of every parameter that is *not* an
optimisation axis), choose the quantity to maximise, and import already-measured plates. Three efficacy
metrics (confluence-normalised AUC, normalised peak GCU, raw peak GCU) are computed at import: switching
between them does not require re-importing.

![Step 1](docs/img/02-etape1-informations.png)

### 2 · Data and models
Measurements are displayed on the parameters of your choice. The model is validated by leave-one-out
cross-validation, per cell line and per model.

![Step 2](docs/img/03-etape2-donnees-modeles.png)

### 3 · New plate
Pick a scenario (*Balanced*, *Explore*, *Refine*, *Cautious*), fine-tune how the 96 wells are shared
between exploration, optimisation and controls, choose the cell line and up to three parameters to vary.
Advanced settings give the model (local by default, or *Auto*), replicates per condition, batch
re-productions, the well layout (blocks or randomised), the control wells and the random seed.

![Step 3](docs/img/04-etape3-nouvelle-plate.png)

### 4 · Proposal
Design-space maps (predicted efficacy, uncertainty, probability of survival, constrained expected
improvement), the plate layout and the table of proposed conditions. The plan downloads as an Excel
workbook in the exchange format. No well is ever left empty: wells that cannot be given to a condition go
to the reference LNP, which tracks the plate / batch effect.

![Step 4](docs/img/05-etape4-proposition.png)

### 5 · Results feedback
Drop the completed workbook. The model refits and the app builds the **plate assessment**:

1. *Can the plate be trusted?* Six quality-control indicators (media growth CV, assay window Z′, bridge
   drift, replicate noise, edge effect, suspect seeding), each with a threshold, and an overall verdict.
2. *Did the model get it right?* Predicted versus measured, with MAE, bias, coverage and prospective Q².
3. *What did the plate bring?* A before / after table (best efficacy, Q², uncertainty, number of
   conditions) and before / after maps of the design space.

The report exports to Excel.

![Step 5: assessment](docs/img/06-etape5-bilan.png)

![Step 5: what the plate brought](docs/img/07-etape5-bilan-apport.png)

## Models

| Model | Needs | Notes |
|---|---|---|
| **Local** | the project's measurements | Gaussian process, Matérn 5/2 kernel, per-condition noise. Default. |
| **Effects prior** | `donnees/priors_effets.json` (included) | Slopes of lipid ratios from a paired-set meta-analysis of the LNPDB, refitted on your measurements. |
| **LiON recalibrated**, **forest + ridge** | the LNPDB, LNP Atlas and custom datasets | Trained on the literature, recalibrated on your measurements. **Optional** (see below). |

The literature models only know the buffer and the lipids; a project that varies other parameters (flow-rate
ratio, N/P…) uses the local model.

**Enabling the literature models.** The datasets are not distributed with this repository. To use
*LiON recalibrated* and *forest + ridge*, place them in `donnees/litterature/` (LNPDB for LiON in
`LNPDB_for_LiON/`, the LNP Atlas and the custom dataset as Excel workbooks; exact file names are in
`src/data_litterature.py` and `src/data_augmentation.py`) and install `rdkit`. Without them these two models
are shown as unavailable, with the reason, and *Auto* only considers the remaining models. Trained models
are cached in `cache_modeles/` (git-ignored).

## Repository layout

```
lancer.bat / lancer.sh     double-click launchers (install a private Python on first run into runtime/)
lancer.py                  the app itself (used by the launchers; run it directly with your own Python)
outils/                    demarrer.ps1 (Windows bootstrap), construire_zip.py (builds the release zip)
serveur/                   backend (standard-library HTTP server + business logic)
web/                       frontend (plain HTML / CSS / JS, no build step)
bo/                        Bayesian-optimisation engine: Gaussian processes, acquisition, plate layout
src/                       Incucyte kinetics, well-level metrics, literature datasets
modeles/                   Excel templates and worked examples (synthetic)
donnees/                   simulated measurements of the demo project, effect slopes, calibrations
generer_modeles.py         rebuilds the blank Excel templates
generer_exemples.py        rebuilds the example workbooks (synthetic measurements)
reinitialiser.py           deletes all projects and resets the default one
GUIDE_TECHNIQUE.md         technical guide (in French)
```

Your projects are stored in `projets/` (one folder per project, created on first launch; git-ignored).

## Documentation

The technical guide, [`GUIDE_TECHNIQUE.md`](GUIDE_TECHNIQUE.md) (in French), describes the architecture, the
parameter registry, the Excel formats, the models, the plate assessment and the performance choices.

## Data sources and credits

- **LNPDB**: E. Collins, repository `evancollins1/LNPDB` (MIT licence).
- **LiON**: J. Witten *et al.*, *Nature Biotechnology* (2025), repository `jswitten/LNP_ML`.
- **LNP Atlas**: J. Song, S. Baek, J. Seo, *Scientific Data* 13:139 (2026).

This is the **public demo version**: no real laboratory data is included. The default project holds
**simulated** transfection measurements of 72 buffer conditions per cell line (36 acetate, 36 citrate, space-filling over pH and
concentration, three plates each) on HeLa, IHH and MDA-MB-231 cells (an invented
response, for illustration only), and the example workbooks are synthetic too. Results shown in the
screenshots and by the models on this project are therefore not scientific findings.

## License

No license has been chosen yet: until one is added, all rights are reserved.
