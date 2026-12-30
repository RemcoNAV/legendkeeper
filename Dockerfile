FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py legendkeeper.py signin.py text.py ./

# A break-in should not land in an administrator account.
RUN useradd --system --no-create-home connector
USER connector

# Cloud Run chooses the port and passes it in as PORT.
CMD ["sh", "-c", "exec uvicorn --factory app:create_app --host 0.0.0.0 --port ${PORT:-8080}"]
