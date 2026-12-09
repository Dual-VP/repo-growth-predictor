"""Train and persist the GitHub repository trajectory classifier.

The database can be a local PostgreSQL instance or Azure Database for
PostgreSQL. Set DATABASE_URL to the complete connection string.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from datetime import timedelta
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import mlflow
import mlflow.sklearn
import matplotlib.pyplot as plt
import pandas as pd
from dotenv import load_dotenv
from mlflow.models import infer_signature
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    ConfusionMatrixDisplay,
    accuracy_score,
    balanced_accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sqlalchemy import create_engine, make_url, text

FEATURE_COLUMNS = [
    "stars",
    "forks",
    "watchers",
    "open_issues",
    "closed_issues",
    "issue_resolution_ratio",
    "commits_last_4_weeks",
    "contributors_count",
    "is_archived",
    "repo_age_days",
    "days_since_last_push",
]
TARGET_LABELS = ["croissance_rapide", "stagnation", "abandon"]
QUERY = """
    SELECT repo_name, collected_at, stars, forks, watchers, open_issues,
           closed_issues, issue_resolution_ratio, commits_last_4_weeks,
           contributors_count, last_pushed_at, is_archived
    FROM repo_metrics
    WHERE repo_name IS NOT NULL AND collected_at IS NOT NULL
    ORDER BY collected_at ASC
"""


def load_snapshots(database_url: str) -> pd.DataFrame:
    """Load historical snapshots from PostgreSQL, including Azure PostgreSQL."""
    connect_args: dict[str, str] = {}
    if os.getenv("AZURE_POSTGRES_SSL", "false").lower() == "true":
        connect_args["sslmode"] = "require"

    print("Connexion à PostgreSQL et chargement des snapshots...", flush=True)
    engine_url = make_url(database_url)
    if engine_url.drivername == "postgresql":
        engine_url = engine_url.set(drivername="postgresql+psycopg2")
    engine = create_engine(engine_url, connect_args=connect_args)
    try:
        with engine.connect() as connection:
            frame = pd.read_sql_query(text(QUERY), connection)
    finally:
        engine.dispose()

    print(f"{len(frame)} snapshot(s) récupéré(s).", flush=True)
    if frame.empty:
        raise ValueError("repo_metrics ne contient aucun snapshot exploitable.")

    frame["collected_at"] = pd.to_datetime(frame["collected_at"], utc=True)
    frame["last_pushed_at"] = pd.to_datetime(frame["last_pushed_at"], utc=True)
    frame = frame.drop_duplicates(["repo_name", "collected_at"]).copy()
    return frame


def build_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Create prediction-time features without using future observations."""
    result = frame.copy()
    result["repo_age_days"] = (
        result["collected_at"] - result.groupby("repo_name")["collected_at"].transform("min")
    ).dt.total_seconds() / 86400
    result["days_since_last_push"] = (
        result["collected_at"] - result["last_pushed_at"]
    ).dt.total_seconds() / 86400
    result["days_since_last_push"] = result["days_since_last_push"].clip(lower=0)
    result["is_archived"] = result["is_archived"].fillna(False).astype(int)
    return result


def build_labels(
    frame: pd.DataFrame,
    horizon_days: int,
    rapid_growth_threshold: float,
    abandonment_days: int,
) -> pd.Series:
    """Label each snapshot using the first snapshot at least horizon_days later."""
    labels = pd.Series(index=frame.index, dtype="object")
    horizon = timedelta(days=horizon_days)

    for _, group in frame.groupby("repo_name", sort=False):
        group = group.sort_values("collected_at")
        timestamps = group["collected_at"].tolist()
        for position, (index, row) in enumerate(group.iterrows()):
            target_time = row["collected_at"] + horizon
            future_position = position + 1
            while (
                future_position < len(timestamps)
                and timestamps[future_position] < target_time
            ):
                future_position += 1
            if future_position >= len(timestamps):
                continue

            future = group.iloc[future_position]
            growth = (future["stars"] - row["stars"]) / max(float(row["stars"]), 1.0)
            future_last_push = future["last_pushed_at"]
            inactive_days = (
                future["collected_at"] - future_last_push
            ).total_seconds() / 86400 if pd.notna(future_last_push) else float("inf")

            if growth >= rapid_growth_threshold:
                label = "croissance_rapide"
            elif bool(future["is_archived"]) or (
                future["commits_last_4_weeks"] == 0 and inactive_days >= abandonment_days
            ):
                label = "abandon"
            else:
                label = "stagnation"
            labels.at[index] = label
    return labels


def make_model() -> Pipeline:
    """Create the preprocessing and classifier pipeline."""
    numeric = [column for column in FEATURE_COLUMNS if column != "is_archived"]
    preprocessor = ColumnTransformer(
        transformers=[
            ("numeric", SimpleImputer(strategy="median"), numeric),
            ("categorical", OneHotEncoder(handle_unknown="ignore"), ["is_archived"]),
        ]
    )
    classifier = RandomForestClassifier(
        n_estimators=300,
        class_weight="balanced",
        random_state=42,
        n_jobs=-1,
        min_samples_leaf=2,
    )
    return Pipeline([("preprocessor", preprocessor), ("classifier", classifier)])


