# The platform's own voice agent worker. Stateless and horizontally scalable:
# run as many replicas as concurrent calls require; LiveKit balances sessions
# across them by reported load.
FROM python:3.11.9-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN groupadd --system app && useradd --system --gid app --create-home --home /home/app app
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY --chown=app:app runtime ./runtime
USER app
# Model weights (voice activity, turn detection) are baked into the image so
# a new replica takes calls immediately instead of downloading on first use.
RUN python -m livekit.agents download-files
EXPOSE 8081
CMD ["python", "-m", "livekit.agents", "start", "runtime/main.py"]
