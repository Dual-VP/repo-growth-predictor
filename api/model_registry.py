"""Model loading and version switching for the prediction API."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import joblib
import pandas as pd


class ModelRegistry:
    """Load trusted model bundles and select one by version."""

    def __init__(self, models: dict[str, Path], default_version: str | None = None):
        if not models:
            raise ValueError("Aucun modèle n'est configuré.")
        self._models = models
        self._bundles = {version: self._load(path) for version, path in models.items()}
        self._default_version = default_version or next(iter(models))
        if self._default_version not in self._bundles:
            raise ValueError(f"Version par défaut inconnue: {self._default_version}")

    @classmethod
    def from_environment(cls) -> "ModelRegistry":
        """Build a registry from MODEL_VERSIONS or the default model directory."""
        configured = os.getenv("MODEL_VERSIONS")
        if configured:
            try:
                raw_models = json.loads(configured)
            except json.JSONDecodeError as error:
                raise ValueError("MODEL_VERSIONS doit être un objet JSON valide.") from error
            if not isinstance(raw_models, dict) or not all(
                isinstance(version, str) and isinstance(path, str)
                for version, path in raw_models.items()
            ):
                raise ValueError("MODEL_VERSIONS doit être de la forme {\"v1\": \"/path/model.pth\"}.")
            models = {version: Path(path) for version, path in raw_models.items()}
        else:
            model_dir = Path(os.getenv("MODEL_DIR", "artifacts"))
            default_path = model_dir / "repo_growth_model.pth"
            models = {"default": default_path}
        return cls(models, os.getenv("MODEL_VERSION"))

    @staticmethod
    def _load(path: Path) -> dict[str, Any]:
        if not path.is_file():
            raise FileNotFoundError(f"Artefact modèle introuvable: {path}")
        if path.suffix == ".pth":
            import torch

            bundle = torch.load(path, map_location="cpu", weights_only=False)
        elif path.suffix == ".joblib":
            bundle = joblib.load(path)
        else:
            raise ValueError(f"Extension de modèle non supportée: {path.suffix}")
        if not isinstance(bundle, dict) or not {"model", "feature_columns", "target_labels"} <= bundle.keys():
            raise ValueError(f"Bundle modèle invalide: {path}")
        return bundle

    def versions(self) -> list[str]:
        return list(self._bundles)

    def predict(self, features: dict[str, Any], version: str | None = None) -> dict[str, Any]:
        selected_version = version or self._default_version
        if selected_version not in self._bundles:
            raise KeyError(selected_version)
        bundle = self._bundles[selected_version]
        model = bundle["model"]
        columns = bundle["feature_columns"]
        row = {column: features.get(column) for column in columns}
        input_frame = pd.DataFrame([row], columns=columns)
        prediction = model.predict(input_frame)[0]
        probabilities = model.predict_proba(input_frame)[0]
        classes = getattr(model, "classes_", bundle["target_labels"])
        return {
            "model_version": selected_version,
            "prediction": str(prediction),
            "probabilities": {
                str(label): float(probability)
                for label, probability in zip(classes, probabilities)
            },
        }
