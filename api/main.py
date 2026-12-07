"""FastAPI service for GitHub repository trajectory predictions."""

from __future__ import annotations

import hmac
import os
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from api.model_registry import ModelRegistry


class PredictionRequest(BaseModel):
    """Features expected by the trained pipeline."""

    model_config = ConfigDict(extra="forbid")

    stars: int
    forks: int
    watchers: int
    open_issues: int
    closed_issues: int
    issue_resolution_ratio: float
    commits_last_4_weeks: int
    contributors_count: int
    is_archived: bool
    repo_age_days: float
    days_since_last_push: float


app = FastAPI(title="GitHub Repository Growth Predictor", version="1.0.0")
auth_scheme = HTTPBearer(auto_error=False)
api_auth_token = os.getenv("API_AUTH_TOKEN")
if not api_auth_token:
    raise RuntimeError("API_AUTH_TOKEN doit être configuré.")

rate_limit = os.getenv("API_RATE_LIMIT_BASE", "30/minute")
rate_limit_model = os.getenv("API_RATE_LIMIT_MODEL", "6/minute")
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
registry = ModelRegistry.from_environment()


def require_bearer_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(auth_scheme),
) -> None:
    """Require the configured bearer token using a constant-time comparison."""
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not hmac.compare_digest(credentials.credentials, api_auth_token)
    ):
        raise HTTPException(
            status_code=401,
            detail="Jeton Bearer invalide ou absent.",
            headers={"WWW-Authenticate": "Bearer"},
        )


@app.get("/health")
@limiter.limit(rate_limit)
def health(request: Request, _: None = Depends(require_bearer_token)) -> dict[str, Any]:
    return {"status": "ok", "model_versions": registry.versions()}


@app.get("/models")
@limiter.limit(rate_limit)
def models(request: Request, _: None = Depends(require_bearer_token)) -> dict[str, Any]:
    return {"versions": registry.versions()}


@app.post("/predict")
@limiter.limit(rate_limit_model)
def predict(
    request: Request,
    payload: PredictionRequest,
    model_version: str | None = Query(
        default=None,
        description="Version à utiliser; la version par défaut est utilisée si absent.",
    ),
    _: None = Depends(require_bearer_token),
) -> dict[str, Any]:
    try:
        return registry.predict(payload.model_dump(), model_version)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=f"Modèle inconnu: {error.args[0]}") from error
