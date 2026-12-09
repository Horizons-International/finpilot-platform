FROM python:3.12-slim

WORKDIR /app

COPY backend/pyproject.toml .
COPY backend/uv.lock .

RUN pip install --no-cache-dir uv

RUN uv sync --frozen --no-install-project

COPY backend/ .
COPY frontend/ /frontend/

EXPOSE 8000

CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
