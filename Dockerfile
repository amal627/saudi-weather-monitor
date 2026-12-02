FROM python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df

ARG SWM_CODE_REVISION=unknown
LABEL org.opencontainers.image.revision=${SWM_CODE_REVISION}
ENV CODE_REVISION=${SWM_CODE_REVISION} \
    PYTHONPATH=/app/src \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ARTIFACTS_DIR=/data \
    HOME=/tmp

WORKDIR /app
COPY requirements.lock.txt /app/requirements.lock.txt
RUN python -m pip install --no-cache-dir --only-binary=:all: --no-deps -r requirements.lock.txt \
    && python -m pip check \
    && python -c "import requests, psycopg, pydantic, pandera.pandas, streamlit, plotly"

COPY . /app
RUN chmod -R a+rX /app && mkdir -p /data && chown 1000:1000 /data
USER 1000:1000

CMD ["python", "-m", "weather_project.cli", "--help"]
