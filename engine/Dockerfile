FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y curl socat && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /app/data/bakery /app/data/sportsbook /app/data/property /app/data/fitness /app/data/email

EXPOSE 8100

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8100"]
