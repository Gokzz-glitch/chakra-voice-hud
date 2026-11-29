FROM node:24-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY index.html tsconfig.json ./
COPY public ./public
COPY src ./src
RUN npm run build

FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends espeak-ng libportaudio2 && rm -rf /var/lib/apt/lists/*
COPY server/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY NOTICE ./dist/NOTICE.txt
COPY server/*.py ./server/
COPY server/vosk-model-small-en-in-0.4 ./server/vosk-model-small-en-in-0.4
COPY --from=build /app/dist ./dist
ENV HOST=0.0.0.0 PORT=8080 PYTHONUNBUFFERED=1
USER 65534:65534
EXPOSE 8080
CMD ["python","server/app.py"]
