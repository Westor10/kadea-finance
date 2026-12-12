"""Livrable 2 — Modèle prédictif : USD/CDF à 7 jours (régression).

Choix : on prédit le RENDEMENT log sur 7 jours, pas le niveau du taux.
Un taux de change n'est pas stationnaire (il monte tendanciellement) :
un modèle entraîné sur des niveaux apprend surtout "le taux d'hier", et
extrapole mal au-delà des valeurs vues. Le rendement, lui, est stable.

Modèle : régression Ridge sur 4 variables connues au jour t (aucune
information du futur). Référence naïve : "le taux dans 7 jours = le taux
d'aujourd'hui" (marche aléatoire), très difficile à battre en change.

Découpage : chronologique, 80 % / 20 %, avec un trou de 7 jours entre
la fin de l'entraînement et le début du test. Sans ce trou, la cible des
7 derniers jours d'entraînement chevaucherait la période de test (fuite).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

HORIZON = 7
VARIABLES = ["rdt_1j", "rdt_7j", "rdt_30j", "vol_30j"]


def preparer(serie: pd.Series) -> pd.DataFrame:
    """serie : taux USD/CDF indexé par date (journalier)."""
    df = pd.DataFrame({"taux": serie.astype(float)})
    log_taux = np.log(df["taux"])
    df["rdt_1j"] = log_taux.diff(1)
    df["rdt_7j"] = log_taux.diff(7)
    df["rdt_30j"] = log_taux.diff(30)
    df["vol_30j"] = df["rdt_1j"].rolling(30).std()
    df["cible"] = log_taux.shift(-HORIZON) - log_taux   # rendement futur à 7 j
    df["taux_futur"] = df["taux"].shift(-HORIZON)
    return df.dropna(subset=VARIABLES)


def _metriques(reel, predit, base) -> dict:
    reel, predit = np.asarray(reel), np.asarray(predit)
    sens_reel = np.sign(reel - np.asarray(base))
    sens_predit = np.sign(predit - np.asarray(base))
    return {
        "MAE": mean_absolute_error(reel, predit),
        "RMSE": float(np.sqrt(mean_squared_error(reel, predit))),
        "MAPE_pct": float(np.mean(np.abs((reel - predit) / reel)) * 100),
        # % de fois où le modèle annonce le bon sens (hausse/baisse)
        "precision_directionnelle_pct": float(np.mean(sens_reel == sens_predit) * 100),
    }


def entrainer_et_evaluer(serie: pd.Series, part_test: float = 0.2) -> dict:
    data = preparer(serie)
    apprentissage = data.dropna(subset=["cible"])
    n_test = int(len(apprentissage) * part_test)
    test = apprentissage.iloc[-n_test:]
    train = apprentissage.iloc[: -n_test - HORIZON]       # trou de 7 jours
    assert train.index.max() < test.index.min(), "fuite : le train touche le test"

    modele = make_pipeline(StandardScaler(), Ridge(alpha=1.0))
    modele.fit(train[VARIABLES], train["cible"])

    pred_modele = test["taux"] * np.exp(modele.predict(test[VARIABLES]))
    pred_naif = test["taux"]                               # marche aléatoire
    # Référence "toujours en hausse" pour juger la précision directionnelle
    # (le CDF se déprécie tendanciellement : dire "ça monte" est facile).
    m_modele = _metriques(test["taux_futur"], pred_modele, test["taux"])
    m_naif = _metriques(test["taux_futur"], pred_naif, test["taux"])
    m_naif["precision_directionnelle_pct"] = float(
        np.mean(test["taux_futur"] > test["taux"]) * 100)  # = "toujours hausse"

    metriques = pd.DataFrame({"modele_ridge": m_modele, "reference_naive": m_naif}).T
    gain_mae_pct = (1 - m_modele["MAE"] / m_naif["MAE"]) * 100

    predictions = pd.DataFrame({
        "date_cible": test.index + pd.Timedelta(days=HORIZON),
        "reel": test["taux_futur"].values,
        "modele": pred_modele.values,
        "naif": pred_naif.values,
    })

    # Prévision opérationnelle : réentraîné sur TOUT l'historique disponible
    modele.fit(apprentissage[VARIABLES], apprentissage["cible"])
    dernier = data.iloc[[-1]]
    taux_prevu = float(dernier["taux"].iloc[0] * np.exp(modele.predict(dernier[VARIABLES])[0]))
    # Intervalle indicatif : ± 1,96 x écart-type des erreurs de test
    erreurs = test["taux_futur"] - pred_modele
    marge = float(1.96 * erreurs.std())
    prevision = {
        "date_base": dernier.index[0].strftime("%Y-%m-%d"),
        "date_cible": (dernier.index[0] + pd.Timedelta(days=HORIZON)).strftime("%Y-%m-%d"),
        "taux_actuel": round(float(dernier["taux"].iloc[0]), 2),
        "taux_prevu": round(taux_prevu, 2),
        "intervalle_95": [round(taux_prevu - marge, 2), round(taux_prevu + marge, 2)],
        "bat_la_reference": bool(gain_mae_pct > 0),
    }
    coefficients = dict(zip(VARIABLES, modele[-1].coef_.round(5)))
    return {"metriques": metriques, "gain_mae_pct": gain_mae_pct,
            "predictions": predictions, "prevision": prevision,
            "coefficients": coefficients,
            "periode_train": (train.index.min(), train.index.max()),
            "periode_test": (test.index.min(), test.index.max())}
