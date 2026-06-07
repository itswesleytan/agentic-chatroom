# Container image for deploying the chatroom to Google Cloud Run.
FROM python:3.11-slim

WORKDIR /app

# Install deps first so this layer is cached when only code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the app (the .dockerignore keeps .env, .venv, etc. out of the image).
COPY . .

# Cloud Run sends traffic to the port named by $PORT (defaults to 8080).
# The shell form lets ${PORT} expand at runtime.
ENV PORT=8080
CMD exec uvicorn server:app --host 0.0.0.0 --port ${PORT}
