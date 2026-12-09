# Module `api`

## Rôle

[`main.py`](../api/main.py) expose le modèle de croissance par une API
FastAPI. [`model_registry.py`](../api/model_registry.py) charge un ou plusieurs
bundles `.pth` ou `.joblib`, choisit la version par défaut et renvoie la classe
ainsi que les probabilités.

## Pourquoi cette conception ?

- L'API est découplée de PostgreSQL, Kafka et MLflow au démarrage : elle
  charge les artefacts locaux spécifiés par sa configuration.
- `MODEL_VERSIONS` permet de préparer plusieurs versions et de choisir
  ponctuellement celle utilisée par une requête.
- Tous les endpoints sont protégés par un Bearer token comparé en temps
  constant. Les limites de débit sont configurables séparément pour les
  requêtes générales et les prédictions.
- Les fichiers sérialisés sont du code/données désérialisés : charger
  uniquement les artefacts produits et contrôlés par l'équipe.

## Endpoints et flux

```mermaid
flowchart LR
    Client[Client HTTP] -->|Bearer token + JSON| API[FastAPI]
    API --> Auth[Authentification et rate limit]
    Auth --> Registry[ModelRegistry]
    Registry --> Bundle[Bundle local .pth ou .joblib]
    Registry -->|classe et probabilités| Client
```

| Endpoint | Usage |
|---|---|
| `GET /health` | Vérifie que l'application et le registre de modèles sont chargés. |
| `GET /models` | Liste les versions disponibles. |
| `POST /predict` | Prédit une classe; `?model_version=v1` sélectionne une version facultative. |

Chaque endpoint exige `Authorization: Bearer <API_AUTH_TOKEN>`. Sans jeton
valide, l'API répond `401`. La limite par défaut est `30/minute` pour
`/health` et `/models`, et `6/minute` pour `/predict`.

### Exemple de prédiction

```bash
curl -X POST 'http://localhost:8000/predict' \
  -H 'Authorization: Bearer <API_AUTH_TOKEN>' \
  -H 'Content-Type: application/json' \
  -d '{
    "stars": 120,
    "forks": 15,
    "watchers": 20,
    "open_issues": 5,
    "closed_issues": 30,
    "issue_resolution_ratio": 0.8571,
    "commits_last_4_weeks": 8,
    "contributors_count": 6,
    "is_archived": false,
    "repo_age_days": 420,
    "days_since_last_push": 3
  }'
```

Exemple de réponse :

```json
{
  "model_version": "v1",
  "prediction": "stagnation",
  "probabilities": {
    "abandon": 0.12,
    "croissance_rapide": 0.31,
    "stagnation": 0.57
  }
}
```

La sortie numérique est illustrative; les probabilités dépendent du modèle
chargé.

## Configuration

| Variable | Rôle |
|---|---|
| `API_AUTH_TOKEN` | Jeton Bearer requis; l'application refuse de démarrer s'il manque. |
| `MODEL_VERSIONS` | Facultatif, objet JSON `version: chemin` pour plusieurs modèles. |
| `MODEL_DIR` | Dossier de modèle simple si `MODEL_VERSIONS` est absent; défaut `artifacts`. |
| `MODEL_VERSION` | Version par défaut; doit correspondre à une clé configurée. |
| `API_RATE_LIMIT_BASE` | Limite pour `/health` et `/models`; défaut `30/minute`. |
| `API_RATE_LIMIT_MODEL` | Limite de `/predict`; défaut `6/minute`. |

Le bundle attendu par défaut est `artifacts/repo_growth_model.pth`. Compose
monte le dossier racine `artifacts/` sous `/app/artifacts` en lecture seule.
En production, le Dockerfile de l'API copie ce dossier dans l'image au build;
le bundle doit donc être présent avant de construire l'image.

## Docker et utilisation locale

Après avoir entraîné un modèle et créé
`artifacts/repo_growth_model.pth` :

```bash
docker compose up -d --build api
docker compose logs -f api
```

Les appels authentifiés peuvent être vérifiés ainsi :

```bash
curl http://localhost:8000/health \
  -H "Authorization: Bearer $API_AUTH_TOKEN"
curl http://localhost:8000/models \
  -H "Authorization: Bearer $API_AUTH_TOKEN"
```

Construire l'image sans Compose depuis la racine du dépôt :

```bash
docker build -f api/Dockerfile -t repo-growth-api:latest .
```

## Déploiement Azure

Publier `repo-growth-api:latest` dans Azure Container Registry et déployer
l'image dans Azure Container Apps avec le port cible `8000` et ingress HTTP
ou HTTPS selon l'architecture choisie. Le Dockerfile copie les modèles depuis
`artifacts/`; le bundle doit exister avant le build :

```bash
az acr login --name <nom-acr>
docker tag repo-growth-api:latest <nom-acr>.azurecr.io/repo-growth-api:latest
docker push <nom-acr>.azurecr.io/repo-growth-api:latest
```

Configurer `API_AUTH_TOKEN` comme secret Container Apps et référencer ce
secret dans l'environnement du conteneur. Définir également
`MODEL_VERSIONS`, `MODEL_VERSION` et les limites de débit si nécessaire.
L'API ne lit pas PostgreSQL ni MLflow à l'exécution; le bundle doit être
intégré à l'image ou fourni par un stockage monté durable.
