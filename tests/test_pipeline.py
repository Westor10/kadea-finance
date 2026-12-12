"""Tests : le contrat rejette les données corrompues, le chargement est
idempotent, l'extraction se replie proprement. Lancer : python -m pytest -q
"""
import sys
from pathlib import Path

import pandas as pd
import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kadea import contract, load, sources, transform  # noqa: E402
from kadea.contract import ViolationContrat  # noqa: E402


@pytest.fixture
def taux_valides():
    reponses = sources.generer_taux_synthetiques(60)
    return transform.nettoyer_taux(sources.reponses_taux_vers_df(reponses, "synthetique"))


def test_donnees_valides_acceptees(taux_valides):
    contract.valider_taux(taux_valides)  # ne doit rien lever


# Chaque corruption doit être BLOQUÉE par la règle correspondante.
CORRUPTIONS = {
    "R1-schema": lambda df: df.drop(columns="source"),
    "R2-type": lambda df: df.assign(taux=df["taux"].astype(str)),
    "R3-nuls": lambda df: df.assign(taux=df["taux"].mask(df.index == 5)),
    "R4-positif": lambda df: df.assign(taux=df["taux"].mask(df.index == 5, -1.0)),
    "R5-doublons": lambda df: pd.concat([df, df.iloc[[0]]]),
    "R6-perimetre": lambda df: df[~((df["date"] == df["date"].max()) & (df["devise"] == "NGN"))],
    "R7-futur": lambda df: pd.concat([df, df.iloc[[0]].assign(date=pd.Timestamp("2099-01-01"))]),
    "R8-saut": lambda df: df.assign(taux=df["taux"].mask(
        (df["devise"] == "CDF") & (df["date"] == df["date"].max()), 99999.0)),
}


@pytest.mark.parametrize("regle", CORRUPTIONS)
def test_contrat_rejette_donnees_corrompues(taux_valides, regle):
    corrompues = CORRUPTIONS[regle](taux_valides.copy())
    with pytest.raises(ViolationContrat, match=regle):
        contract.valider_taux(corrompues)


def test_contrat_macro_rejette_inflation_aberrante():
    macro = sources.reponse_bm_vers_df(sources.generer_macro_synthetique(2020, 2024), "s")
    contract.valider_macro(macro)
    macro.loc[macro["indicateur"] == "inflation_pct", "valeur"] = 5000
    with pytest.raises(ViolationContrat, match="M4"):
        contract.valider_macro(macro)


def test_double_execution_sans_doublon(tmp_path):
    taux = sources.reponses_taux_vers_df(sources.generer_taux_synthetiques(90), "synthetique")
    macro = sources.reponse_bm_vers_df(sources.generer_macro_synthetique(2015, 2025), "s")
    table = transform.construire_table_analytique(transform.nettoyer_taux(taux), macro)
    cnx = load.connexion(tmp_path / "test.db")
    premiere = load.charger_table_analytique(table, cnx)
    seconde = load.charger_table_analytique(table, cnx)
    assert premiere == len(table)
    assert seconde == 0                       # rien de nouveau
    assert load.compter_doublons(cnx) == 0


def test_reel_jamais_ecrase_par_synthetique(tmp_path):
    cnx = load.connexion(tmp_path / "test.db")
    jour = pd.Timestamp("2026-01-01")
    reel = pd.DataFrame({"date": [jour], "devise": ["CDF"], "taux": [2800.0], "source": ["open.er-api.com"]})
    synth = reel.assign(taux=1.0, source="synthetique")
    load.charger_taux_bruts(reel, cnx)
    load.charger_taux_bruts(synth, cnx)
    assert cnx.execute("SELECT taux FROM taux_bruts").fetchone()[0] == 2800.0


def test_reprise_puis_echec(monkeypatch):
    appels = []

    def panne(*args, **kwargs):
        appels.append(1)
        raise requests.ConnectionError("réseau coupé")

    monkeypatch.setattr(sources.requests, "get", panne)
    with pytest.raises(sources.SourceIndisponible):
        sources.appel_avec_reprise("http://exemple.invalid", tentatives=3, attente_initiale=0)
    assert len(appels) == 3                   # 3 tentatives avant d'abandonner


def test_repli_automatique_si_api_coupee(monkeypatch):
    monkeypatch.setattr(sources, "appel_avec_reprise",
                        lambda url: (_ for _ in ()).throw(sources.SourceIndisponible(url)))
    taux = sources.extraire_taux(40)
    macro = sources.extraire_macro(2020, 2025)
    assert set(taux["source"]) == {"synthetique"}
    assert set(macro["source"]) == {"synthetique"}
    contract.valider_taux(transform.nettoyer_taux(taux))   # le repli respecte le contrat


def test_raccord_synthetique_reel_sans_faux_saut():
    """Régression : un taux réel très différent du synthétique ne doit pas
    créer de saut (le synthétique est calé sur le premier jour réel)."""
    synth = sources.reponses_taux_vers_df(sources.generer_taux_synthetiques(60), "synthetique")
    jour = synth["date"].max()
    reel = synth[synth["date"] == jour].assign(taux=lambda d: d["taux"] * 1.8, source="open.er-api.com")
    taux = transform.nettoyer_taux(pd.concat([synth, reel]))
    contract.valider_taux(taux)            # pas de violation R8
    assert (taux.loc[taux["date"] == jour, "source"] == "open.er-api.com").all()


def test_inflation_perimee_exclue():
    """Une inflation publiée il y a plus de 3 ans est signalée comme périmée."""
    taux = sources.reponses_taux_vers_df(sources.generer_taux_synthetiques(60), "synthetique")
    macro = sources.reponse_bm_vers_df(sources.generer_macro_synthetique(2010, 2025), "s")
    # RDC : plus aucune inflation publiée après 2016 (cas réel Banque mondiale)
    macro = macro[~((macro["pays"] == "COD") & (macro["indicateur"] == "inflation_pct") & (macro["annee"] > 2016))]
    table = transform.construire_table_analytique(transform.nettoyer_taux(taux), macro)
    res = transform.depreciation_vs_inflation(table).set_index("devise")
    assert bool(res.loc["CDF", "inflation_perimee"]) is True
    assert not res.drop("CDF")["inflation_perimee"].any()
