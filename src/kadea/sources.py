"""Bloc 1 — Extraction.

Deux sources ouvertes :
  * open.er-api.com        -> taux de change du jour (base USD)
  * API Banque mondiale    -> inflation, PIB, population, PIB/habitant

Chaque appel réseau passe par `appel_avec_reprise` (3 tentatives, attente
progressive 1 s, 2 s, 4 s). Si la source reste indisponible, ou si
MODE_HORS_LIGNE est activé, on bascule sur le générateur synthétique, qui
renvoie EXACTEMENT le même format JSON que l'API réelle : le reste du
pipeline ne sait pas d'où vient la donnée, seule la colonne `source` le dit.
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests

from . import config

log = logging.getLogger("kadea.extraction")


class SourceIndisponible(Exception):
    """Levée quand une source échoue après toutes les tentatives."""


# ------------------------------------------------------------------------
# Appel réseau résilient
# ------------------------------------------------------------------------
def appel_avec_reprise(url: str, tentatives: int = config.NB_TENTATIVES,
                       attente_initiale: float = config.ATTENTE_INITIALE_S):
    """GET JSON avec reprise sur erreur et attente progressive (backoff)."""
    attente = attente_initiale
    for essai in range(1, tentatives + 1):
        try:
            reponse = requests.get(url, timeout=config.TIMEOUT_S)
            reponse.raise_for_status()
            return reponse.json()
        except (requests.RequestException, ValueError) as erreur:
            log.warning("Tentative %d/%d échouée pour %s : %s",
                        essai, tentatives, url[:60], erreur)
            if essai < tentatives:
                time.sleep(attente)
                attente *= 2  # 1 s, 2 s, 4 s...
    raise SourceIndisponible(url)


# ------------------------------------------------------------------------
# Générateur synthétique (format identique aux API)
# ------------------------------------------------------------------------
# Taux de départ approximatifs (unités de devise pour 1 USD) et
# paramètres annuels : dérive (dépréciation) et volatilité.
PARAMS_SYNTH = {
    #       taux départ, dérive/an, volatilité/an
    "CDF": (2500.0, 0.12, 0.06),
    "NGN": (1450.0, 0.18, 0.12),
    "KES": (129.0, 0.01, 0.04),
    "ZAR": (18.0, 0.03, 0.12),
    "GHS": (11.0, 0.20, 0.10),
    "RWF": (1350.0, 0.07, 0.03),
}
PARITE_FCFA_EUR = 655.957  # XAF et XOF sont arrimés à l'euro


def generer_taux_synthetiques(nb_jours: int = 365, fin: date | None = None,
                              graine: int = 5) -> list[dict]:
    """Renvoie une liste de réponses au format open.er-api.com, une par jour.

    Modèle : mouvement brownien géométrique par devise. XAF/XOF suivent
    l'EUR/USD (parité fixe), ce qui reproduit le comportement "zone franc".
    Quelques chocs sont injectés (NGN, GHS) pour que les alertes aient
    quelque chose à détecter. La graine est fixée : deux exécutions donnent
    exactement les mêmes données (reproductibilité).
    """
    rng = np.random.default_rng(graine)
    fin = fin or date.today()
    dates = [fin - timedelta(days=nb_jours - 1 - i) for i in range(nb_jours)]
    dt = 1 / 365

    series = {}
    for devise, (depart, derive, vol) in PARAMS_SYNTH.items():
        chocs = rng.normal((derive - vol**2 / 2) * dt, vol * np.sqrt(dt), nb_jours)
        series[devise] = depart * np.exp(np.cumsum(chocs))
    # chocs ponctuels (dévaluation brutale) pour tester la détection
    series["NGN"][int(nb_jours * 0.55):] *= 1.08
    series["GHS"][int(nb_jours * 0.80):] *= 1.06
    # EUR/USD ~ 1,08 avec faible volatilité -> XAF = XOF
    eurusd = 1.08 * np.exp(np.cumsum(rng.normal(0, 0.07 * np.sqrt(dt), nb_jours)))
    series["XAF"] = PARITE_FCFA_EUR / eurusd
    series["XOF"] = PARITE_FCFA_EUR / eurusd

    reponses = []
    for i, jour in enumerate(dates):
        horodatage = datetime(jour.year, jour.month, jour.day, tzinfo=timezone.utc)
        reponses.append({
            "result": "success",
            "provider": "synthetique",
            "base_code": "USD",
            "time_last_update_unix": int(horodatage.timestamp()),
            "time_last_update_utc": horodatage.strftime("%a, %d %b %Y %H:%M:%S +0000"),
            "rates": {"USD": 1.0, **{d: round(float(s[i]), 4) for d, s in series.items()}},
        })
    return reponses


# Valeurs macro approximatives (ordre de grandeur réaliste) pour le repli.
MACRO_SYNTH = {
    #       inflation %, PIB Md USD, population M, croissance PIB
    "COD": (19.0, 66.0, 105.0, 0.06),
    "NGA": (24.0, 360.0, 225.0, 0.03),
    "KEN": (7.0, 110.0, 55.0, 0.05),
    "ZAF": (5.5, 380.0, 61.0, 0.01),
    "GHA": (30.0, 75.0, 34.0, 0.03),
    "RWA": (8.0, 14.0, 14.0, 0.07),
    "CMR": (6.0, 48.0, 28.0, 0.04),
    "CIV": (4.5, 78.0, 29.0, 0.06),
}


def generer_macro_synthetique(debut: int, fin: int, graine: int = 7) -> list:
    """Renvoie une réponse au format API Banque mondiale : [meta, [lignes]]."""
    rng = np.random.default_rng(graine)
    lignes = []
    for iso3, (inflation, pib_md, pop_m, croissance) in MACRO_SYNTH.items():
        for annee in range(debut, fin + 1):
            k = annee - debut
            pib = pib_md * 1e9 * (1 + croissance) ** k
            pop = pop_m * 1e6 * 1.025 ** k
            valeurs = {
                "FP.CPI.TOTL.ZG": max(0.5, inflation + rng.normal(0, inflation * 0.15)),
                "NY.GDP.MKTP.CD": pib,
                "SP.POP.TOTL": pop,
                "NY.GDP.PCAP.CD": pib / pop,
            }
            for code, valeur in valeurs.items():
                lignes.append({
                    "indicator": {"id": code, "value": config.INDICATEURS_BM[code]},
                    "country": {"id": iso3[:2], "value": iso3},
                    "countryiso3code": iso3,
                    "date": str(annee),
                    "value": round(float(valeur), 4),
                })
    meta = {"page": 1, "pages": 1, "per_page": len(lignes), "total": len(lignes),
            "source": "synthetique"}
    return [meta, lignes]


def generer_cotations_agences(taux_reference: pd.DataFrame, graine: int = 11) -> pd.DataFrame:
    """Simule les relevés manuels des agences Kinshasa et Goma (USD/CDF).

    C'est la situation décrite dans le brief : chaque agence applique son
    propre taux. Goma s'écarte parfois franchement de Kinshasa.
    """
    rng = np.random.default_rng(graine)
    ref = taux_reference.query("devise == 'CDF'")[["date", "taux"]].reset_index(drop=True)
    n = len(ref)
    kin = ref["taux"] * (1 + rng.normal(0.004, 0.003, n))
    ecart_goma = rng.normal(0.006, 0.005, n)
    jours_derive = rng.random(n) < 0.08           # ~8 % des jours : dérive forte
    ecart_goma[jours_derive] += rng.uniform(0.015, 0.04, jours_derive.sum())
    goma = ref["taux"] * (1 + ecart_goma)
    return pd.DataFrame({"date": ref["date"], "kinshasa": kin.round(2),
                         "goma": goma.round(2)})


# ------------------------------------------------------------------------
# Conversion des réponses JSON en DataFrame "longs"
# ------------------------------------------------------------------------
def reponses_taux_vers_df(reponses: list[dict], source: str) -> pd.DataFrame:
    lignes = []
    for rep in reponses:
        jour = pd.to_datetime(rep["time_last_update_unix"], unit="s").normalize()
        for devise in config.DEVISES:
            lignes.append({"date": jour, "devise": devise,
                           "taux": rep["rates"].get(devise), "source": source})
    return pd.DataFrame(lignes)


def reponse_bm_vers_df(reponse: list, source: str) -> pd.DataFrame:
    _, lignes = reponse
    return pd.DataFrame([{
        "pays": l["countryiso3code"],
        "annee": int(l["date"]),
        "indicateur": config.INDICATEURS_BM[l["indicator"]["id"]],
        "valeur": l["value"],
        "source": source,
    } for l in lignes])


# ------------------------------------------------------------------------
# Points d'entrée utilisés par le pipeline
# ------------------------------------------------------------------------
def extraire_taux(nb_jours_historique: int = 365) -> pd.DataFrame:
    """Historique synthétique + taux réel du jour (si disponible).

    L'API gratuite ne fournit QUE le taux du jour : l'historique réel se
    construit donc jour après jour dans la base SQLite. Pour démarrer, on
    l'amorce avec 365 jours synthétiques (limite documentée), qui seront
    calés sur le réel par `transform.caler_synthetique`.

    Le synthétique couvre aussi aujourd'hui : c'est la valeur de repli si
    l'API tombe, et le point de raccord pour le calage.
    """
    synthetique = reponses_taux_vers_df(
        generer_taux_synthetiques(nb_jours_historique + 1, fin=date.today()), "synthetique")
    if config.MODE_HORS_LIGNE:
        log.info("MODE_HORS_LIGNE actif : taux du jour synthétiques")
        return synthetique
    try:
        reponse = appel_avec_reprise(config.URL_TAUX)
        if reponse.get("result") != "success":
            raise SourceIndisponible(f"réponse inattendue : {reponse.get('result')}")
        jour = reponses_taux_vers_df([reponse], source="open.er-api.com")
        log.info("Taux réels récupérés pour %s", jour["date"].iloc[0].date())
        return pd.concat([synthetique, jour], ignore_index=True)
    except SourceIndisponible as erreur:
        log.error("API de taux indisponible (%s) -> repli synthétique", erreur)
        return synthetique


def extraire_macro(debut: int = 2015, fin: int | None = None) -> pd.DataFrame:
    """Indicateurs Banque mondiale pour les 8 pays, repli synthétique sinon."""
    fin = fin or date.today().year
    if config.MODE_HORS_LIGNE:
        log.info("MODE_HORS_LIGNE actif : macro synthétique")
        return reponse_bm_vers_df(generer_macro_synthetique(debut, fin - 1), "synthetique")
    pays = ";".join(config.DEVISES.values())
    morceaux = []
    try:
        for code in config.INDICATEURS_BM:
            url = config.URL_BANQUE_MONDIALE.format(pays=pays, indicateur=code,
                                                    debut=debut, fin=fin)
            reponse = appel_avec_reprise(url)
            if not isinstance(reponse, list) or len(reponse) < 2 or reponse[1] is None:
                raise SourceIndisponible(f"format inattendu pour {code}")
            morceaux.append(reponse_bm_vers_df(reponse, "banque_mondiale"))
        log.info("Indicateurs Banque mondiale récupérés")
        return pd.concat(morceaux, ignore_index=True)
    except SourceIndisponible as erreur:
        log.error("Banque mondiale indisponible (%s) -> repli synthétique", erreur)
        return reponse_bm_vers_df(generer_macro_synthetique(debut, fin - 1), "synthetique")
