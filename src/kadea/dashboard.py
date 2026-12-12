"""Livrable 3 — Tableau de bord (un seul fichier HTML interactif).

Organisé pour la lecture de 6 h : d'abord le CDF et les alertes, ensuite
le contexte régional. Règle : un graphique = une question = une phrase de
conclusion, calculée à partir des données (pas écrite à la main).
"""
from __future__ import annotations

import html
from datetime import datetime

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from . import config, transform

COULEURS = {"CDF": "#c0392b", "NGN": "#16a085", "KES": "#2980b9", "ZAR": "#8e44ad",
            "GHS": "#d35400", "RWF": "#27ae60", "XAF": "#7f8c8d", "XOF": "#95a5a6"}


def _style(fig: go.Figure, hauteur: int = 420) -> go.Figure:
    haut = fig.layout.margin.t if fig.layout.margin.t is not None else 40
    fig.update_layout(template="plotly_white", height=hauteur,
                      margin=dict(l=50, r=20, t=haut, b=40),
                      legend=dict(orientation="h", y=-0.18),
                      font=dict(family="Segoe UI, Arial", size=12))
    return fig


def graphique_base100(table: pd.DataFrame):
    fig = go.Figure()
    for devise in config.DEVISES:
        d = table[table["devise"] == devise]
        fig.add_trace(go.Scatter(x=d["date"], y=d["base100"], name=devise, mode="lines",
                                 line=dict(color=COULEURS[devise], width=3.5 if devise == "CDF" else 1.6)))
    groupes = {"Toutes": list(config.DEVISES), "CDF vs Est (KES, RWF)": ["CDF", "KES", "RWF"],
               "CDF vs volatiles (NGN, GHS)": ["CDF", "NGN", "GHS"],
               "CDF vs zones franc": ["CDF", "XAF", "XOF"]}
    fig.update_layout(margin=dict(t=70), updatemenus=[dict(type="buttons", direction="right",
        x=0, xanchor="left", y=1.02, yanchor="bottom", pad=dict(b=6),
        buttons=[dict(label=nom, method="update",
                      args=[{"visible": [d in membres for d in config.DEVISES]}])
                 for nom, membres in groupes.items()])])
    fig.update_xaxes(rangeselector=dict(x=1, xanchor="right", y=1.02, yanchor="bottom", buttons=[
        dict(count=1, label="1 mois", step="month", stepmode="backward"),
        dict(count=3, label="3 mois", step="month", stepmode="backward"),
        dict(step="all", label="Tout")]))
    fig.add_hline(y=100, line_dash="dot", line_color="grey")
    fig.update_yaxes(title="Base 100 (hausse = dépréciation vs USD)")
    dernier = table[table["date"] == table["date"].max()].set_index("devise")["base100"]
    rang = int(dernier.rank(ascending=False)["CDF"])
    conclusion = (f"Sur la période, le CDF a perdu {dernier['CDF'] - 100:.1f} % face à l'USD : "
                  f"il se classe {rang}{'ᵉʳ' if rang == 1 else 'ᵉ'} sur {len(dernier)} pour la dépréciation "
                  f"(le plus déprécié : {dernier.idxmax()}, +{dernier.max() - 100:.1f}).")
    return _style(fig, 460), conclusion


def graphique_volatilite(vol: pd.DataFrame):
    pivot = vol.pivot(index="devise", columns="mois", values="volatilite_pct").loc[list(config.DEVISES)]
    fig = px.imshow(pivot, aspect="auto", color_continuous_scale="YlOrRd",
                    labels=dict(color="Volatilité (%/jour)", x="Mois", y=""))
    fig.update_traces(hovertemplate="%{y} – %{x}<br>volatilité : %{z:.2f} %<extra></extra>")
    moy = pivot.mean(axis=1).sort_values(ascending=False)
    cdf_recent = pivot.loc["CDF"].iloc[-3:].mean()
    cdf_avant = pivot.loc["CDF"].iloc[:-3].mean()
    sens = "augmenté" if cdf_recent > cdf_avant else "baissé"
    conclusion = (f"Devises les plus instables : {', '.join(moy.index[:3])}. "
                  f"La volatilité du CDF a {sens} sur les 3 derniers mois "
                  f"({cdf_recent:.2f} % contre {cdf_avant:.2f} % avant).")
    return _style(fig, 380), conclusion


