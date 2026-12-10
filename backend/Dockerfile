# Build from project root:
#   docker build -f backend/Dockerfile -t library-lms .
# Run:
#   docker run -p 8000:8000 --env-file backend/.env.example library-lms

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend /app/backend
COPY frontend /app/frontend

WORKDIR /app/backend
EXPOSE 8000

CMD ["sh", "-c", "python manage.py migrate --noinput && gunicorn library.wsgi:application --bind 0.0.0.0:8000 --workers 3"]

