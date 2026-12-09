# Repo Growth Predictor

Projet étudiant de **Master 2 Intelligence Artificielle**, réalisé dans le
cadre des cours de **MLOps** et **Big Data**. Le projet collecte des métriques
publiques de dépôts GitHub, les historise, entraîne un modèle de classification
et expose ses prédictions via une API.

Le modèle classe la trajectoire d'un dépôt parmi `croissance_rapide`,
`stagnation` et `abandon`. Les étiquettes sont construites à partir de
l'évolution observée dans les snapshots futurs : ce n'est pas une prédiction
officielle de GitHub.

## Architecture globale

```mermaid
flowchart LR
    GH[API GitHub] -->|dépôts et métriques| Producer[producer_github]
    Producer -->|github_repo_stats| Kafka[(Kafka local<br/>ou Azure Event Hubs)]
    Kafka --> Consumer[consumer_cleaner]
    Consumer -->|snapshots nettoyés| DB[(PostgreSQL<br/>repo_metrics)]
    DB -->|historique| Trainer[ml<br/>train.py / Container Apps Job]
    Trainer -->|runs, métriques, modèle| MLflow[Serveur MLflow]
    MLflow -->|métadonnées| TrackingDB[(PostgreSQL MLflow)]
    MLflow -->|artefacts| Blob[(Volume local<br/>ou Azure Blob Storage)]
    Trainer -->|bundle API .pth| Blob
    Blob -->|bundle sélectionné| API[API FastAPI]
    Client[Client HTTP] -->|Bearer token| API
    API -->|classe et probabilités| Client
```

PostgreSQL de `repo_metrics` contient les données Big Data collectées. Le
backend PostgreSQL de MLflow conserve séparément les expériences et les runs;
les fichiers de modèles et autres artefacts sont stockés dans le volume local
ou Azure Blob Storage. En production, ces usages peuvent utiliser des bases
PostgreSQL distinctes.

## Modules

| Module | Rôle |
|---|---|
| [`producer_github`](docs/producer_github.md) | Découvre des dépôts et envoie leurs métriques dans Kafka. |
| [`consumer_cleaner`](docs/consumer_cleaner.md) | Valide et transforme les messages Kafka en snapshots PostgreSQL. |
| [`ml`](docs/ml.md) | Entraîne, évalue et publie le bundle de modèle; exécutable comme job Docker. |
| [`mlflow`](docs/mlflow.md) | Suit les expériences, métriques, modèles et artefacts d'entraînement. |
| [`api`](docs/api.md) | Charge un bundle versionné et fournit les endpoints de prédiction. |
| [`infrastructure`](docs/infrastructure.md) | Décrit Kafka, PostgreSQL, les volumes et leurs équivalents Azure. |

Les pages par module documentent son fonctionnement, les choix de conception,
Docker, Azure et les commandes d'utilisation. Le
[guide d'utilisation général](docs/README.md) rassemble la configuration locale
et le lancement du pipeline complet.

## Démarrage rapide local

1. Copier `.env.example` vers `.env`, puis configurer au minimum `GITHUB_TOKEN`
   et les secrets nécessaires. Ne jamais committer `.env`.
2. Démarrer la collecte et l'historisation :

   ```bash
   docker compose up -d kafka postgres
   docker compose up -d producer_github consumer_cleaner
   ```

3. Démarrer MLflow localement si l'entraînement doit y enregistrer ses runs :

   ```bash
   docker compose --profile mlflow up -d mlflow
   ```

4. Entraîner depuis la racine du dépôt, après avoir collecté assez
   d'historique :

   ```bash
   python -m pip install -r ml/requirements.txt
   python ml/train.py --horizon-days 7
   ```

5. Démarrer l'API après la création de
   `artifacts/repo_growth_model.pth` :

   ```bash
   docker compose up -d --build api
   ```

L'API exige `API_AUTH_TOKEN` pour tous ses endpoints. Les commandes de test,
les options d'entraînement et les configurations Azure complètes sont dans
[`docs/`](docs/) : les guides de chaque module.