def graphique_inflation(table: pd.DataFrame):
    res = transform.depreciation_vs_inflation(table)
    res["libelle"] = res.apply(lambda r: f"{r['devise']} ({int(r['annee_macro'])}, périmée)"
                               if r["inflation_perimee"] else r["devise"], axis=1)
    frais, perimes = res[~res["inflation_perimee"]], res[res["inflation_perimee"]]
    fig = px.scatter(frais, x="inflation_pct", y="depreciation_annualisee_pct", text="libelle",
                     size="volatilite_moy_pct", color="devise", color_discrete_map=COULEURS,
                     labels={"inflation_pct": "Inflation (%, dernière année publiée)",
                             "depreciation_annualisee_pct": "Dépréciation annualisée vs USD (%)"})
    if not perimes.empty:  # points périmés : croix creuses, hors corrélation
        fig.add_trace(go.Scatter(x=perimes["inflation_pct"], y=perimes["depreciation_annualisee_pct"],
                                 text=perimes["libelle"], mode="markers+text", name="inflation périmée",
                                 marker=dict(symbol="x-open", size=14, color="#7f8c8d")))
    fig.update_traces(textposition="top center", showlegend=False)
    borne = max(res["inflation_pct"].max(), res["depreciation_annualisee_pct"].max()) * 1.1
    fig.add_trace(go.Scatter(x=[0, borne], y=[0, borne], mode="lines", name="dépréciation = inflation",
                             line=dict(dash="dot", color="grey"), showlegend=False))
    correlation = frais["inflation_pct"].corr(frais["depreciation_annualisee_pct"])
    conclusion = f"Corrélation inflation × dépréciation : {correlation:.2f} sur {len(frais)} pays aux données récentes. "
    cdf = res.set_index("devise").loc["CDF"]
    if cdf["inflation_perimee"]:
        conclusion += (f"Pour la RDC, la Banque mondiale ne publie plus l'inflation depuis {int(cdf['annee_macro'])} : "
                       f"la comparaison n'est pas possible et le CDF (dépréciation {cdf['depreciation_annualisee_pct']:.1f} %/an) "
                       "est exclu du calcul. Il faut brancher une source nationale (BCC / INS RDC).")
    else:
        conclusion += (f"Le CDF se déprécie de {cdf['depreciation_annualisee_pct']:.1f} %/an pour une inflation "
                       f"de {cdf['inflation_pct']:.1f} % ({int(cdf['annee_macro'])}) : "
                       + ("la perte de valeur est plus rapide que l'inflation."
                          if cdf["depreciation_annualisee_pct"] > cdf["inflation_pct"]
                          else "la monnaie perd moins vite que les prix ne montent."))
    return _style(fig, 420), conclusion


