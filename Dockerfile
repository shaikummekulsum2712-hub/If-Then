FROM python:3.12-slim
WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app backend/app
COPY frontend frontend

WORKDIR /srv/backend
ENV PYTHONUNBUFFERED=1
# One worker only: the timer must not run twice
CMD uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}
