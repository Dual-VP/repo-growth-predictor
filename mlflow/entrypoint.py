"""Start MLflow with its authentication database stored in PostgreSQL."""

from __future__ import annotations

import configparser
import os
from pathlib import Path


def main() -> None:
    backend_store_uri = os.environ.get("MLFLOW_BACKEND_STORE_URI")
    artifacts_destination = os.environ.get("MLFLOW_ARTIFACTS_DESTINATION")
    admin_username = os.environ.get("MLFLOW_AUTH_ADMIN_USERNAME")
    allowed_hosts = os.getenv(
        "MLFLOW_SERVER_ALLOWED_HOSTS", "localhost:*,127.0.0.1:*"
    )
    cors_origins = os.getenv("MLFLOW_SERVER_CORS_ALLOWED_ORIGINS")
    if not backend_store_uri:
        raise RuntimeError("MLFLOW_BACKEND_STORE_URI must be set.")
    if not artifacts_destination:
        raise RuntimeError("MLFLOW_ARTIFACTS_DESTINATION must be set.")
    if not admin_username:
        raise RuntimeError("MLFLOW_AUTH_ADMIN_USERNAME must be set.")
    if not os.environ.get("MLFLOW_FLASK_SERVER_SECRET_KEY"):
        raise RuntimeError("MLFLOW_FLASK_SERVER_SECRET_KEY must be set.")

    auth_config = configparser.ConfigParser(interpolation=None)
    auth_config["mlflow"] = {
        "database_uri": backend_store_uri,
        "default_permission": "READ",
        "admin_username": admin_username,
        "authorization_function": "mlflow.server.auth:authenticate_request_basic_auth",
    }
    auth_config_path = Path("/tmp/mlflow-auth.ini")
    with auth_config_path.open("w", encoding="utf-8") as config_file:
        auth_config.write(config_file)
    auth_config_path.chmod(0o600)
    os.environ["MLFLOW_AUTH_CONFIG_PATH"] = str(auth_config_path)

    command = [
        "mlflow",
        "server",
        "--host",
        "0.0.0.0",
        "--port",
        "5000",
        "--backend-store-uri",
        backend_store_uri,
        "--artifacts-destination",
        artifacts_destination,
        "--app-name",
        "basic-auth",
        "--allowed-hosts",
        allowed_hosts,
    ]
    if cors_origins:
        command.extend(["--cors-allowed-origins", cors_origins])

    os.execvp("mlflow", command)


if __name__ == "__main__":
    main()