def graphique_predictions(resultat: dict):
    p = resultat["predictions"]
    fig = go.Figure([
        go.Scatter(x=p["date_cible"], y=p["reel"], name="Réel", line=dict(color="black", width=2)),
        go.Scatter(x=p["date_cible"], y=p["modele"], name="Modèle Ridge (J+7)", line=dict(color="#c0392b")),
        go.Scatter(x=p["date_cible"], y=p["naif"], name="Référence naïve (taux du jour)",
                   line=dict(color="grey", dash="dot")),
    ])
    prev = resultat["prevision"]
    fig.add_trace(go.Scatter(x=[pd.Timestamp(prev["date_cible"])], y=[prev["taux_prevu"]],
                             mode="markers", name="Prévision opérationnelle",
                             marker=dict(size=12, color="#c0392b", symbol="star"),
                             error_y=dict(type="data", symmetric=False,
                                          array=[prev["intervalle_95"][1] - prev["taux_prevu"]],
                                          arrayminus=[prev["taux_prevu"] - prev["intervalle_95"][0]])))
    fig.update_yaxes(title="CDF pour 1 USD")
    m = resultat["metriques"]
    gain = resultat["gain_mae_pct"]
    verdict = (f"le modèle réduit l'erreur moyenne de {gain:.1f} % par rapport à la référence naïve"
               if gain > 0 else
               f"le modèle NE bat PAS la référence naïve (erreur {-gain:.1f} % plus élevée) : "
               "à 7 jours, le meilleur prédicteur reste le taux du jour")
    conclusion = (f"Sur la période de test, MAE modèle = {m.loc['modele_ridge', 'MAE']:.1f} CDF, "
                  f"naïf = {m.loc['reference_naive', 'MAE']:.1f} CDF : {verdict}.")
    return _style(fig, 420), conclusion


def graphique_agences(ecarts: pd.DataFrame):
    e = ecarts.tail(90)
    fig = go.Figure([
        go.Bar(x=e["date"], y=e["ecart_pct"], name="Écart Goma / Kinshasa (%)",
               marker_color=["#c0392b" if a else "#95a5a6" for a in e["alerte_ecart"]]),
    ])
    for s in (config.SEUIL_ECART_AGENCES_PCT, -config.SEUIL_ECART_AGENCES_PCT):
        fig.add_hline(y=s, line_dash="dash", line_color="#c0392b")
    fig.update_yaxes(title="Écart (%)")
    part = ecarts["alerte_ecart"].mean() * 100
    conclusion = (f"Sur l'année, {part:.0f} % des jours ont un écart Goma/Kinshasa au-delà de "
                  f"{config.SEUIL_ECART_AGENCES_PCT} % (écart moyen {ecarts['ecart_pct'].mean():+.2f} %). "
                  "Un taux de référence unique publié à 6 h, avec une marge par agence plafonnée, supprime ce risque d'arbitrage.")
    return _style(fig, 340), conclusion


def _carte(titre: str, valeur: str, detail: str, alerte: bool = False) -> str:
    classe = "carte alerte" if alerte else "carte"
    return f'<div class="{classe}"><div class="t">{titre}</div><div class="v">{valeur}</div><div class="d">{detail}</div></div>'


