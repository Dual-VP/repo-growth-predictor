# Infrastructure partagée

## Rôle

L'infrastructure relie la collecte, la persistance, l'entraînement, le suivi
des expériences et le service de prédiction. Localement, Docker Compose lance
Kafka, PostgreSQL, le producer, le consumer et l'API. MLflow est activé avec
le profil Compose `mlflow`.

## Architecture

```mermaid
flowchart TB
    subgraph Local["Développement local - Docker Compose"]
        Producer[producer_github]
        Kafka[(Kafka KRaft)]
        Consumer[consumer_cleaner]
        PG[(PostgreSQL + volume pgdata)]
        Trainer[ml/train.py]
        MLflow[MLflow, profil mlflow]
        Artifacts[(Volume mlflow_artifacts)]
        API[API FastAPI]
        Producer --> Kafka --> Consumer --> PG
        PG --> Trainer --> MLflow
        MLflow --> PG
        MLflow --> Artifacts
        API --> Bundle[artifacts/repo_growth_model.pth]
    end
    subgraph Azure["Déploiement Azure"]
        ProducerJob[Container Apps Job<br/>producer]
        Worker[Container Apps worker<br/>consumer]
        EH[(Azure Event Hubs<br/>interface Kafka)]
        DB[(Azure PostgreSQL<br/>repo_metrics)]
        TrainJob[Container Apps Job<br/>entraînement ML]
        TrackingDB[(PostgreSQL<br/>backend MLflow)]
        Blob[(Azure Blob Storage)]
        MLServer[MLflow sur Container Apps]
        Service[API sur Container Apps]
        DB -->|cohort existant| ProducerJob
        ProducerJob --> EH
        EH --> Worker --> DB
        DB --> TrainJob --> MLServer
        MLServer --> TrackingDB
        MLServer --> Blob
        Blob -->|bundle sélectionné| Service
    end
```

## Développement local

Le fichier [`docker-compose.yml`](../docker-compose.yml) définit :

- un broker Kafka mono-nœud en mode KRaft, exposé sur `localhost:9092`;
- PostgreSQL exposé sur `localhost:5432`, avec les données conservées dans
  le volume `pgdata`;
- un consumer continu qui crée `repo_metrics` et écrit les snapshots;
- un producer ponctuel qui publie sur `github_repo_stats`;
- une API sur `localhost:8000`, qui monte `artifacts/` en lecture seule;
- un serveur MLflow optionnel sur `localhost:5000`, avec les runs dans
  PostgreSQL et les artefacts dans le volume `mlflow_artifacts`.

Configuration initiale :

```bash
cp .env.example .env
# Éditer .env avec des secrets et valeurs locales
docker compose up -d kafka postgres
docker compose up -d consumer_cleaner producer_github
```

Démarrer MLflow avec `docker compose --profile mlflow up -d mlflow`, et
l'API après avoir généré le bundle du modèle. En local, le Compose utilise la
même instance PostgreSQL pour les données `repo_metrics` et le backend
MLflow; en production, séparer ces bases ou au minimum leurs identifiants et
leurs droits.

## Azure

| Besoin | Service Azure adapté |
|---|---|
| Transport des événements | Azure Event Hubs avec protocole Kafka et `SASL_SSL`. |
| Snapshots collectés | Azure Database for PostgreSQL Flexible Server. |
| Runs MLflow | PostgreSQL accessible par le serveur MLflow; isoler la base en production. |
| Artefacts MLflow | Azure Blob Storage, avec accès privé au compte. |
| Tâche ponctuelle | Azure Container Apps Job pour le producer ou l'entraînement ML. |
| Consommateur permanent | Azure Container Apps worker sans ingress. |
| API de prédiction | Azure Container Apps avec ingress HTTP/HTTPS selon le besoin. |
| Images Docker | Azure Container Registry. |

Les conteneurs applicatifs ne doivent pas embarquer de mots de passe ou de
tokens. Injecter les variables sensibles depuis les secrets Container Apps,
activer TLS pour PostgreSQL et Event Hubs, et limiter les règles réseau aux
services qui doivent communiquer. Les adresses `localhost` de Compose ne
s'appliquent pas entre services Azure; utiliser le nom DNS du service
accessible dans le réseau et les URLs complètes correspondantes.

Les deux connexions PostgreSQL ont des rôles différents :

- `DATABASE_URL` dans le consumer et le job `ml` pointe vers `repo_metrics`;
- `MLFLOW_BACKEND_STORE_URI` dans le serveur MLflow pointe vers ses propres
  métadonnées et comptes.

`MLFLOW_TRACKING_URI` est une URL HTTP(S) du serveur MLflow, pas une URI
PostgreSQL. Azure Blob Storage stocke les artefacts MLflow; la connexion doit
être configurée dans l'environnement du serveur MLflow.

## Persistance et cycle de vie

En local, les volumes `pgdata` et `mlflow_artifacts` survivent à
`docker compose down`. La commande `docker compose down -v` supprime ces
volumes et donc les données locales. Le dossier `artifacts/` du modèle API
est un dossier du workspace monté dans le conteneur en développement; en
Azure, le modèle doit être inclus dans l'image de l'API ou rendu accessible
par un stockage persistant.
