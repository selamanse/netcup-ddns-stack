FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN useradd --create-home --uid 10001 appuser

COPY netcup_ddns.py /app/netcup_ddns.py

USER appuser

CMD ["python", "/app/netcup_ddns.py"]
