FROM python:3.13-slim

WORKDIR /app

ENV PYTHONPATH="${PYTHONPATH}:/"

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
