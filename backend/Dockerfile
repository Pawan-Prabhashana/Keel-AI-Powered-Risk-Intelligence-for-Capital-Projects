FROM python:3.12-slim
# LightGBM needs the OpenMP runtime.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
  && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 DB_PATH=/data/keel.db

COPY requirements.txt .
# The cache outlives a failed build, so a dropped connection does not start over.
RUN --mount=type=cache,target=/root/.cache/pip \
  pip install --retries 10 --timeout 120 -r requirements.txt

RUN useradd --uid 10001 keel && mkdir /data && chown keel /data
# Owned by the app user, so restrictive file modes on the host do not matter.
COPY --chown=keel:keel . .
USER keel
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/ready')"
# One worker: the pass lock, rate limiter and forecast cache live in memory.
CMD ["uvicorn", "api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
