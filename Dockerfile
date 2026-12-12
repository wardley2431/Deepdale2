FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=config.settings

WORKDIR /app
COPY requirements.txt /app/requirements.txt
# Native dependencies have ARM64/AMD64 wheels; fail clearly rather than attempt
# an unsupported source build on a small Raspberry Pi.
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && groupadd --gid 10001 deepdale \
    && useradd --uid 10001 --gid deepdale --no-create-home deepdale

COPY --chown=deepdale:deepdale . /app
RUN mkdir -p /app/media /app/staticfiles \
    && chown deepdale:deepdale /app/media /app/staticfiles \
    && chmod 750 /app/media \
    && chmod 755 /app/entrypoint.sh

USER deepdale
EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]
