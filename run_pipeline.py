"""Point d'entrée lancé par le planificateur (aucun clic nécessaire).

Usage :
    python run_pipeline.py              # mode normal (API + repli auto)
    python run_pipeline.py --hors-ligne # force le générateur synthétique
Code de sortie : 0 = succès, 1 = échec (le planificateur peut alerter).
"""
import os
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")  # accents dans la console Windows
sys.stderr.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).parent / "src"))

if "--hors-ligne" in sys.argv:
    os.environ["MODE_HORS_LIGNE"] = "1"

from kadea import pipeline  # noqa: E402  (import après le réglage du mode)

if __name__ == "__main__":
    pipeline.configurer_logs()
    try:
        resultat = pipeline.executer()
        print(f"OK — bulletin {resultat['payload']['statut']}, "
              f"{len(resultat['payload']['alertes'])} alerte(s)")
        sys.exit(0)
    except Exception:
        sys.exit(1)
