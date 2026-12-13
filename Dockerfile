# Stage 1: build the web page
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npx vite build --outDir /web/dist

# Stage 2: small Python image
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PUBLIC_DEMO=1
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./backend/
COPY --from=web /web/dist ./web/dist
RUN useradd --create-home app && chown -R app /app
USER app
# One worker: visitors live in memory. $PORT is set by Render and Cloud Run.
CMD ["sh", "-c", "exec uvicorn --factory app.main:build_app --app-dir backend --host 0.0.0.0 --port ${PORT:-8080} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
