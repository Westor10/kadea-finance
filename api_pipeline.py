"""Petit serveur HTTP qui expose le pipeline à n8n.

n8n (No-Code) décide QUAND lancer et À QUI envoyer ; Python fait le travail
de données. Le pont entre les deux est cette API locale :

    GET  /sante                  -> {"ok": true}            (n8n vérifie que Python répond)
    POST /executer               -> payload du bulletin     (HTTP 200)
    POST /executer?hors_ligne=1  -> idem, en MODE_HORS_LIGNE
    en cas d'échec               -> {"statut": "ECHEC", ...} (HTTP 500)

Lancement :  python api_pipeline.py      (écoute sur le port 8000)

n8n tourne dans Docker : il joint l'API via host.docker.internal, ce qui
impose d'écouter sur toutes les interfaces (0.0.0.0). L'API devient donc
visible sur le réseau local : chaque appel /executer doit porter l'en-tête
X-Kadea-Jeton, dont la valeur est lue dans la variable KADEA_API_JETON.
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).parent / "src"))

from kadea import config, pipeline  # noqa: E402

HOTE = os.getenv("KADEA_API_HOTE", "0.0.0.0")
PORT = 8000
JETON = os.getenv("KADEA_API_JETON", "kadea-demo-2026")  # à changer en production
VERROU = threading.Lock()  # une seule exécution à la fois (la base SQLite est partagée)


class Gestionnaire(BaseHTTPRequestHandler):
    def _repondre(self, code: int, corps: dict) -> None:
        donnees = json.dumps(corps, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(donnees)))
        self.end_headers()
        self.wfile.write(donnees)

    def do_GET(self):
        if urlparse(self.path).path == "/sante":
            self._repondre(200, {"ok": True})
        else:
            self._repondre(404, {"erreur": "route inconnue"})

    def do_POST(self):
        url = urlparse(self.path)
        if url.path != "/executer":
            return self._repondre(404, {"erreur": "route inconnue"})
        if self.headers.get("X-Kadea-Jeton") != JETON:
            return self._repondre(401, {"statut": "ECHEC", "erreur": "jeton absent ou invalide"})
        hors_ligne = parse_qs(url.query).get("hors_ligne", ["0"])[0] == "1"
        if not VERROU.acquire(blocking=False):
            return self._repondre(409, {"statut": "ECHEC", "erreur": "exécution déjà en cours"})
        try:
            config.MODE_HORS_LIGNE = hors_ligne
            resultat = pipeline.executer()
            payload = dict(resultat["payload"])
            payload["nb_nouvelles_lignes"] = int(resultat["nb_nouvelles"])
            payload["dashboard"] = str(config.FICHIER_DASHBOARD)
            self._repondre(200, payload)
        except Exception as erreur:  # le détail est déjà dans le journal et pipeline.log
            self._repondre(500, {"statut": "ECHEC", "erreur": f"{type(erreur).__name__}: {erreur}"})
        finally:
            VERROU.release()

    def log_message(self, fmt, *args):  # journal HTTP plus lisible
        print(f"[api] {self.address_string()} {fmt % args}")


if __name__ == "__main__":
    pipeline.configurer_logs()
    print(f"API du pipeline prête sur http://{HOTE}:{PORT}  (Ctrl+C pour arrêter)")
    ThreadingHTTPServer((HOTE, PORT), Gestionnaire).serve_forever()
