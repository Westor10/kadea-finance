"""Orchestration : Extraction -> Validation -> Transformation -> Chargement
-> Modèle -> Tableau de bord -> Notification. Chaque exécution, réussie ou
non, laisse une ligne dans le journal d'exécution.
"""
from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime

import pandas as pd

from . import config, contract, dashboard, load, model, notify, sources, transform

log = logging.getLogger("kadea.pipeline")


def configurer_logs(niveau=logging.INFO) -> None:
    config.DOSSIER_DATA.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=niveau,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        handlers=[logging.StreamHandler(),
                  logging.FileHandler(config.DOSSIER_DATA / "pipeline.log", encoding="utf-8")],
        force=True)


def executer(generer_dashboard: bool = True) -> dict:
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    debut = time.time()
    journal = {"run_id": run_id, "debut": datetime.now().isoformat(timespec="seconds"),
               "mode": "hors_ligne" if config.MODE_HORS_LIGNE else "en_ligne"}
    cnx = load.connexion()
    try:
        # 1. Extraction ---------------------------------------------------
        taux = sources.extraire_taux()
        historique_reel = load.lire_taux_reels(cnx)
        taux = transform.nettoyer_taux(pd.concat([taux, historique_reel], ignore_index=True))
        macro = sources.extraire_macro()

        # 2. Validation (bloquante) ----------------------------------------
        contract.valider_taux(taux)
        contract.valider_macro(macro)
        log.info("Contrat de données respecté (%d taux, %d indicateurs)", len(taux), len(macro))

        # 3. Transformation -----------------------------------------------
        table = transform.construire_table_analytique(taux, macro)
        contract.valider_table_analytique(table)
        cotations = sources.generer_cotations_agences(taux)
        ecarts = transform.ecart_agences(cotations, taux)
        vol = transform.volatilite_mensuelle(transform.enrichir_taux(taux))
        croises = transform.taux_croises_cdf(taux)

        # 4. Chargement idempotent ----------------------------------------
        load.charger_taux_bruts(taux, cnx)
        nb_nouvelles = load.charger_table_analytique(table, cnx)
        load.exporter_csv(table)
        assert load.compter_doublons(cnx) == 0, "doublons détectés en base"

        # Modèle -----------------------------------------------------------
        serie_cdf = table.query("devise == 'CDF'").set_index("date")["taux"]
        resultat_modele = model.entrainer_et_evaluer(serie_cdf)

        # Tableau de bord -------------------------------------------------
        if generer_dashboard:
            dashboard.construire(table, vol, ecarts, resultat_modele)

        # 5. Notification -------------------------------------------------
        payload = notify.construire_payload(table, ecarts, resultat_modele["prevision"], run_id)
        statut_envoi = notify.envoyer_webhook(payload)

        journal.update(statut="succes", sources="|".join(payload["sources"]),
                       nb_lignes=len(table), nb_nouvelles=nb_nouvelles,
                       nb_alertes=len(payload["alertes"]), notification=statut_envoi)
        log.info("Bulletin %s : %d alerte(s)", payload["statut"], len(payload["alertes"]))
        return {"table": table, "macro": macro, "taux": taux, "vol": vol,
                "ecarts": ecarts, "croises": croises, "modele": resultat_modele,
                "payload": payload, "run_id": run_id, "nb_nouvelles": nb_nouvelles}
    except Exception as erreur:
        # En production, c'est ici qu'on préviendrait l'équipe data (webhook
        # d'échec) : le journal garde la trace et l'exception remonte.
        journal.update(statut="echec", erreur=f"{type(erreur).__name__}: {erreur}")
        log.exception("Échec du pipeline")
        raise
    finally:
        journal["fin"] = datetime.now().isoformat(timespec="seconds")
        journal["duree_s"] = round(time.time() - debut, 1)
        notify.ecrire_journal(journal)
        cnx.close()
