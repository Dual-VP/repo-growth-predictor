# Module `mlflow`

## Rôle

[`entrypoint.py`](../mlflow/entrypoint.py) démarre le serveur MLflow avec
authentification Basic. MLflow reçoit les runs et modèles du module
[`ml`](ml.md), expose son interface sur le port `5000` et sert les artefacts
depuis un volume local ou Azure Blob Storage.

## Backend et stockage des artefacts

Le **backend store URI** (`MLFLOW_BACKEND_STORE_URI`) est l'URL de connexion à
la base PostgreSQL où MLflow conserve les métadonnées : expériences, runs,
paramètres, métriques, versions de modèles et comptes d'authentification.
Ce n'est pas l'URL publique de l'interface MLflow ni le stockage des fichiers
de modèles.

Les fichiers volumineux (modèles, graphiques et autres artefacts) sont
enregistrés à part dans `MLFLOW_ARTIFACTS_DESTINATION`. Localement, Compose
utilise `/mlartifacts` et un volume Docker. En Azure, pointer vers un
conteneur privé Azure Blob Storage et fournir les identifiants de stockage.
Les snapshots `repo_metrics` ont leur propre base et leur propre variable de
connexion côté entraînement.

```mermaid
flowchart LR
    Trainer[Job ml/train.py] -->|URI HTTP + Basic Auth| Server[Serveur MLflow]
    Server -->|runs, paramètres, métriques, comptes| DB[(PostgreSQL backend)]
    Server -->|modèles et artefacts| Store[(Volume local ou Azure Blob)]
    Browser[Navigateur] -->|interface Web / port 5000| Server
```

## Configuration

| Variable | Rôle |
|---|---|
| `MLFLOW_BACKEND_STORE_URI` | URL PostgreSQL persistante du backend MLflow; requise. |
| `MLFLOW_ARTIFACTS_DESTINATION` | Destination des artefacts; requise. |
| `MLFLOW_AUTH_ADMIN_USERNAME` | Nom de l'administrateur initial; requis. |
| `MLFLOW_AUTH_ADMIN_PASSWORD` | Mot de passe administrateur initial; conserver comme secret. |
| `MLFLOW_FLASK_SERVER_SECRET_KEY` | Clé secrète du serveur; requise. |
| `MLFLOW_SERVER_ALLOWED_HOSTS` | Hôtes autorisés; en production, restreindre au nom d'hôte réel. |
| `MLFLOW_SERVER_CORS_ALLOWED_ORIGINS` | Facultatif, pour autoriser une origine Web spécifique. |
| `AZURE_STORAGE_CONNECTION_STRING` | Identifiants Blob Storage; requis pour le compte Azure concerné. |
| `AZURE_STORAGE_ACCESS_KEY` | Méthode alternative d'authentification Blob, si configurée. |

Les variables `MLFLOW_TRACKING_URI`, `MLFLOW_TRACKING_USERNAME` et
`MLFLOW_TRACKING_PASSWORD` sont utilisées par les **clients** d'entraînement,
pas pour remplacer la configuration backend du serveur.

## Docker et utilisation locale

Le profil `mlflow` de Compose partage localement PostgreSQL et utilise le
volume persistant `mlflow_artifacts` :

```bash
docker compose --profile mlflow up -d postgres mlflow
docker compose logs -f mlflow
```

L'interface est disponible à `http://localhost:5000` et requiert HTTP Basic.
Configurez le client d'entraînement avec les identifiants de l'utilisateur
MLflow :

```bash
export MLFLOW_TRACKING_URI='http://localhost:5000'
export MLFLOW_TRACKING_USERNAME='admin'
export MLFLOW_TRACKING_PASSWORD='<mot-de-passe>'
```

Le contexte de build est la racine du dépôt :

```bash
docker build -f mlflow/Dockerfile -t repo-growth-mlflow:latest .
```

## Déploiement Azure

Publier le conteneur dans Azure Container Registry, puis l'exécuter dans
Azure Container Apps avec le port cible `5000` :

```bash
az acr login --name <nom-acr>
docker tag repo-growth-mlflow:latest <nom-acr>.azurecr.io/repo-growth-mlflow:latest
docker push <nom-acr>.azurecr.io/repo-growth-mlflow:latest
```

Configurer les variables backend, artefacts, hôtes autorisés et authentification
dans Container Apps. Définir les mots de passe, la clé serveur et les
identifiants de stockage comme secrets Azure, puis référencer ces secrets
depuis les variables d'environnement. La base PostgreSQL et le compte Blob
doivent être accessibles depuis le réseau du conteneur; activer TLS vers
PostgreSQL et restreindre l'accès réseau en production.

Pour les artefacts Blob, `MLFLOW_ARTIFACTS_DESTINATION` est une URI de
conteneur, par exemple `wasbs://<container>@<account>.blob.core.windows.net/mlflow`.
Utilisez une configuration de stockage Azure compatible avec l'image MLflow
et testez le dépôt puis le téléchargement d'un artefact avant le déploiement
du job d'entraînement.

Le serveur MLflow est distinct du job `ml` et de l'API. Il doit rester
disponible et conserver durablement PostgreSQL et Blob Storage pour que les
runs et leurs artefacts restent accessibles après un redémarrage.
