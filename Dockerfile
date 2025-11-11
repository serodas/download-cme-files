FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
COPY getFiles.py .

RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "getFiles.py", "data.csv"]
