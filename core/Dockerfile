# Serveur principal de Nelly (cerveau, modules, voix, panneau admin, application des hubs).
# Contexte de construction : la racine du dépôt.
FROM python:3.12-slim

ARG NELLY_VERSION=0.0.0-dev
ARG WITH_VOICE_ID=true

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    NELLY_VERSION=${NELLY_VERSION} \
    NELLY_DATA_DIR=/data \
    PYTHONPATH=/app:/app/libs \
    HF_HOME=/data/models/huggingface \
    TZ=Europe/Brussels

RUN apt-get update \
    && apt-get install -y --no-install-recommends iputils-ping tzdata libgomp1 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY core/requirements.txt core/requirements-voice.txt core/requirements-voiceid.txt core/requirements-tts.txt /tmp/
RUN pip install -r /tmp/requirements.txt -r /tmp/requirements-voice.txt

# PyTorch en version processeur uniquement, pour la reconnaissance de la personne qui parle
# et pour la voix naturelle (Pocket TTS). Sans lui, Nelly garde la voix Piper.
# Versions figées (SpeechBrain demande torch >= 2.7.1, torchaudio s'arrête à 2.11 et accepte torch >= 2.11).
RUN if [ "$WITH_VOICE_ID" = "true" ]; then \
      printf 'torch==2.15.0\ntorchaudio==2.11.1\n' > /tmp/torch-constraints.txt \
      && pip install -c /tmp/torch-constraints.txt torch torchaudio --index-url https://download.pytorch.org/whl/cpu \
      && pip install -c /tmp/torch-constraints.txt -r /tmp/requirements-voiceid.txt -r /tmp/requirements-tts.txt \
           --extra-index-url https://download.pytorch.org/whl/cpu \
      && python -c "import torch, torchaudio, speechbrain, pocket_tts; print('torch', torch.__version__, 'torchaudio', torchaudio.__version__, '+ speechbrain + pocket-tts OK')" ; \
    fi

COPY libs /app/libs
COPY core/nelly /app/nelly

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)" || exit 1

CMD ["python", "-m", "nelly.main"]
