# Kadea Finance — Observatoire automatisé des devises africaines

Capstone 3 · Data Analyst · Kadea Academy

Chaque matin, sans intervention humaine, ce pipeline :
1. récupère les taux de change (open.er-api.com) et les indicateurs macro (Banque mondiale) ;
2. les valide avec un contrat de données bloquant ;
3. calcule les taux croisés, la volatilité, les alertes et l'écart Goma/Kinshasa ;
4. charge le tout sans doublon dans SQLite ;
5. produit un tableau de bord et un bulletin JSON prêt pour un webhook.

Périmètre : CDF, NGN, KES, ZAR, GHS, RWF, XAF, XOF.

## Livrables

| Livrable | Fichier |
|---|---|
| 1. Pipeline (notebook) | [`notebooks/kadea_finance.ipynb`](notebooks/kadea_finance.ipynb), qui appelle le code de `src/kadea/` |
| 2. Modèle prédictif (USD/CDF à 7 jours) | `src/kadea/model.py`, analysé dans le notebook |
| 3. Tableau de bord interactif | **En ligne : https://westor10.github.io/kadea-finance/output/dashboard.html** (fichier : [`output/dashboard.html`](output/dashboard.html)) |
| Automatisation n8n | [`n8n/kadea_bulletin_devises.json`](n8n/kadea_bulletin_devises.json) (à importer dans n8n) + `api_pipeline.py` |
| 4. Note d'architecture | [`docs/note_architecture.md`](docs/note_architecture.md) |
| 5. Soutenance | [`docs/soutenance.md`](docs/soutenance.md) |

## Structure

```
src/kadea/
  config.py      chemins, périmètre, seuils d'alerte, MODE_HORS_LIGNE
  sources.py     Bloc 1 Extraction : API + reprise + générateur synthétique
  contract.py    Bloc 2 Validation : 14 règles bloquantes
  transform.py   Bloc 3 Transformation : table analytique unique
  load.py        Bloc 4 Chargement : UPSERT idempotent SQLite
  notify.py      Bloc 5 Notification : payload JSON + journal
  model.py       Régression Ridge vs référence naïve
  dashboard.py   Tableau de bord Plotly (un fichier HTML)
  pipeline.py    Orchestration + journal d'exécution
run_pipeline.py  Point d'entrée en ligne de commande (code de sortie 0/1)
api_pipeline.py  API locale appelée par n8n (POST /executer)
n8n/             Workflow n8n (déclencheur 6 h, routage, Gmail) + docker-compose
tests/           15 tests pytest (contrat, idempotence, reprise, repli)
scheduler/       Planificateur Windows + exemple GitHub Actions
data/            Base SQLite + journal d'exécution
output/          table_analytique.csv, payload_webhook.json, dashboard.html
```

## Lancer

```bash
pip install -r requirements.txt
python run_pipeline.py               # API réelles, repli automatique
python run_pipeline.py --hors-ligne  # tout en synthétique (MODE_HORS_LIGNE)
python -m pytest -q                  # 15 tests
```

## Automatisation avec n8n

Le workflow `n8n/kadea_bulletin_devises.json` est déjà importé dans n8n (« Kadea Finance – Bulletin devises 6h »).

1. Démarrer Docker Desktop, puis n8n : `docker start n8n` → http://localhost:5678.
2. Lancer l'API Python et laisser la fenêtre ouverte : `python api_pipeline.py` (port 8000).
3. Dans n8n, ouvrir le workflow et cliquer **Execute workflow** (démo), ou **Active** pour l'envoi automatique chaque jour à 05:45, heure de Goma.

Flux : déclencheur → HTTP `POST host.docker.internal:8000/executer` (en-tête `X-Kadea-Jeton`) → rédaction du bulletin → `statut = ALERTE ?` → Gmail direction **ou** Gmail bulletin. Si l'appel HTTP échoue, la branche d'erreur envoie un Gmail à l'équipe data.

Si le conteneur n'existe plus : `cd n8n && docker compose up -d`, puis importer le JSON (menu **⋯ → Import from File**). Après l'import, choisir son identifiant Gmail dans les 3 nœuds Gmail et remplacer l'adresse d'exemple `direction@kadea-finance.example`.

## Résultats clés

- **Contrat de données** : 8 types de corruption injectés, 8 rejetés.
- **Idempotence** : 2ᵉ exécution = 0 ligne nouvelle, 0 doublon.
- **Écart Goma/Kinshasa** : environ 10 % des jours au-delà de 1,5 %. Recommandation : un taux de référence unique publié à 6 h.
- **Modèle J+7** : il ne bat pas la marche aléatoire, et c'est dit honnêtement. Seul l'intervalle à 95 % sert, comme marge de risque.

**Limite principale** : l'historique des taux et, pendant le développement, les données Banque mondiale (API en panne, erreur 502) sont synthétiques. Voir la note d'architecture, section 4.
