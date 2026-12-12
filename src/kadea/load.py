"""Bloc 4 — Chargement idempotent.

Principe : chaque ligne a une clé déterministe `AAAA-MM-JJ_DEVISE`.
L'écriture se fait en UPSERT (INSERT ... ON CONFLICT DO UPDATE) : relancer
le pipeline deux fois le même jour met à jour les lignes existantes au
lieu d'en créer de nouvelles. Zéro doublon, par construction.

Règle supplémentaire : une ligne issue d'une source RÉELLE n'est jamais
écrasée par une ligne synthétique. C'est ce qui permet à l'historique réel
de s'accumuler jour après jour.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from . import config

SCHEMA_TAUX = """
CREATE TABLE IF NOT EXISTS taux_bruts (
    cle     TEXT PRIMARY KEY,
    date    TEXT NOT NULL,
    devise  TEXT NOT NULL,
    taux    REAL NOT NULL CHECK (taux > 0),
    source  TEXT NOT NULL
)"""

SCHEMA_ANALYTIQUE_COLONNES = [
    "cle", "date", "devise", "pays", "taux", "source", "variation_pct", "base100",
    "zscore", "alerte", "mois", "volatilite_pct", "regime", "annee_macro",
    "inflation_pct", "pib_usd", "population", "pib_par_habitant_usd",
]


def connexion(chemin: Path = config.BASE_SQLITE) -> sqlite3.Connection:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    cnx = sqlite3.connect(chemin)
    cnx.execute(SCHEMA_TAUX)
    colonnes = ", ".join(f"{c} {'TEXT PRIMARY KEY' if c == 'cle' else ''}"
                         for c in SCHEMA_ANALYTIQUE_COLONNES)
    cnx.execute(f"CREATE TABLE IF NOT EXISTS table_analytique ({colonnes})")
    return cnx


def charger_taux_bruts(df: pd.DataFrame, cnx: sqlite3.Connection) -> int:
    """Upsert des taux bruts. Renvoie le nombre de lignes NOUVELLES."""
    avant = cnx.execute("SELECT COUNT(*) FROM taux_bruts").fetchone()[0]
    lignes = [(f"{d:%Y-%m-%d}_{dev}", f"{d:%Y-%m-%d}", dev, float(t), s)
              for d, dev, t, s in df[["date", "devise", "taux", "source"]].itertuples(index=False)]
    cnx.executemany("""
        INSERT INTO taux_bruts (cle, date, devise, taux, source)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(cle) DO UPDATE SET taux = excluded.taux, source = excluded.source
        WHERE taux_bruts.source = 'synthetique' OR excluded.source != 'synthetique'
    """, lignes)
    cnx.commit()
    return cnx.execute("SELECT COUNT(*) FROM taux_bruts").fetchone()[0] - avant


def lire_taux_reels(cnx: sqlite3.Connection) -> pd.DataFrame:
    """Historique réel accumulé lors des exécutions précédentes."""
    df = pd.read_sql("SELECT date, devise, taux, source FROM taux_bruts "
                     "WHERE source != 'synthetique'", cnx)
    df["date"] = pd.to_datetime(df["date"])
    return df


def charger_table_analytique(df: pd.DataFrame, cnx: sqlite3.Connection) -> int:
    """Upsert de la table analytique. Renvoie le nombre de lignes nouvelles."""
    avant = cnx.execute("SELECT COUNT(*) FROM table_analytique").fetchone()[0]
    a_ecrire = df[SCHEMA_ANALYTIQUE_COLONNES].copy()
    a_ecrire["date"] = a_ecrire["date"].dt.strftime("%Y-%m-%d")
    a_ecrire["alerte"] = a_ecrire["alerte"].astype(int)
    a_ecrire["annee_macro"] = a_ecrire["annee_macro"].astype("float")
    a_ecrire = a_ecrire.astype(object).where(a_ecrire.notna(), None)
    cols = SCHEMA_ANALYTIQUE_COLONNES
    maj = ", ".join(f"{c} = excluded.{c}" for c in cols if c != "cle")
    cnx.executemany(
        f"INSERT INTO table_analytique ({', '.join(cols)}) "
        f"VALUES ({', '.join('?' * len(cols))}) "
        f"ON CONFLICT(cle) DO UPDATE SET {maj}",
        a_ecrire.itertuples(index=False, name=None))
    cnx.commit()
    return cnx.execute("SELECT COUNT(*) FROM table_analytique").fetchone()[0] - avant


def compter_doublons(cnx: sqlite3.Connection) -> int:
    """Preuve d'idempotence : nombre de clés (date, devise) en double."""
    return cnx.execute("""
        SELECT COUNT(*) FROM (
            SELECT date, devise FROM table_analytique
            GROUP BY date, devise HAVING COUNT(*) > 1)
    """).fetchone()[0]


def exporter_csv(df: pd.DataFrame, chemin: Path = config.FICHIER_TABLE_ANALYTIQUE) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(chemin, index=False)  # écrasement complet = idempotent aussi
