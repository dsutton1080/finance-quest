FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml ./
RUN pip install --no-cache-dir \
    "fastapi>=0.115" \
    "uvicorn[standard]>=0.32" \
    "httpx>=0.28" \
    "pydantic>=2.9" \
    "pydantic-settings>=2.6" \
    "pywebpush>=2.0,<3"

COPY src/ ./src/

EXPOSE 8441

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import httpx; httpx.get('http://localhost:8441/health', timeout=4).raise_for_status()" || exit 1

CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8441"]
