FROM python:3.12-alpine

WORKDIR /app
COPY server.py presence_history.py demo.py config.example.json ./
COPY static ./static

RUN apk add --no-cache tzdata \
    && mkdir -p /data \
    && addgroup -S dashboard \
    && adduser -S -G dashboard dashboard \
    && chown -R dashboard:dashboard /app /data

USER dashboard
EXPOSE 8080

CMD ["python", "server.py", "--config", "config.example.json", "--database", "/data/building.db"]
