# Plan de soutenance — 10 minutes

## 0:00 – 2:00 · Le problème, expliqué au directeur
- « Aujourd'hui, une personne recopie des taux à la main chaque matin. Si elle est absente, il n'y a pas de bulletin. »
- « Le même jour, Goma et Kinshasa n'appliquent pas le même taux : un client malin peut acheter dans une ville, vendre dans l'autre, et c'est votre marge qui part. »
- « Vous n'avez aucun historique : impossible de dire si le franc devient plus instable. »
- Ce que vous avez maintenant : un bulletin à 6 h, fiable, et une alerte quand ça bouge anormalement.

## 2:00 – 5:00 · Démonstration en direct
1. Dans n8n, ouvrir le workflow « Kadea Finance – Bulletin devises 6h » et cliquer **Execute workflow**. Montrer le chemin vert : HTTP → bulletin rédigé → IF → Gmail. Ouvrir l'e-mail reçu. Dans la fenêtre de `api_pipeline.py`, on voit les logs : taux réels récupérés, Banque mondiale en échec puis repli, contrat respecté.
   - Montrer le déclencheur planifié (05:45, heure de Goma) : « demain matin, personne n'a besoin de cliquer ».
   - Arrêter `api_pipeline.py` et relancer : la branche d'échec prévient l'équipe data.
2. `python run_pipeline.py` deux fois dans un terminal. Ouvrir `data/journal_execution.csv` : la 2ᵉ ligne indique **0 nouvelle ligne**, c'est l'idempotence.
3. `python run_pipeline.py --hors-ligne` : « même sans Internet, le bulletin sort ».
4. `python -m pytest -q` : 15 tests, dont 8 corruptions rejetées.
5. Ouvrir `output/dashboard.html` : les cartes du haut d'abord (vue de 6 h), puis un ou deux graphiques.

*Plan B si le réseau tombe pendant la démo : c'est le mode hors ligne, et c'est une démonstration en soi.*

## 5:00 – 8:00 · Résultats et ce qu'ils changent
- **Écart d'agences** : ~10 % des jours au-delà de 1,5 %. → Publier un taux de référence unique à 6 h, avec une marge par agence plafonnée.
- **Contexte régional** : NGN et GHS se déprécient le plus et suivent l'inflation ; le CDF est modéré sur la période. *(Préciser que l'historique est synthétique.)*
- **Modèle** : il ne bat pas le taux du jour. → Ne pas prédire, mais **se couvrir** : utiliser l'intervalle à 95 % (environ ±50 CDF) comme coussin sur les engagements à 7 jours.
- **Alertes** : |z| > 3, soit moins d'une fausse alerte par an et par devise. Le seuil est un choix de coût, pas un chiffre magique.

## 8:00 – 10:00 · Architecture, limites, et une semaine de plus
- Python pour ce qui doit être correct et testé ; n8n pour ce qui doit être facile à changer (horaires, destinataires).
- Limites honnêtes : historique synthétique, taux officiel ≠ taux parallèle, cotations d'agences simulées.
- Avec une semaine de plus :
  - brancher les vraies saisies des agences ;
  - ajouter une source de taux parallèle ;
  - déployer n8n sur un serveur ;
  - réentraîner le modèle sur des données réelles.

## Questions probables, et réponses
- **Pourquoi `shift(1)` dans le z-score ?** Pour que le jour testé ne fasse pas partie de sa propre référence. Sinon, une grosse variation gonfle l'écart-type et masque sa propre alerte.
- **Pourquoi un trou de 7 jours entre l'entraînement et le test ?** La cible du jour *t* utilise le taux de *t+7*. Sans le trou, les dernières cibles d'entraînement « voient » la période de test : c'est une fuite.
- **Pourquoi prédire le rendement et pas le taux ?** Le taux n'est pas stationnaire, le rendement l'est à peu près. Un modèle sur les niveaux apprend juste « le taux d'hier ».
- **Pourquoi `merge_asof` ?** La macro est annuelle et publiée en retard. On prend la dernière année disponible, jamais une année future.
- **Pourquoi lever une exception plutôt qu'un avertissement ?** Un bulletin faux envoyé aux agences coûte plus cher qu'un bulletin en retard.
- **Comment éviter les doublons ?** Clé `date_devise` + `INSERT … ON CONFLICT DO UPDATE`.
- **Comment l'IA t'a-t-elle aidé ?** Voir la note d'architecture, section 6.
