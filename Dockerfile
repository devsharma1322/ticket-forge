FROM python:3.11-slim AS base

RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src/ src/

RUN pip install --no-cache-dir .

EXPOSE 8000
ENTRYPOINT ["ticket-forge"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8000"]
