FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MODEL_VERSIONS={"v1":"/app/artifacts/repo_growth_model.pth"} \
    MODEL_VERSION=v1

WORKDIR /app

COPY api/requirements.txt /app/api/requirements.txt
RUN pip install --no-cache-dir -r /app/api/requirements.txt

# The artifacts directory is copied when building for Azure. For local
# Compose, it is replaced by the read-only artifacts volume.
COPY api /app/api
COPY ml/artifacts /app/artifacts

RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
