FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y curl socat && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# Install CPU-only torch first to avoid pulling 2GB of NVIDIA CUDA libraries
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /app/data/bakery /app/data/sportsbook /app/data/property /app/data/fitness /app/data/email /app/data/db

EXPOSE 8100

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8100"]
