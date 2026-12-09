# Module `ml`

## Rôle

[`train.py`](../ml/train.py) lit les snapshots `repo_metrics` depuis
PostgreSQL, crée les variables explicatives et les labels, entraîne un
classifieur Random Forest, évalue ses performances et publie le run à MLflow.
Le bundle sérialisé destiné à l'API est écrit par défaut dans
`artifacts/repo_growth_model.pth`, à la racine du dépôt.

## Pourquoi cette conception ?

- Le label d'un snapshot est calculé à partir de la première observation
  future au moins `horizon_days` plus tard. Le découpage train/test est
  temporel pour évaluer sur des observations postérieures à celles
  d'entraînement.
- Le pipeline sklearn impute les valeurs numériques manquantes et encode
  `is_archived`; la forêt aléatoire compense le déséquilibre de classes.
- MLflow conserve les paramètres, métriques, rapport de classification,
  matrice de confusion en PNG et modèle versionné.
- Le bundle API contient le pipeline, les colonnes d'entrée, les labels, la
  configuration de labellisation et les métadonnées. Il est également
  enregistré dans le run sous `api_bundle/repo_growth_model.pth`.

## Flux d'entraînement

```mermaid
flowchart LR
    DB[(PostgreSQL<br/>repo_metrics)] --> Load[Chargement des snapshots]
    Load --> Features[Features sans données futures]
    Features --> Labels[Labels à horizon configurable]
    Labels --> Split[Découpage temporel]
    Split --> Fit[Random Forest et évaluation]
    Fit --> Bundle[Bundle API .pth]
    Fit --> Run[Run MLflow<br/>métriques et modèle]
    Bundle --> API[API FastAPI]
```

La croissance rapide est déterminée par l'augmentation relative des étoiles.
Un dépôt est étiqueté `abandon` si le snapshot futur est archivé ou si aucun
commit récent n'est observé et que l'inactivité dépasse le seuil configuré;
sinon il est `stagnation`. Un snapshot sans observation future suffisamment
éloignée ne reçoit pas de label.

## Configuration et options

| Paramètre | Rôle |
|---|---|
| `DATABASE_URL` | Connexion à PostgreSQL contenant `repo_metrics`. |
| `AZURE_POSTGRES_SSL=true` | Active `sslmode=require` pour Azure PostgreSQL. |
| `MLFLOW_TRACKING_URI` | URL du serveur MLflow; défaut `http://localhost:5000`. |
| `MLFLOW_TRACKING_USERNAME` / `MLFLOW_TRACKING_PASSWORD` | Identifiants HTTP Basic du client MLflow. |
| `--horizon-days` | Délai minimal entre le snapshot initial et l'observation future; défaut `30`. |
| `--rapid-growth-threshold` | Croissance minimale relative des étoiles; `0.20` vaut 20 %, défaut `0.20`. |
| `--abandonment-days` | Inactivité minimale d'un dépôt non archivé; défaut `90`. |
| `--train-fraction` | Part temporelle d'entraînement; défaut `0.80`. |
| `--output` | Chemin du bundle `.pth`; défaut `artifacts/repo_growth_model.pth` à la racine. |
| `--experiment-name` | Nom de l'expérience MLflow; défaut `repo-growth-predictor`. |
| `--registered-model-name` | Nom du modèle dans le registre MLflow; même valeur par défaut. |

Voir toutes les options avec :

```bash
python ml/train.py --help
```

## Utilisation locale

Installer les dépendances depuis la racine :

```bash
python -m pip install -r ml/requirements.txt
```

Configurer `DATABASE_URL` et `MLFLOW_TRACKING_URI`; si le serveur MLflow
requiert Basic Auth, fournir aussi ses identifiants :

```bash
export DATABASE_URL='postgresql://USER:PASSWORD@localhost:5432/repogrowth'
export MLFLOW_TRACKING_URI='http://localhost:5000'
export MLFLOW_TRACKING_USERNAME='admin'
export MLFLOW_TRACKING_PASSWORD='<mot-de-passe>'
python ml/train.py --horizon-days 7
```

Le fichier `.env` est chargé automatiquement par le script. Ne pas placer les
secrets dans les arguments, dans le code ou dans le dépôt. Le script échoue
explicitement s'il n'y a pas de snapshots labellisables ou si les trois
classes ne sont pas présentes dans l'ensemble d'entraînement.

## Docker

[`Dockerfile`](../ml/Dockerfile) utilise Python 3.12, installe les dépendances,
crée l'utilisateur non-root `trainer` et lance le script. Construire depuis
la racine du dépôt, qui est le contexte attendu :

```bash
docker build -f ml/Dockerfile -t repo-growth-trainer:latest .
```

En local, monter `artifacts/` en écriture pour conserver le bundle après
l'arrêt du conteneur :

```bash
docker run --rm \
  -e DATABASE_URL \
  -e MLFLOW_TRACKING_URI \
  -e MLFLOW_TRACKING_USERNAME \
  -e MLFLOW_TRACKING_PASSWORD \
  -v "$PWD/artifacts:/app/artifacts" \
  repo-growth-trainer:latest --horizon-days 7
```

## Déploiement Azure

Publier l'image dans Azure Container Registry :

```bash
az acr login --name <nom-acr>
docker tag repo-growth-trainer:latest <nom-acr>.azurecr.io/repo-growth-trainer:latest
docker push <nom-acr>.azurecr.io/repo-growth-trainer:latest
```

Exécuter l'image dans un Azure Container Apps Job manuel ou planifié, sans
port ni ingress. Configurer `DATABASE_URL` et les identifiants MLflow comme
secrets du job, avec `AZURE_POSTGRES_SSL=true` pour Azure Database for
PostgreSQL. Le job doit accéder au réseau PostgreSQL et au serveur MLflow.
Fournir les paramètres du script dans la commande du job si les valeurs par
défaut ne conviennent pas.

Le système de fichiers du job est éphémère. Le bundle `.pth` y est produit
dans `/app/artifacts/`, mais il est aussi envoyé à MLflow sous
`api_bundle/repo_growth_model.pth`. Pour déployer l'API séparément, récupérez
ce fichier depuis MLflow ou écrivez-le dans un stockage persistant; voir
[`api.md`](api.md).
