FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

RUN apt-get update \
  && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py ./app.py
COPY gate.py ./gate.py
COPY speech.py ./speech.py
COPY static ./static

EXPOSE 8767

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8767"]
