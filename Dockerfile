FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 5000

# Single worker: issues are stored in process memory
CMD ["sh", "-c", "gunicorn --workers 1 --threads 4 --bind \"${HOST:-0.0.0.0}:${PORT:-5000}\" app:app"]
