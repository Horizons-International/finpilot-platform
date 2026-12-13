FROM python:3.12-slim

WORKDIR /app

# pytesseract is only a Python wrapper. Install the native Tesseract engine
# and both configured language packs into every API/worker image.
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-eng \
    tesseract-ocr-ara \
    && rm -rf /var/lib/apt/lists/*

COPY backend/pyproject.toml .
COPY backend/uv.lock .

RUN pip install --no-cache-dir uv

RUN uv sync --frozen --no-install-project

COPY backend/ .
COPY frontend/ /frontend/

EXPOSE 8000

CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
