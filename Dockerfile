# The digest pins the exact image that was reviewed. Update the tag and the digest together.
FROM python:3.14.11-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    SCHEDMEN_HOST=0.0.0.0 SCHEDMEN_DATA=/data SCHEDMEN_KEY_FILE=/key/master.key SCHEDMEN_BACKUPS=/backups

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --only-binary=:all: --no-deps -r requirements.txt && pip check
COPY schedmen ./schedmen

# New volumes take over these owners, so the app never needs root.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin schedmen \
    && install -d -m 700 -o schedmen -g schedmen /data /key /backups
USER 10001

VOLUME ["/data", "/key", "/backups"]
EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8787/health', timeout=4)"]
ENTRYPOINT ["python", "-m", "schedmen"]
CMD ["serve"]
