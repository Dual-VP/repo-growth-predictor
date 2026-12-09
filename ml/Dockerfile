FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY ml/requirements.txt /app/ml/requirements.txt
RUN pip install --no-cache-dir -r /app/ml/requirements.txt

COPY ml/train.py /app/ml/train.py

RUN useradd --create-home --uid 10001 trainer \
    && mkdir -p /app/artifacts \
    && chown -R trainer:trainer /app

USER trainer

ENTRYPOINT ["python", "/app/ml/train.py"]