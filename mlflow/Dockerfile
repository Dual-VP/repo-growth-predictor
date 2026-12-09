FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY mlflow/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt \
    && useradd --create-home --uid 10001 mlflow \
    && mkdir -p /mlartifacts \
    && chown -R mlflow:mlflow /app /mlartifacts

COPY mlflow/entrypoint.py /app/entrypoint.py
RUN chown mlflow:mlflow /app/entrypoint.py

USER mlflow

EXPOSE 5000

ENTRYPOINT ["python", "/app/entrypoint.py"]
