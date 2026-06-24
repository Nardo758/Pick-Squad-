FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY src ./src
COPY schema.sql ./

RUN pip install --no-cache-dir -e .

EXPOSE 8000

CMD ["python", "-m", "pickfeed.main"]
