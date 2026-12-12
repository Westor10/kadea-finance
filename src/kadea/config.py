"""Configuration centrale du pipeline Kadea Finance.

Tout ce qui peut changer d'un environnement à l'autre (chemins, seuils,
périmètre) est regroupé ici, pour ne jamais toucher au code métier.
"""
import os
from pathlib import Path

# --- Chemins -------------------------------------------------------------
RACINE = Path(__file__).resolve().parents[2]
DOSSIER_DATA = RACINE / "data"
DOSSIER_OUTPUT = RACINE / "output"
BASE_SQLITE = DOSSIER_DATA / "kadea_finance.db"
JOURNAL_EXECUTION = DOSSIER_DATA / "journal_execution.csv"
FICHIER_TABLE_ANALYTIQUE = DOSSIER_OUTPUT / "table_analytique.csv"
FICHIER_PAYLOAD = DOSSIER_OUTPUT / "payload_webhook.json"
FICHIER_DASHBOARD = DOSSIER_OUTPUT / "dashboard.html"

# --- Mode hors ligne -----------------------------------------------------
# True  : toutes les sources basculent sur le générateur synthétique.
# False : on tente les API réelles, avec repli automatique si elles échouent.
# Peut être forcé depuis l'extérieur : set MODE_HORS_LIGNE=1
MODE_HORS_LIGNE = os.getenv("MODE_HORS_LIGNE", "0") == "1"

# --- Périmètre -----------------------------------------------------------
# devise -> code pays ISO3 utilisé par la Banque mondiale
DEVISES = {
    "CDF": "COD",  # RDC, marché domestique
    "NGN": "NGA",  # Nigeria
    "KES": "KEN",  # Kenya
    "ZAR": "ZAF",  # Afrique du Sud
    "GHS": "GHA",  # Ghana
    "RWF": "RWA",  # Rwanda
    "XAF": "CMR",  # Cameroun (zone CEMAC)
    "XOF": "CIV",  # Côte d'Ivoire (zone UEMOA)
}
DEVISE_PIVOT = "USD"

INDICATEURS_BM = {
    "FP.CPI.TOTL.ZG": "inflation_pct",
    "NY.GDP.MKTP.CD": "pib_usd",
    "SP.POP.TOTL": "population",
    "NY.GDP.PCAP.CD": "pib_par_habitant_usd",
}

# --- Sources -------------------------------------------------------------
URL_TAUX = "https://open.er-api.com/v6/latest/USD"
URL_BANQUE_MONDIALE = (
    "https://api.worldbank.org/v2/country/{pays}/indicator/{indicateur}"
    "?format=json&date={debut}:{fin}&per_page=500"
)
TIMEOUT_S = 10          # au-delà, on considère la source indisponible
NB_TENTATIVES = 3       # reprise sur erreur
ATTENTE_INITIALE_S = 1  # attente progressive : 1s, 2s, 4s...

# --- Seuils d'alerte (justifiés dans la note d'architecture) -------------
# Variation journalière anormale : |z-score| > 3 sur 30 jours glissants.
# Sous hypothèse quasi normale, cela correspond à ~0,3 % des jours :
# moins d'une fausse alerte par an et par devise.
SEUIL_ZSCORE = 3.0
FENETRE_ZSCORE = 30
# Écart inter-agences : au-delà de 1,5 %, l'écart dépasse la marge de change
# habituelle d'un bureau (≈ 1 à 2 %) : un client peut faire de l'arbitrage
# entre Kinshasa et Goma et l'institution perd sa marge.
SEUIL_ECART_AGENCES_PCT = 1.5
# Fraîcheur macro : une donnée annuelle de plus de 3 ans ne décrit plus
# l'économie actuelle (ex. inflation RDC : dernière publication Banque
# mondiale en 2016). Elle est signalée et exclue des comparaisons.
AGE_MAX_MACRO_ANS = 3
# Classification mensuelle de la volatilité (écart-type des rendements
# journaliers en %) : bornes = terciles historiques, voir transform.py
