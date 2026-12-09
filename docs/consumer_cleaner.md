# Module `consumer_cleaner`

## Rôle

[`consumer.py`](../consumer_cleaner/consumer.py) écoute le topic Kafka
`github_repo_stats`, valide les messages reçus, normalise les valeurs et
insère les snapshots dans PostgreSQL, dans la table `repo_metrics`.

Au démarrage, `init_db` crée la table et l'index `(repo_name, collected_at)`
s'ils n'existent pas encore. Le consumer tourne en continu.

## Pourquoi cette conception ?

- Le consumer sépare l'ingestion asynchrone du producer GitHub de la
  persistance relationnelle.
- Les champs manquants de compteurs sont normalisés pour garder une structure
  stable; le taux de résolution des issues est calculé avant l'insertion.
- Les messages incomplets sont ignorés; une erreur d'insertion entraîne un
  rollback pour ne pas laisser la transaction en état invalide.
- `group_id` permet à Kafka de gérer la progression de consommation.

## Flux et schéma de données

```mermaid
flowchart LR
    Kafka[(Topic github_repo_stats)] --> Validate[Validation et nettoyage]
    Validate -->|valide| DB[(PostgreSQL<br/>repo_metrics)]
    Validate -->|invalide| Ignore[Message ignoré]
    DB --> Index[Index repo_name, collected_at]
```

Les colonnes stockées comprennent `repo_name`, `collected_at`, `stars`,
`forks`, `watchers`, `open_issues`, `closed_issues`,
`issue_resolution_ratio`, `commits_last_4_weeks`, `contributors_count`,
`last_pushed_at` et `is_archived`.

## Configuration

| Variable | Rôle |
|---|---|
| `DATABASE_URL` | Connexion PostgreSQL; requise. |
| `KAFKA_BROKER` | Broker Kafka; dans Compose `kafka:9092`. |
| `KAFKA_TOPIC` | Topic lu, par défaut `github_repo_stats`. |
| `KAFKA_SECURITY_PROTOCOL` | `PLAINTEXT` localement ou `SASL_SSL` avec Event Hubs. |
| `AZURE_EVENT_HUBS_CONNECTION_STRING` | Secret de connexion Event Hubs pour le mode `SASL_SSL`. |

Pour Azure Database for PostgreSQL, la chaîne de connexion doit utiliser TLS,
par exemple avec `sslmode=require`. La table est créée dans la base visée par
`DATABASE_URL`; vérifier que le job d'entraînement utilise ensuite cette même
base pour lire `repo_metrics`.

## Docker et utilisation locale

Le module est lancé avec Kafka et PostgreSQL via Compose :

```bash
docker compose up -d kafka postgres
docker compose up -d --build consumer_cleaner
docker compose logs -f consumer_cleaner
```

Pour construire l'image seule, utiliser le dossier du module comme contexte :

```bash
docker build -t repo-growth-consumer:latest ./consumer_cleaner
```

Le consumer n'a pas d'endpoint HTTP; son état se suit dans les logs et dans
PostgreSQL. Il doit rester démarré pendant la collecte.

## Déploiement Azure

Publier l'image dans Azure Container Registry :

```bash
az acr login --name <nom-acr>
docker tag repo-growth-consumer:latest <nom-acr>.azurecr.io/repo-growth-consumer:latest
docker push <nom-acr>.azurecr.io/repo-growth-consumer:latest
```

Déployer l'image comme application worker Azure Container Apps sans ingress,
avec au moins une réplique active. Injecter `DATABASE_URL` et la chaîne
Event Hubs comme secrets; configurer `KAFKA_BROKER`, `KAFKA_TOPIC` et
`KAFKA_SECURITY_PROTOCOL=SASL_SSL`. L'application doit avoir un accès réseau
à Event Hubs et à PostgreSQL.

En production, privilégier Azure Database for PostgreSQL et Azure Event Hubs
plutôt que des conteneurs PostgreSQL/Kafka sans stockage et réseau durables.
