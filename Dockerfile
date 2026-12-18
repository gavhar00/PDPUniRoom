# UniRoom boti uchun konteyner. Baza bilan birga ishga tushirish: docker compose up -d --build
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --system --uid 10001 --create-home uniroom
COPY --chown=uniroom:uniroom . .
USER uniroom

CMD ["python", "main.py"]
