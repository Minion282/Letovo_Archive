FROM python:3.12.14-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.txt ./
RUN --mount=type=secret,id=proxy_ca \
    if [ -f /run/secrets/proxy_ca ]; then PIP_CERT=/run/secrets/proxy_ca python -m pip install --no-cache-dir -r requirements.txt; else python -m pip install --no-cache-dir -r requirements.txt; fi \
    && groupadd --gid 10001 archive \
    && useradd --uid 10001 --gid 10001 --no-create-home archive \
    && mkdir -p /app/private_media /app/staticfiles \
    && chown -R 10001:10001 /app/private_media /app/staticfiles
COPY --chown=10001:10001 . /app
USER 10001:10001
RUN SECRET_KEY=build-only-placeholder-key-never-used-by-running-service POSTGRES_PASSWORD=build-only HTTP_LOCAL=1 python manage.py collectstatic --noinput
EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--timeout", "120", "--no-control-socket", "--access-logfile", "-", "--error-logfile", "-"]
