"""Bloc 3 — Transformation.

Entrées : taux journaliers (long) + indicateurs annuels (long).
Sortie  : UNE table analytique, une ligne par (date, devise).

Point délicat : l'alignement temporel. Les taux sont journaliers, la macro
est annuelle et publiée avec retard (l'inflation 2026 n'existe pas encore
en décembre 2026). On rattache donc chaque jour à la DERNIÈRE année macro
disponible <= année du jour (merge_asof), et on garde cette année dans la
colonne `annee_macro` pour que le lecteur sache ce qu'il regarde.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config


def caler_synthetique(df: pd.DataFrame) -> pd.DataFrame:
    """Ramène l'historique synthétique au niveau des taux réels.

    Pour chaque devise, on prend le PREMIER jour où un taux réel existe (le
    point de raccord entre simulé et réel) et on multiplie toute la série
    synthétique par réel / synthétique de ce jour-là. Sans ce calage, le
    passage du simulé au réel créerait un faux saut, que le contrat (R8)
    ou le z-score prendraient pour une crise de change.
    """
    df = df.copy()
    reel = df[df["source"] != "synthetique"]
    synth = df["source"] == "synthetique"
    if reel.empty:
        return df
    raccord = reel.sort_values("date").groupby("devise").first()[["date", "taux"]]
    for devise, (jour, taux_reel) in raccord.iterrows():
        ligne = synth & (df["devise"] == devise) & (df["date"] == jour)
        if ligne.any():
            facteur = taux_reel / df.loc[ligne, "taux"].iloc[0]
            df.loc[synth & (df["devise"] == devise), "taux"] *= facteur
    return df


def nettoyer_taux(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    df["devise"] = df["devise"].str.upper().str.strip()
    df["taux"] = pd.to_numeric(df["taux"], errors="coerce").astype("float64")
    df = df[df["devise"].isin(config.DEVISES)]
    df = caler_synthetique(df)
    # Si une date existe en double (synthétique + réel), la source réelle gagne
    df["_priorite"] = (df["source"] != "synthetique").astype(int)
    df = (df.sort_values(["date", "devise", "_priorite"])
            .drop_duplicates(["date", "devise"], keep="last")
            .drop(columns="_priorite"))
    return df.reset_index(drop=True)


def taux_croises_cdf(df: pd.DataFrame) -> pd.DataFrame:
    """Combien de CDF pour 1 unité de chaque devise (via le pivot USD).

    CDF/KES = (CDF par USD) / (KES par USD). C'est ce dont a besoin un
    guichet de transfert Kinshasa -> Nairobi.
    """
    large = df.pivot(index="date", columns="devise", values="taux")
    croises = large.rdiv(large["CDF"], axis=0).drop(columns="CDF")
    croises.columns = [f"CDF_par_{c}" for c in croises.columns]
    return croises.reset_index()


def enrichir_taux(df: pd.DataFrame) -> pd.DataFrame:
    """Rendements, base 100, z-score et alertes, devise par devise."""
    df = df.sort_values(["devise", "date"]).copy()
    g = df.groupby("devise")["taux"]
    # rendement journalier en % (hausse = la devise se DÉPRÉCIE face à l'USD)
    df["variation_pct"] = g.pct_change() * 100
    df["base100"] = df["taux"] / g.transform("first") * 100
    # z-score : variation du jour comparée aux 30 jours PRÉCÉDENTS (shift(1)
    # pour ne pas inclure le jour testé dans sa propre référence)
    v = df.groupby("devise")["variation_pct"]
    moy = v.transform(lambda s: s.shift(1).rolling(config.FENETRE_ZSCORE, min_periods=20).mean())
    ect = v.transform(lambda s: s.shift(1).rolling(config.FENETRE_ZSCORE, min_periods=20).std())
    df["zscore"] = (df["variation_pct"] - moy) / ect
    df["alerte"] = df["zscore"].abs() > config.SEUIL_ZSCORE
    df["mois"] = df["date"].dt.to_period("M").astype(str)
    return df


def volatilite_mensuelle(df_enrichi: pd.DataFrame) -> pd.DataFrame:
    """Écart-type des variations journalières par devise et par mois (en %),
    + dépréciation du mois et régime (stable / sous tension / volatil).

    Les bornes du régime sont les terciles de la volatilité de toutes les
    devises : relatives à l'échantillon, donc à recalibrer sur données réelles.
    """
    vol = (df_enrichi.groupby(["devise", "mois"])
           .agg(volatilite_pct=("variation_pct", "std"),
                taux_debut=("taux", "first"), taux_fin=("taux", "last"),
                nb_jours=("taux", "size"), nb_alertes=("alerte", "sum"))
           .reset_index())
    vol["depreciation_mois_pct"] = (vol["taux_fin"] / vol["taux_debut"] - 1) * 100
    bas, haut = vol["volatilite_pct"].quantile([1 / 3, 2 / 3])
    vol["regime"] = pd.cut(vol["volatilite_pct"], [-np.inf, bas, haut, np.inf],
                           labels=["stable", "sous tension", "volatil"]).astype(str)
    return vol


def macro_large(macro: pd.DataFrame) -> pd.DataFrame:
    """Passe la macro au format large : une ligne par (pays, année)."""
    large = (macro.pivot_table(index=["pays", "annee"], columns="indicateur",
                               values="valeur", aggfunc="first")
                  .reset_index())
    large.columns.name = None
    return large.sort_values("annee")


def construire_table_analytique(taux: pd.DataFrame, macro: pd.DataFrame) -> pd.DataFrame:
    enrichi = enrichir_taux(nettoyer_taux(taux))
    vol = volatilite_mensuelle(enrichi)
    table = enrichi.merge(vol[["devise", "mois", "volatilite_pct", "regime"]],
                          on=["devise", "mois"], how="left")
    table["pays"] = table["devise"].map(config.DEVISES)
    table["annee"] = table["date"].dt.year.astype("int64")

    # Jointure taux (jour) x macro (année) : dernière année disponible <= année
    m = macro_large(macro).dropna(subset=["inflation_pct"]).rename(columns={"annee": "annee_macro"})
    m["annee_macro"] = m["annee_macro"].astype("int64")
    table = pd.merge_asof(table.sort_values("annee"), m.sort_values("annee_macro"),
                          left_on="annee", right_on="annee_macro", by="pays",
                          direction="backward")
    table["annee_macro"] = table["annee_macro"].astype("Int64")

    # Clé déterministe : même jour + même devise => même clé, toujours.
    table["cle"] = table["date"].dt.strftime("%Y-%m-%d") + "_" + table["devise"]
    colonnes = ["cle", "date", "devise", "pays", "taux", "source", "variation_pct",
                "base100", "zscore", "alerte", "mois", "volatilite_pct", "regime",
                "annee_macro", "inflation_pct", "pib_usd", "population",
                "pib_par_habitant_usd"]
    return table[colonnes].sort_values(["date", "devise"]).reset_index(drop=True)


def ecart_agences(cotations: pd.DataFrame, taux_reference: pd.DataFrame) -> pd.DataFrame:
    """Écart Goma vs Kinshasa (USD/CDF), en %, et alerte au-delà du seuil."""
    ref = taux_reference.query("devise == 'CDF'")[["date", "taux"]]
    df = cotations.merge(ref, on="date").rename(columns={"taux": "reference"})
    df["ecart_pct"] = (df["goma"] / df["kinshasa"] - 1) * 100
    df["alerte_ecart"] = df["ecart_pct"].abs() > config.SEUIL_ECART_AGENCES_PCT
    return df


def depreciation_vs_inflation(table: pd.DataFrame) -> pd.DataFrame:
    """Par pays : dépréciation sur la période vs inflation la plus récente."""
    g = table.sort_values("date").groupby(["devise", "pays"])
    res = g.agg(taux_debut=("taux", "first"), taux_fin=("taux", "last"),
                inflation_pct=("inflation_pct", "last"),
                annee_macro=("annee_macro", "last"),
                volatilite_moy_pct=("volatilite_pct", "mean")).reset_index()
    jours = (table["date"].max() - table["date"].min()).days or 1
    res["depreciation_annualisee_pct"] = ((res["taux_fin"] / res["taux_debut"]) ** (365 / jours) - 1) * 100
    # Donnée macro trop ancienne pour être comparée aux taux d'aujourd'hui
    annee_courante = table["date"].max().year
    res["age_macro_ans"] = annee_courante - res["annee_macro"].astype(float)
    res["inflation_perimee"] = res["age_macro_ans"] > config.AGE_MAX_MACRO_ANS
    return res
