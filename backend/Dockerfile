FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home --uid 10001 mithly
COPY chat_smoke_test.py connections_smoke_test.py main.py media_utils.py media_smoke_test.py media_test_fixtures.json smoke_test.py social_smoke_test.py schema.sql emoji_allowlist.json ./
USER mithly
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--ws-max-size", "4096", "--ws-max-queue", "4"]
