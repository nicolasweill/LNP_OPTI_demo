"""Remet les projets à zéro : ne garde que le projet de démonstration, vidé de tout import.

Supprime chaque projet créé depuis l'application, puis efface les mesures importées et le design
du projet par défaut. Ses 24 formulations de tampon reviennent de l'étape 01.1, qui est lue seule
et n'est jamais modifiée.

Usage ::

    python reinitialiser.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI / "serveur"))

import projets  # noqa: E402


def main() -> None:
    projets.DOSSIER.mkdir(parents=True, exist_ok=True)
    for resume in projets.lister():
        if resume["defaut"]:
            continue
        projets.supprimer(resume["id"])
        print(f"supprimé : {resume['id']}")

    p = projets.assurer_defaut()
    for classeur in p.classeurs():
        p.supprimer_classeur(classeur["id"])
    if p.fichier_mesures.exists():
        p.fichier_mesures.unlink()
    for f in (p.fichier_bilans, p.fichier_proposition):       # bilans des plaques et dernière proposition
        if f.exists():
            f.unlink()
    p.meta = projets._meta_defaut()
    p.sauver()
    projets._CACHE_MESURES.pop(p.id, None)

    d = p.mesures()
    print(f"{p.id} remis à zéro : {len(d)} condition(s), "
          f"lignées {', '.join(p.lignees())}, lots {', '.join(sorted(map(str, d['lot'].unique())))}")
    print(f"projets restants : {[r['id'] for r in projets.lister()]}")


if __name__ == "__main__":
    main()
