FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py .
COPY src/ ./src/

RUN mkdir -p /app/data
ENV DEVTRACK_DB_PATH=/app/data/devtrack.db

EXPOSE 8000

CMD ["python", "server.py", "--transport", "streamable-http", "--host", "0.0.0.0", "--port", "8000"]