def construire(table, vol, ecarts, resultat_modele, chemin=config.FICHIER_DASHBOARD) -> str:
    derniere = table["date"].max()
    jour = table[table["date"] == derniere].set_index("devise")
    cdf = jour.loc["CDF"]
    ecart_jour = ecarts.sort_values("date").iloc[-1]
    prev = resultat_modele["prevision"]
    alertes = [f"<li><b>{d}</b> : variation de {l['variation_pct']:+.2f} % (z = {l['zscore']:.1f})</li>"
               for d, l in jour.iterrows() if l["alerte"]]
    if ecart_jour["alerte_ecart"]:
        alertes.append(f"<li><b>Agences</b> : Goma s'écarte de Kinshasa de {ecart_jour['ecart_pct']:+.2f} %</li>")
    bloc_alertes = ("<ul>" + "".join(alertes) + "</ul>") if alertes else "<p>Aucune alerte ce matin.</p>"

    cartes = "".join([
        _carte("USD / CDF du jour", f"{cdf['taux']:,.0f}".replace(",", " "),
               f"{cdf['variation_pct']:+.2f} % sur 1 jour · source : {cdf['source']}", bool(cdf["alerte"])),
        _carte("Prévision J+7", f"{prev['taux_prevu']:,.0f}".replace(",", " "),
               f"intervalle 95 % : {prev['intervalle_95'][0]:,.0f} – {prev['intervalle_95'][1]:,.0f}"
               + ("" if prev["bat_la_reference"] else " · ⚠ ne bat pas le naïf")),
        _carte("Écart Goma / Kinshasa", f"{ecart_jour['ecart_pct']:+.2f} %",
               f"seuil : ±{config.SEUIL_ECART_AGENCES_PCT} %", bool(ecart_jour["alerte_ecart"])),
        _carte("Régime du mois (CDF)", str(cdf["regime"]),
               f"volatilité {cdf['volatilite_pct']:.2f} %/jour", cdf["regime"] == "volatil"),
    ])

    sections = []
    graphiques = [
        ("Le CDF s'est-il déprécié plus vite que ses voisins ?", graphique_base100(table)),
        ("Le taux appliqué à Goma s'écarte-t-il de Kinshasa ?", graphique_agences(ecarts)),
        ("Quelles devises sont les plus instables, et quand ?", graphique_volatilite(vol)),
        ("La dépréciation suit-elle l'inflation ?", graphique_inflation(table)),
        ("Peut-on anticiper l'USD/CDF à 7 jours ?", graphique_predictions(resultat_modele)),
    ]
    for i, (question, (fig, conclusion)) in enumerate(graphiques):
        div = fig.to_html(full_html=False, include_plotlyjs=(i == 0), config={"displaylogo": False})
        sections.append(f'<section><h2>{html.escape(question)}</h2>{div}'
                        f'<p class="conclusion">→ {html.escape(conclusion)}</p></section>')

    sources = ", ".join(sorted(table["source"].unique()))
    page = f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8">
<title>Kadea Finance – Bulletin devises {derniere:%d/%m/%Y}</title>
<style>
body {{ font-family: 'Segoe UI', Arial, sans-serif; margin: 0; background: #f4f6f8; color: #222; }}
header {{ background: #1f2d3d; color: white; padding: 18px 32px; }}
header h1 {{ margin: 0; font-size: 22px; }} header p {{ margin: 4px 0 0; opacity: .75; font-size: 13px; }}
main {{ max-width: 1150px; margin: 0 auto; padding: 20px; }}
.cartes {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; }}
.carte {{ background: white; border-radius: 8px; padding: 14px 16px; border-left: 5px solid #2980b9; }}
.carte.alerte {{ border-left-color: #c0392b; background: #fdecea; }}
.t {{ font-size: 12px; text-transform: uppercase; color: #666; }} .v {{ font-size: 28px; font-weight: 600; margin: 4px 0; }}
.d {{ font-size: 12px; color: #555; }}
.alertes {{ background: white; border-radius: 8px; padding: 10px 18px; margin: 14px 0; border-left: 5px solid #e67e22; }}
section {{ background: white; border-radius: 8px; padding: 14px 18px; margin: 14px 0; }}
h2 {{ font-size: 17px; margin: 4px 0 8px; }}
.conclusion {{ font-weight: 600; color: #1f2d3d; background: #eef3f8; padding: 8px 12px; border-radius: 6px; }}
footer {{ font-size: 12px; color: #777; text-align: center; padding: 16px; }}
</style></head><body>
<header><h1>Kadea Finance — Bulletin devises du {derniere:%d/%m/%Y}</h1>
<p>Généré automatiquement le {datetime.now():%d/%m/%Y à %H:%M} · sources : {html.escape(sources)}</p></header>
<main><div class="cartes">{cartes}</div>
<div class="alertes"><h2>Alertes du jour</h2>{bloc_alertes}</div>
{''.join(sections)}</main>
<footer>Pipeline Kadea Finance · seuils : |z| &gt; {config.SEUIL_ZSCORE} sur {config.FENETRE_ZSCORE} jours,
écart agences &gt; {config.SEUIL_ECART_AGENCES_PCT} % · les données marquées « synthetique » sont simulées.</footer>
</body></html>"""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(page, encoding="utf-8")
    return str(chemin)