def train(args: argparse.Namespace) -> dict[str, Any]:
    print("Démarrage de l'entraînement...", flush=True)
    print("Chargement de la configuration...", flush=True)
    load_dotenv()
    database_url = args.database_url or os.getenv("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL est requis (Azure ou PostgreSQL local).")

    print(
        "Paramètres de labellisation : "
        f"horizon={args.horizon_days} jour(s), "
        f"croissance rapide >= {args.rapid_growth_threshold:.1%}, "
        f"inactivité pour abandon >= {args.abandonment_days} jour(s).",
        flush=True,
    )
    snapshots = load_snapshots(database_url)
    print("Préparation des variables explicatives...", flush=True)
    snapshots = build_features(snapshots)
    print("Création des labels...", flush=True)
    snapshots["target"] = build_labels(
        snapshots,
        horizon_days=args.horizon_days,
        rapid_growth_threshold=args.rapid_growth_threshold,
        abandonment_days=args.abandonment_days,
    )
    labeled = snapshots.dropna(subset=["target"]).copy()
    class_distribution = {
        str(label): int(count)
        for label, count in labeled["target"].value_counts().items()
    }
    print(
        f"{len(labeled)} snapshot(s) labellisé(s) ; "
        f"répartition des classes : {class_distribution}",
        flush=True,
    )
    if labeled.empty:
        raise ValueError(
            "Aucun snapshot n'a de mesure future à au moins "
            f"{args.horizon_days} jour(s). Réduisez --horizon-days ou "
            "collectez davantage d'historique."
        )
    if labeled["target"].nunique() < 3:
        raise ValueError(
            "Les snapshots labellisés ne couvrent pas les 3 classes. "
            "Collectez davantage d'historique ou ajustez "
            "--rapid-growth-threshold et --abandonment-days."
        )

    cutoff = labeled["collected_at"].quantile(args.train_fraction)
    train_frame = labeled[labeled["collected_at"] <= cutoff]
    test_frame = labeled[labeled["collected_at"] > cutoff]
    if train_frame.empty or test_frame.empty:
        raise ValueError("Le découpage temporel produit un ensemble vide.")
    if train_frame["target"].nunique() < 3:
        raise ValueError(
            "L'ensemble d'entraînement ne couvre pas les 3 classes. "
            "Augmentez l'historique ou modifiez --train-fraction."
        )

    print(
        f"Découpage temporel : {len(train_frame)} pour l'entraînement, "
        f"{len(test_frame)} pour le test.",
        flush=True,
    )
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", "http://localhost:5000"))
    mlflow.set_experiment(args.experiment_name)

    with mlflow.start_run() as active_run:
        mlflow.log_params(
            {
                "horizon_days": args.horizon_days,
                "rapid_growth_threshold": args.rapid_growth_threshold,
                "abandonment_days": args.abandonment_days,
                "train_fraction": args.train_fraction,
                "n_estimators": 300,
                "class_weight": "balanced",
                "random_state": 42,
                "min_samples_leaf": 2,
                "feature_columns": json.dumps(FEATURE_COLUMNS),
                "target_labels": json.dumps(TARGET_LABELS, ensure_ascii=False),
            }
        )
        mlflow.log_metrics(
            {
                "snapshot_count": float(len(snapshots)),
                "labeled_count": float(len(labeled)),
                "train_count": float(len(train_frame)),
                "test_count": float(len(test_frame)),
            }
        )

        print("Entraînement du modèle...", flush=True)
        model = make_model()
        model.fit(train_frame[FEATURE_COLUMNS], train_frame["target"])
        print("Évaluation du modèle...", flush=True)
        predictions = model.predict(test_frame[FEATURE_COLUMNS])
        report = classification_report(
            test_frame["target"],
            predictions,
            labels=TARGET_LABELS,
            output_dict=True,
            zero_division=0,
        )
        matrix = confusion_matrix(
            test_frame["target"], predictions, labels=TARGET_LABELS
        )
        metrics: dict[str, Any] = {
            "accuracy": float(accuracy_score(test_frame["target"], predictions)),
            "balanced_accuracy": float(
                balanced_accuracy_score(test_frame["target"], predictions)
            ),
            "macro_f1": float(
                f1_score(
                    test_frame["target"],
                    predictions,
                    labels=TARGET_LABELS,
                    average="macro",
                    zero_division=0,
                )
            ),
            "classification_report": report,
            "confusion_matrix": matrix.tolist(),
        }
        mlflow.log_metrics(
            {
                key: value
                for key, value in metrics.items()
                if isinstance(value, (int, float))
            }
        )
        mlflow.log_metrics(
            {
                f"{label}_{metric_name}": float(value)
                for label in TARGET_LABELS
                for metric_name, value in report[label].items()
                if metric_name in {"precision", "recall", "f1-score"}
            }
        )

        run_timestamp = pd.Timestamp.now(tz="UTC")
        metadata = {
            "trained_at": run_timestamp.isoformat(),
            "snapshot_count": int(len(snapshots)),
            "labeled_count": int(len(labeled)),
            "train_count": int(len(train_frame)),
            "test_count": int(len(test_frame)),
            "cutoff": cutoff.isoformat(),
            "class_distribution": class_distribution,
            "metrics": metrics,
        }
        bundle = {
            "model": model,
            "feature_columns": FEATURE_COLUMNS,
            "target_labels": TARGET_LABELS,
            "label_config": {
                "horizon_days": args.horizon_days,
                "rapid_growth_threshold": args.rapid_growth_threshold,
                "abandonment_days": args.abandonment_days,
            },
            "training_metadata": metadata,
        }

        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        import torch

        torch.save(bundle, output)
        mlflow.log_artifact(str(output), artifact_path="api_bundle")
        mlflow.log_params(
            {
                "snapshot_count": int(len(snapshots)),
                "labeled_count": int(len(labeled)),
                "class_distribution": json.dumps(class_distribution),
                "temporal_cutoff": cutoff.isoformat(),
            }
        )

        with tempfile.TemporaryDirectory(prefix="repo-growth-mlflow-") as temp_dir:
            temp_path = Path(temp_dir)
            confusion_matrix_plot = temp_path / "confusion_matrix.png"
            display = ConfusionMatrixDisplay(
                confusion_matrix=matrix,
                display_labels=TARGET_LABELS,
            )
            figure, axis = plt.subplots(figsize=(8, 6))
            display.plot(
                ax=axis,
                cmap="Blues",
                values_format="d",
                xticks_rotation=45,
            )
            axis.set_xlabel("Classe prédite")
            axis.set_ylabel("Classe réelle")
            axis.set_title("Matrice de confusion (jeu de test)")
            figure.tight_layout()
            figure.savefig(confusion_matrix_plot, dpi=150)
            plt.close(figure)

            metadata_path = temp_path / "training_metadata.json"
            metadata_path.write_text(
                json.dumps(metadata, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            mlflow.log_artifact(str(confusion_matrix_plot), artifact_path="evaluation")
            mlflow.log_artifact(str(metadata_path), artifact_path="evaluation")

        signature_input = test_frame[FEATURE_COLUMNS].astype("float64").copy()
        signature = infer_signature(signature_input, predictions)
        # These exact types were reported by skops for this fitted pipeline.
        mlflow.sklearn.log_model(
            sk_model=model,
            name="repo_growth_model",
            registered_model_name=args.registered_model_name,
            signature=signature,
            input_example=signature_input.head(1),
            skops_trusted_types=[
                "numpy.dtype",
                "sklearn.tree._tree.Tree",
                "sklearn.compose._column_transformer._RemainderColsList",
            ],
        )
        print(json.dumps(metrics, indent=2, ensure_ascii=False))
        print(
            f"Modèle API sauvegardé dans {output}; "
            f"run MLflow : {active_run.info.run_id}.",
            flush=True,
        )
    return metrics


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=None,
        help="URL PostgreSQL (par défaut : variable DATABASE_URL du fichier .env).",
    )
    parser.add_argument(
        "--output",
        default=str(
            Path(__file__).resolve().parents[1]
            / "artifacts"
            / "repo_growth_model.pth"
        ),
        help="Chemin du bundle modèle utilisé par l'API (par défaut : artifacts/ à la racine du dépôt).",
    )
    parser.add_argument(
        "--experiment-name",
        default="repo-growth-predictor",
        help="Nom de l'expérience MLflow.",
    )
    parser.add_argument(
        "--registered-model-name",
        default="repo-growth-predictor",
        help="Nom du modèle versionné dans le registre MLflow.",
    )
    parser.add_argument(
        "--horizon-days",
        type=int,
        default=30,
        help="Délai minimal entre un snapshot et celui utilisé pour le labelliser (défaut : 30).",
    )
    parser.add_argument(
        "--rapid-growth-threshold",
        type=float,
        default=0.20,
        help="Croissance relative minimale des étoiles pour le label croissance_rapide (0.20 = 20 %% ; défaut : 0.20).",
    )
    parser.add_argument(
        "--abandonment-days",
        type=int,
        default=90,
        help="Inactivité minimale en jours pour labelliser un dépôt non archivé comme abandonné (défaut : 90).",
    )
    parser.add_argument(
        "--train-fraction",
        type=float,
        default=0.80,
        help="Part des données utilisée pour l'entraînement temporel (défaut : 0.80).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    train(parse_args())
