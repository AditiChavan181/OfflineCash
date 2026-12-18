FROM python:3.12-slim

WORKDIR /app

COPY security /app/security
COPY backend /app/backend

RUN pip install --no-cache-dir --no-deps -e /app/security \
    && pip install --no-cache-dir -e /app/backend

WORKDIR /app/backend

EXPOSE 8000

CMD ["uvicorn", "offlinecash_backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
