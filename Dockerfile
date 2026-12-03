# Runs locally (docker compose up) and as a Hugging Face Space (Docker SDK, port 7860).
FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV CASETRACE_DATA_DIR=/tmp/casetrace-data PORT=7860
EXPOSE 7860
CMD ["sh", "-c", "python -m uvicorn casetrace.app:app --host 0.0.0.0 --port ${PORT}"]
