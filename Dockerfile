# SetuHaul exception agent: one container, one SQLite database, port 8080.
# Run exactly ONE copy: SQLite is the system of record, so two copies would disagree about bookings.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SETUHAUL_DB=/app/var/setuhaul.db \
    SETUHAUL_RESET_ON_START=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY setuhaul/ setuhaul/
COPY data/seed.db data/seed.db

RUN useradd --create-home --uid 10001 app && mkdir -p /app/var && chown -R app /app/var
USER app

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health')"
CMD ["uvicorn", "setuhaul.api:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*"]
