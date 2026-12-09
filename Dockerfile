FROM python:3.14.2-slim-bookworm@sha256:e87711ef5c86aaeaa7031718a69db79d334d94c545c709583f651b8185870941

WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir --require-hashes -r requirements.txt

COPY src/ ./src/
COPY backend/ ./backend/
COPY database/migrations/ ./database/migrations/
COPY frontend/prototype/ ./frontend/prototype/

ENV PYTHONUNBUFFERED=1
EXPOSE 8000

CMD ["sh", "-c", "python -m backend.migrate && exec uvicorn src.main:app --host 0.0.0.0 --port 8000"]
