"""Bloc 5 — Notification et journal d'exécution.

* `construire_payload` : le bulletin de 6 h au format JSON, prêt à être
  envoyé à un webhook (n8n, Make, Slack, Teams, WhatsApp Business...).
* `envoyer_webhook` : envoi réel seulement si la variable d'environnement
  WEBHOOK_URL est définie ; sinon le payload est simplement écrit sur disque.
* `ecrire_journal` : une ligne par exécution, succès OU échec.
"""
from __future__ import annotations

import csv
import json
import logging
import os
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests

from . import config

log = logging.getLogger("kadea.notification")


def construire_payload(table: pd.DataFrame, ecarts: pd.DataFrame,
                       prevision: dict | None, run_id: str) -> dict:
    derniere = table["date"].max()
    jour = table[table["date"] == derniere].set_index("devise")
    il_y_a_30j = (table[table["date"] <= derniere - pd.Timedelta(days=30)]
                  .sort_values("date").groupby("devise")["taux"].last())
    bulletin = []
    for devise, ligne in jour.iterrows():
        bulletin.append({
            "devise": devise,
            "taux_usd": round(float(ligne["taux"]), 4),
            "variation_1j_pct": None if pd.isna(ligne["variation_pct"]) else round(float(ligne["variation_pct"]), 3),
            "variation_30j_pct": round(float((ligne["taux"] / il_y_a_30j[devise] - 1) * 100), 2)
                                 if devise in il_y_a_30j else None,
            "regime_du_mois": ligne["regime"],
            "alerte": bool(ligne["alerte"]),
            "source": ligne["source"],
        })
    alertes = [
        {"type": "variation_anormale", "devise": d,
         "zscore": round(float(l["zscore"]), 2),
         "message": f"{d} : variation de {l['variation_pct']:+.2f} % (z = {l['zscore']:.1f})"}
        for d, l in jour.iterrows() if l["alerte"]
    ]
    dernier_ecart = ecarts.sort_values("date").iloc[-1]
    if dernier_ecart["alerte_ecart"]:
        alertes.append({
            "type": "ecart_agences",
            "message": (f"Goma {dernier_ecart['goma']:.0f} vs Kinshasa "
                        f"{dernier_ecart['kinshasa']:.0f} CDF/USD "
                        f"(écart {dernier_ecart['ecart_pct']:+.2f} %)"),
        })
    return {
        "run_id": run_id,
        "genere_le": datetime.now().isoformat(timespec="seconds"),
        "date_des_taux": derniere.strftime("%Y-%m-%d"),
        "statut": "ALERTE" if alertes else "RAS",
        "taux_reference_cdf": round(float(jour.loc["CDF", "taux"]), 2),
        "ecart_agences_pct": round(float(dernier_ecart["ecart_pct"]), 2),
        "prevision_cdf_j7": prevision,
        "bulletin": bulletin,
        "alertes": alertes,
        "sources": sorted(table.loc[table["date"] == derniere, "source"].unique().tolist()),
    }


def envoyer_webhook(payload: dict, chemin: Path = config.FICHIER_PAYLOAD) -> str:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    url = os.getenv("WEBHOOK_URL")
    if not url:
        log.info("WEBHOOK_URL non défini : payload écrit dans %s (simulation)", chemin.name)
        return "simulation"
    try:
        requests.post(url, json=payload, timeout=config.TIMEOUT_S).raise_for_status()
        log.info("Payload envoyé au webhook")
        return "envoye"
    except requests.RequestException as erreur:
        log.error("Échec d'envoi au webhook : %s", erreur)
        return "echec_envoi"


CHAMPS_JOURNAL = ["run_id", "debut", "fin", "duree_s", "statut", "mode",
                  "sources", "nb_lignes", "nb_nouvelles", "nb_alertes",
                  "notification", "erreur"]


def ecrire_journal(entree: dict, chemin: Path = config.JOURNAL_EXECUTION) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    nouveau = not chemin.exists()
    with chemin.open("a", newline="", encoding="utf-8") as f:
        ecrivain = csv.DictWriter(f, fieldnames=CHAMPS_JOURNAL)
        if nouveau:
            ecrivain.writeheader()
        ecrivain.writerow({k: entree.get(k, "") for k in CHAMPS_JOURNAL})
