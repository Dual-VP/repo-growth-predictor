# Guide d'utilisation

Ce document décrit le fonctionnement complet de `repo-growth-predictor`. Le
[`README.md`](../README.md) à la racine reste le résumé court du projet.

## 1. Architecture

```text
GitHub API
    |
    v
producer_github  -->  Kafka (github_repo_stats)
                              |
                              v
                       consumer_cleaner
                              |
                              v
                    PostgreSQL / Azure PostgreSQL
                              |
                              v
                         ml/train.py
                              |
                 modèle .pth + métriques .json
                              |
                              v
                         API FastAPI
```

Le producer collecte des snapshots de dépôts GitHub. Le consumer les nettoie
et les stocke dans `repo_metrics`. Le script ML construit les labels à partir
de l'évolution future des snapshots, entraîne le modèle et produit un
artefact. L'API charge ensuite cet artefact et expose les prédictions.

## 2. Rôle des fichiers

### Configuration et orchestration

| Fichier | Rôle |
|---|---|
| `.env.example` | Modèle des variables d'environnement à copier vers `.env`. |
| `.gitignore` | Exclut secrets, environnements Python, caches et artefacts ML. |
| `.dockerignore` | Réduit le contexte envoyé au build de l'image API. |
| `docker-compose.yml` | Lance Kafka, PostgreSQL, le producer, le consumer et l'API. |
| `artifacts/.gitkeep` | Conserve le dossier de destination de l'API dans Git. Les vrais modèles ne sont pas versionnés. |
| `run/` | Historique local des entraînements, avec modèle, métriques et matrice de confusion par run. |

### Collecte et stockage

| Fichier | Rôle |
|---|---|
| `producer_github/producer.py` | Découvre des dépôts et publie leurs métriques dans Kafka. |
| `producer_github/requirements.txt` | Dépendances du producer. |
| `producer_github/Dockerfile` | Image du producer. |
| `consumer_cleaner/consumer.py` | Consomme Kafka, nettoie les données et insère dans `repo_metrics`. |
| `consumer_cleaner/requirements.txt` | Dépendances du consumer. |
| `consumer_cleaner/Dockerfile` | Image du consumer. |

### Machine learning

| Fichier | Rôle |
|---|---|
| `ml/train.py` | Extrait les snapshots, prépare les features, crée les labels, entraîne, évalue et sauvegarde le modèle. |
| `ml/requirements.txt` | Dépendances d'entraînement. |

Le modèle utilise notamment les étoiles, forks, watchers, issues, commits,
contributeurs, âge du dépôt et délai depuis le dernier push. Les classes sont
`croissance_rapide`, `stagnation` et `abandon`.

### API et déploiement

| Fichier | Rôle |
|---|---|
| `api/main.py` | Définit les endpoints FastAPI et le schéma de requête. |
| `api/model_registry.py` | Charge les modèles `.pth` ou `.joblib` et permet le changement de version. |
| `api/requirements.txt` | Dépendances runtime de l'API. |
| `api/Dockerfile` | Construit l'image déployable sur Azure Container Apps ou Azure App Service. |
| `api/__init__.py` | Déclare le package Python `api`. |

Les dossiers `__pycache__` sont générés automatiquement par Python et ne
font pas partie du code source à maintenir.

## 3. Préparation initiale

Depuis la racine du dépôt :

```bash
cp .env.example .env
```

Renseigner au minimum `GITHUB_TOKEN` dans `.env`. Ne jamais committer `.env`.
Pour une base Azure, `DATABASE_URL` doit être une chaîne PostgreSQL Azure et
inclure `sslmode=require`, par exemple :

```text
postgresql://USER:PASSWORD@HOST:5432/repogrowth?sslmode=require
```

## 4. Ordre de lancement recommandé

### Étape 1 : démarrer les services de collecte

```bash
docker compose up -d kafka postgres
docker compose up -d producer_github consumer_cleaner
docker compose logs -f producer_github consumer_cleaner
```

Le producer dépend de Kafka. Le consumer dépend de Kafka et PostgreSQL.
La table `repo_metrics` est créée automatiquement par le consumer.

Laisser la collecte fonctionner assez longtemps pour obtenir plusieurs
snapshots par dépôt. Le modèle a besoin d'observations espacées dans le temps
pour créer une cible future à l'horizon configuré.

### Étape 2 : entraîner et évaluer

Installer les dépendances ML sur la machine qui lance l'entraînement :

```bash
python -m pip install -r ml/requirements.txt
```

Avec PostgreSQL local lancé par Compose :

```bash
export DATABASE_URL='postgresql://user:password@localhost:5432/repogrowth'
python ml/train.py
```

Avec Azure :

