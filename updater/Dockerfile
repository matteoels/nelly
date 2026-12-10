# Updater : pilote Docker pour mettre Nelly à jour (et revenir en arrière si besoin).
# Contexte de construction : la racine du dépôt.
FROM docker:27-cli

ARG NELLY_VERSION=0.0.0-dev
ENV NELLY_VERSION=${NELLY_VERSION} \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    TZ=Europe/Brussels

# python3 : l'updater ; cosign : vérification des signatures ; tzdata : fenêtre horaire locale.
RUN apk add --no-cache python3 tzdata \
    && (docker compose version || apk add --no-cache docker-cli-compose) \
    && (apk add --no-cache cosign \
        || (wget -qO /usr/local/bin/cosign https://github.com/sigstore/cosign/releases/download/v2.4.1/cosign-linux-amd64 \
            && chmod +x /usr/local/bin/cosign)) \
    && docker compose version && cosign version

WORKDIR /app
COPY updater/updater /app/updater

ENTRYPOINT []
CMD ["python3", "-m", "updater.main"]
