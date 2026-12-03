FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY pyproject.toml README.md ./
COPY config/ ./config/
COPY src/ ./src/
COPY app/ ./app/
COPY sql/ ./sql/
COPY tests/fixtures/ ./tests/fixtures/

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -e .

EXPOSE 8501

CMD ["sh", "-c", "trace run --n-trades 25000 && streamlit run app/streamlit_app.py --server.address=0.0.0.0 --server.port=8501 --server.headless=true"]