```bash
export DATABASE_URL='postgresql://USER:PASSWORD@HOST:5432/repogrowth?sslmode=require'
export AZURE_POSTGRES_SSL=true
python ml/train.py
```

Chaque exécution crée un sous-dossier horodaté sous `run/`, contenant :

```text
run/<horodatage>/repo_growth_model.joblib
run/<horodatage>/repo_growth_model.pth
run/<horodatage>/repo_growth_model.json
run/<horodatage>/confusion_matrix.png
```

Le fichier `.json` contient les métriques et les métadonnées d'entraînement.
Le `.pth` est généré dans le dossier du run : copie-le manuellement vers
`artifacts/repo_growth_model.pth` lorsque tu veux le publier pour l'API.
Garde l'original dans `run/` pour conserver l'historique complet. La matrice
de confusion est enregistrée comme image PNG à côté des modèles.

Les paramètres de labellisation sont configurables en ligne de commande.
`--horizon-days` est le délai minimal entre deux observations pour créer un
label : si aucune observation future n'atteint ce délai, aucun snapshot ne
sera labellisé, quels que soient les seuils de croissance et d'abandon.
`--rapid-growth-threshold` est une fraction (0.20 signifie 20 %), et
`--abandonment-days` règle le nombre minimal de jours d'inactivité.

Par exemple, pour tester un horizon plus court avec les autres seuils par
défaut :

```bash
python ml/train.py \
  --horizon-days 7 \
  --rapid-growth-threshold 0.20 \
  --abandonment-days 90 \
  --train-fraction 0.80
```

Adapte l'horizon à la fréquence et à la durée de collecte de tes snapshots ;
une valeur trop courte ou des seuils trop bas peuvent produire des labels peu
pertinents. `python ml/train.py --help` affiche toutes les options.

### Étape 3 : démarrer l'API

Une fois le fichier `.pth` créé :

```bash
docker compose up -d --build api
docker compose logs -f api
```

L'API est disponible sur `http://localhost:8000`.

Vérifier son état :

```bash
curl http://localhost:8000/health
curl http://localhost:8000/models
```

## 5. Utiliser l'API

Exemple de prédiction :

```bash
curl -X POST 'http://localhost:8000/predict' \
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

La réponse contient la classe prédite, les probabilités et la version du
modèle utilisée :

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

## 6. Changer de modèle sans changer l'endpoint

Le registre accepte une map JSON version → chemin :

```bash
MODEL_VERSIONS='{"v1":"/app/artifacts/model_v1.pth","v2":"/app/artifacts/model_v2.pth"}' \
MODEL_VERSION=v1 \
docker compose up -d --build api
```

Le modèle par défaut est `v1`. Pour sélectionner ponctuellement `v2` :

```bash
curl -X POST 'http://localhost:8000/predict?model_version=v2' \
  -H 'Content-Type: application/json' \
  -d @payload.json
```

Le même registre peut aussi charger un fichier `.joblib`. Les artefacts sont
désérialisés : seuls des fichiers produits et contrôlés par l'équipe doivent
être chargés.

## 7. Authentification et rate limit

Tous les endpoints exigent le header :

```text
Authorization: Bearer <API_AUTH_TOKEN>
```

Le token est fourni par `API_AUTH_TOKEN` et ne doit jamais être écrit dans le
code ni committé dans Git. Le rate limit est contrôlé par
`API_RATE_LIMIT`, avec `60/minute` comme valeur par défaut. La limite est
appliquée par adresse IP et retourne HTTP `429` lorsqu'elle est dépassée.

Exemple d'appel authentifié :

```bash
curl http://localhost:8000/health \
  -H "Authorization: Bearer $API_AUTH_TOKEN"
```

Les appels sans token ou avec un token incorrect retournent HTTP `401`.

## 8. Construire l'image pour Azure

Le modèle doit être généré avant le build afin d'être copié dans l'image :

```bash
python ml/train.py
docker build -f api/Dockerfile -t repo-growth-api:latest .
```

Publier ensuite `repo-growth-api:latest` dans Azure Container Registry, puis
déployer cette image dans Azure Container Apps ou Azure App Service. En Azure,
la base `DATABASE_URL` et `MODEL_VERSIONS` doivent être configurées comme
variables d'environnement ou secrets du service, ainsi que
`API_AUTH_TOKEN`. Le volume local défini dans Compose n'est pas nécessaire
lorsque le modèle est déjà intégré à l'image.

## 9. Arrêt et diagnostic

```bash
docker compose ps
docker compose logs -f kafka
docker compose logs -f postgres
docker compose logs -f producer_github
docker compose logs -f consumer_cleaner
docker compose logs -f api
docker compose down
```

`docker compose down` arrête les conteneurs mais conserve le volume PostgreSQL.
Pour supprimer également les données locales de la base, utiliser
`docker compose down -v`.
