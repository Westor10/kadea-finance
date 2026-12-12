# Note d'architecture — Observatoire des devises Kadea Finance

## 1. Le flux complet

```mermaid
flowchart LR
    A["⏰ n8n Schedule Trigger<br/>05:45 heure de Goma = 03:45 UTC"] --> B["n8n HTTP Request<br/>POST 127.0.0.1:8000/executer<br/>(api_pipeline.py)"]
    subgraph Python ["Python (src/kadea)"]
        B --> C["1. Extraction<br/>open.er-api.com + Banque mondiale<br/>3 tentatives, repli synthétique"]
        C --> D{"2. Contrat<br/>14 règles bloquantes"}
        D -- violation --> X["❌ Exception<br/>HTTP 500"]
        D -- conforme --> E["3. Transformation<br/>taux croisés, z-score,<br/>volatilité, jointure macro"]
        E --> F["4. Chargement<br/>SQLite UPSERT + CSV"]
        F --> G["Modèle J+7<br/>Tableau de bord HTML"]
        G --> H["5. Payload JSON<br/>+ journal d'exécution"]
    end
    H --> R["n8n Code<br/>rédige le message"]
    R --> I["n8n IF : statut = ALERTE ?"]
    I -- oui --> J["📧 Gmail Direction + trésorerie<br/>message prioritaire"]
    I -- non --> K["📧 Gmail Agences<br/>bulletin du jour"]
    X --> L["🔧 n8n sortie d'erreur<br/>Gmail équipe data"]
```

*Version texte :* n8n (déclencheur 05:45 heure de Goma) → appel HTTP à `api_pipeline.py` → extraction (reprise + repli) → contrat bloquant → transformation → chargement idempotent → modèle + tableau de bord → JSON renvoyé à n8n, qui rédige le message et le route selon `statut` ; en cas d'échec (HTTP 500 ou API Python arrêtée), la sortie d'erreur du nœud HTTP prévient l'équipe data. Le workflow est fourni : `n8n/kadea_bulletin_devises.json`.

## 2. Étape par étape : No-Code ou Python ?

| Étape | Outil | Pourquoi |
|---|---|---|
| Déclenchement quotidien | **No-Code** (n8n Schedule Trigger) | Visible et modifiable par un non-développeur, avec un historique des exécutions intégré |
| Extraction + reprise sur erreur | **Python** | Le repli synthétique et l'attente progressive sont de la logique, pas de la plomberie |
| Contrat de données | **Python** | Doit être **testé** (15 tests pytest), ce qu'un nœud no-code ne permet pas |
| Transformation, z-score, `merge_asof` | **Python** (pandas) | Calculs vectorisés et alignement temporel impossibles proprement en no-code |
| Chargement idempotent | **Python** + SQLite | L'UPSERT SQL garantit l'absence de doublon par construction |
| Modèle prédictif | **Python** (scikit-learn) | Évident |
| Tableau de bord | **Python** (Plotly → un HTML) | Un fichier autonome, sans licence Power BI, ouvrable sur téléphone |
| Rédaction, routage et envoi des messages | **No-Code** (n8n Code + IF + Gmail) | Changer un destinataire ou un canal (WhatsApp, e-mail, Teams) ne doit pas demander de redéploiement |
| Alerte en cas d'échec | **No-Code** (sortie d'erreur du nœud HTTP) | Couvre aussi le cas où Python ne répond pas du tout |
| Pont n8n ↔ Python | **Python** (`api_pipeline.py`, HTTP local) | n8n n'exécute pas de pandas ; une API locale garde les deux mondes séparés et testables |

**Principe :** Python pour tout ce qui doit être *correct et testé*, No-Code pour tout ce qui doit être *facile à changer* par l'équipe métier.

## 3. Mise en production

- **Où** : un petit serveur (VPS Linux ou poste dédié au siège de Kinshasa) qui héberge n8n et l'API Python (`api_pipeline.py`, lancée comme service). Alternative sans serveur : GitHub Actions planifié (exemple dans `scheduler/github_actions_example.yml`). Pour un test sur un poste Windows : Planificateur de tâches + `scheduler/run_daily.bat`.
- **Fréquence** : une fois par jour à **03:45 UTC**. Point d'attention : Kinshasa est en UTC+1, Lubumbashi et Goma en UTC+2. Pour que le bulletin soit prêt à 6 h *dans toutes les agences*, il faut viser 6 h à Goma, soit 04:00 UTC. L'API de taux se met à jour vers 00:00 UTC, donc les données sont fraîches.
- **Qui est prévenu** :
  - chaque jour : agences et trésorerie reçoivent le bulletin (statut `RAS`) ;
  - si `statut = ALERTE` : la direction générale et le trésorier reçoivent un message prioritaire ;
  - si le pipeline échoue (exception, contrat violé) : l'équipe data reçoit l'erreur et le `run_id`. Le journal `data/journal_execution.csv` garde la trace de chaque passage.
