# Module `producer_github`

## Rôle

[`producer.py`](../producer_github/producer.py) interroge l'API GitHub,
découvre des dépôts publics à suivre et publie leurs métriques sur le topic
Kafka `github_repo_stats`. Il collecte les étoiles, forks, watchers, issues,
commits récents, contributeurs, date du dernier push et état d'archivage.

Le producer est un processus **ponctuel** : il collecte le cohort courant,
vide le buffer Kafka puis termine. Pour construire un historique, il faut
relancer le job selon un planning régulier.

## Pourquoi cette conception ?

- Le producer ne fait que l'extraction et l'émission des messages; le
  nettoyage et les écritures PostgreSQL sont délégués au consumer.
- Les données transitent par Kafka pour découpler les appels à GitHub des
  écritures en base et permettre une consommation indépendante.
- Les requêtes de découverte utilisent plusieurs profils afin de diversifier
  le cohort, mais les labels d'entraînement sont ensuite calculés à partir
  des snapshots futurs, pas à partir du profil de découverte.
- Une pause entre les dépôts et une attente après les erreurs de quota limitent
  la pression sur l'API GitHub.

## Flux

```mermaid
flowchart LR
    DB[(PostgreSQL<br/>dépôts déjà suivis)] --> Producer[producer.py]
    GH[API GitHub<br/>Search et métriques] --> Producer
    Producer -->|JSON, github_repo_stats| Kafka[(Kafka / Event Hubs)]
```

## Configuration

| Variable | Rôle |
|---|---|
| `GITHUB_TOKEN` | Token GitHub utilisé par PyGithub; à garder secret. |
| `KAFKA_BROKER` | Broker Kafka; localement `localhost:9092`, dans Compose `kafka:9092`. |
| `KAFKA_TOPIC` | Topic de sortie, par défaut `github_repo_stats`. |
| `TARGET_COHORT_SIZE` | Taille visée du cohort; le code utilise `90` si la variable est absente. |
| `DATABASE_URL` | Facultative pour lire les dépôts déjà présents dans `repo_metrics`. |
| `KAFKA_SECURITY_PROTOCOL` | `PLAINTEXT` localement ou `SASL_SSL` pour Azure Event Hubs. |
| `AZURE_EVENT_HUBS_CONNECTION_STRING` | Chaîne secrète utilisée avec `SASL_SSL`. |

Si `DATABASE_URL` est absente ou inaccessible, le producer traite le cohort
existant comme vide. Dans Docker Compose, fournir cette variable au service
`producer_github` si la reprise du cohort depuis PostgreSQL est souhaitée.

Pour Event Hubs avec l'interface Kafka, utiliser son endpoint TLS comme
`KAFKA_BROKER`, le protocole `SASL_SSL`, et stocker la chaîne de connexion
comme secret.

## Docker et utilisation locale

Depuis la racine du dépôt, démarrer Kafka et le consumer :

```bash
docker compose up -d kafka postgres consumer_cleaner
docker compose up -d --build producer_github
docker compose logs -f producer_github
```

Pour construire l'image seule, le contexte est le dossier du module :

```bash
docker build -t repo-growth-producer:latest ./producer_github
```

Le producer doit être relancé périodiquement pour générer plusieurs
observations par dépôt. Une seule exécution ne crée pas à elle seule un
historique suffisant pour l'entraînement temporel.

## Déploiement Azure

Publier l'image dans Azure Container Registry :

```bash
az acr login --name <nom-acr>
docker tag repo-growth-producer:latest <nom-acr>.azurecr.io/repo-growth-producer:latest
docker push <nom-acr>.azurecr.io/repo-growth-producer:latest
```

Déployer le producer comme **Azure Container Apps Job** manuel ou planifié.
Configurer `GITHUB_TOKEN`, `AZURE_EVENT_HUBS_CONNECTION_STRING` et, si le
cohort doit être relu, `DATABASE_URL` comme secrets. Configurer `KAFKA_BROKER`
et `KAFKA_TOPIC` avec les valeurs Event Hubs, puis
`KAFKA_SECURITY_PROTOCOL=SASL_SSL`. Aucun port HTTP n'est nécessaire.

Le job doit pouvoir joindre Event Hubs et PostgreSQL par le réseau. Préférer
un réseau privé ou des règles réseau restreintes plutôt qu'une ouverture
globale.
