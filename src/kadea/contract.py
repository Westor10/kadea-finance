"""Bloc 2 — Validation : le contrat de données.

Le contrat est BLOQUANT : à la première violation, il lève
`ViolationContrat` et le pipeline s'arrête avant de charger quoi que ce
soit. Un avertissement ne suffit pas : une donnée fausse publiée à 6 h
dans le bulletin coûte plus cher qu'un bulletin en retard.
"""
from __future__ import annotations

import pandas as pd

from . import config


class ViolationContrat(Exception):
    """Une règle du contrat de données n'est pas respectée."""


def _verifier(condition: bool, regle: str, detail: str = "") -> None:
    if not condition:
        raise ViolationContrat(f"[{regle}] {detail}".strip())


# Variation journalière maximale acceptée. Au-delà, ce n'est plus de la
# volatilité mais une donnée corrompue (erreur de virgule, mauvaise devise).
# Même la dévaluation du naira en 2023 (~-40 %) a été étalée sur 2 jours.
VARIATION_MAX_JOUR = 0.30


def valider_taux(df: pd.DataFrame) -> pd.DataFrame:
    """Contrat des taux de change. Renvoie df inchangé si tout est conforme."""
    # R1 — schéma : colonnes attendues
    attendues = {"date", "devise", "taux", "source"}
    _verifier(attendues.issubset(df.columns), "R1-schema",
              f"colonnes manquantes : {attendues - set(df.columns)}")
    # R2 — types : date en datetime, taux numérique
    _verifier(pd.api.types.is_datetime64_any_dtype(df["date"]), "R2-type",
              "la colonne date n'est pas de type datetime")
    _verifier(pd.api.types.is_numeric_dtype(df["taux"]), "R2-type",
              "la colonne taux n'est pas numérique")
    # R3 — complétude : aucun taux manquant
    nb_nuls = int(df["taux"].isna().sum())
    _verifier(nb_nuls == 0, "R3-nuls", f"{nb_nuls} taux manquants")
    # R4 — domaine : taux strictement positifs
    nb_neg = int((df["taux"] <= 0).sum())
    _verifier(nb_neg == 0, "R4-positif", f"{nb_neg} taux négatifs ou nuls")
    # R5 — unicité : une seule valeur par (date, devise)
    nb_doublons = int(df.duplicated(["date", "devise"]).sum())
    _verifier(nb_doublons == 0, "R5-doublons", f"{nb_doublons} doublons (date, devise)")
    # R7 — temporalité : pas de date dans le futur (vérifiée avant R6, qui
    # s'appuie sur la dernière date)
    derniere = df["date"].max()
    _verifier(derniere <= pd.Timestamp.today().normalize() + pd.Timedelta(days=1),
              "R7-futur", f"date future détectée : {derniere.date()}")
    # R6 — périmètre : toutes les devises présentes à la dernière date
    presentes = set(df.loc[df["date"] == derniere, "devise"])
    manquantes = set(config.DEVISES) - presentes
    _verifier(not manquantes, "R6-perimetre", f"devises absentes le {derniere.date()} : {manquantes}")
    # R8 — plausibilité : pas de variation journalière > 30 %
    variations = (df.sort_values("date").groupby("devise")["taux"]
                  .pct_change().abs().dropna())
    nb_sauts = int((variations > VARIATION_MAX_JOUR).sum())
    _verifier(nb_sauts == 0, "R8-saut",
              f"{nb_sauts} variations journalières > {VARIATION_MAX_JOUR:.0%}")
    return df


def valider_macro(df: pd.DataFrame) -> pd.DataFrame:
    """Contrat des indicateurs macroéconomiques."""
    attendues = {"pays", "annee", "indicateur", "valeur"}
    _verifier(attendues.issubset(df.columns), "M1-schema",
              f"colonnes manquantes : {attendues - set(df.columns)}")
    _verifier(not df.duplicated(["pays", "annee", "indicateur"]).any(),
              "M2-doublons", "doublons (pays, année, indicateur)")
    # Les valeurs manquantes sont normales à la Banque mondiale (année non
    # publiée) : on les tolère, mais il faut AU MOINS une inflation par pays.
    infl = df[(df["indicateur"] == "inflation_pct") & df["valeur"].notna()]
    sans_infl = set(config.DEVISES.values()) - set(infl["pays"])
    _verifier(not sans_infl, "M3-couverture", f"aucune inflation pour : {sans_infl}")
    # Inflation plausible : entre -10 % et 1 000 %
    hors_bornes = infl[(infl["valeur"] < -10) | (infl["valeur"] > 1000)]
    _verifier(hors_bornes.empty, "M4-domaine",
              f"inflation hors bornes : {hors_bornes[['pays', 'annee', 'valeur']].values.tolist()}")
    return df


def valider_table_analytique(df: pd.DataFrame) -> pd.DataFrame:
    """Contrôle final avant chargement : clé unique et jointure complète."""
    _verifier(df["cle"].is_unique, "T1-cle", "clé de chargement non unique")
    _verifier(df["inflation_pct"].notna().all(), "T2-jointure",
              "lignes sans inflation après jointure taux × macro")
    return df