- **Règles d'alerte justifiées** :
  - **|z| > 3 sur 30 jours** : environ 0,3 % de fausses alertes théoriques, soit moins d'une par an et par devise ;
  - **écart Goma/Kinshasa > 1,5 %** : au-delà de la marge de change habituelle (1 à 2 %), un client peut faire de l'arbitrage entre les deux agences.

## 4. Limites (toutes)

1. **L'historique des taux est synthétique.** L'API gratuite ne donne que le taux du jour. L'historique est amorcé avec 365 jours simulés, calés sur le taux réel du jour, et se remplace par du réel au fil des exécutions : une ligne réelle n'est jamais écrasée par une synthétique. Les conclusions sur la volatilité et le modèle sont donc **à refaire après 6 à 12 mois de collecte réelle**.
2. **La Banque mondiale est instable** : erreur 502 pendant une partie du développement, réponse normale ensuite. Selon le moment d'exécution, les indicateurs macro sont réels ou synthétiques ; la colonne `source` l'indique toujours.
3. **L'inflation de la RDC n'est plus publiée par la Banque mondiale depuis 2016.** Le pipeline la signale comme périmée (plus de 3 ans), l'exclut de la comparaison dépréciation × inflation et le dit dans le tableau de bord. Il faut brancher une source nationale (BCC, INS RDC) : c'est la première amélioration à faire, puisque le CDF est la devise prioritaire.
3 bis. **La macro est annuelle et publiée avec retard** : l'inflation 2025 est appliquée aux taux de 2026. La colonne `annee_macro` le rend visible, mais la comparaison dépréciation × inflation reste approximative.
4. **Le taux officiel n'est pas le taux du marché.** open.er-api.com donne un taux de référence, pas le taux parallèle de Kinshasa ou Goma, qui peut s'en écarter fortement.
5. **Les cotations Kinshasa/Goma sont simulées.** Il faudra les remplacer par les saisies réelles des agences.
6. **Le modèle ne bat pas la référence naïve.** Il ne doit pas servir à fixer des taux ; seul l'intervalle à 95 % est utile, comme coussin de risque.
7. **Les seuils des régimes** (stable / sous tension / volatil) sont des terciles de l'échantillon : ils sont relatifs et devront être recalibrés.
8. **SQLite** suffit pour un seul serveur. Un accès multi-agences demanderait PostgreSQL.
9. **Les envois Gmail partent tous vers une seule adresse** pour la démonstration. En production, il faudrait des listes de diffusion distinctes (direction, agences, équipe data) et un compte d'envoi dédié.
10. **L'API Python est protégée par un simple jeton partagé** (en-tête `X-Kadea-Jeton`). Elle écoute sur toutes les interfaces, car n8n tourne dans Docker. En production : un jeton secret hors du code, HTTPS, et un pare-feu limité au serveur n8n.

## 5. Données personnelles et Code du numérique

Le flux actuel ne traite **aucune donnée personnelle** : des taux de change, des agrégats macroéconomiques et des cotations par agence. Il n'est donc pas concerné par les obligations de protection des données personnelles du Code du numérique de la RDC (ordonnance-loi n° 23/010 du 13 mars 2023).

Si le pipeline était étendu aux **opérations de transfert des clients** (pour détecter des anomalies par client), il faudrait :
- une finalité déterminée et une base légale ;
- la **minimisation** : pseudonymiser l'identifiant client et ne garder que les champs utiles ;
- une durée de conservation limitée ;
- la sécurisation : chiffrement, accès restreint ;
- l'information des clients, et les formalités prévues auprès de l'autorité de protection des données ;
- une attention particulière aux **transferts hors de RDC**, par exemple un serveur ou un webhook hébergé à l'étranger.

Le payload envoyé par webhook ne contiendrait alors que des agrégats, jamais de données nominatives.

## 6. Usage de l'IA générative

J'ai utilisé **Claude (Anthropic)** comme assistant de développement :
- pour structurer le projet en modules ;
- pour écrire une première version du code (extraction, contrat, UPSERT SQLite, tableau de bord Plotly) et des tests ;
- pour relire la rédaction.

J'ai ensuite exécuté, vérifié et ajusté chaque bloc, notamment :
- l'ordre des règles du contrat ;
- le calage de l'historique synthétique ;
- le trou de 7 jours contre la fuite de données ;
- l'interprétation honnête du modèle.

Je suis en mesure d'expliquer chaque ligne du rendu.
