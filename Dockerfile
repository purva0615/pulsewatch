FROM node:22-bookworm-slim AS frontend
WORKDIR /src
COPY frontend/package*.json ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build
FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN groupadd -g 10001 pulsewatch && useradd -u 10001 -g 10001 -M pulsewatch
COPY requirements.txt ./
RUN python -m pip install --only-binary=:all: -r requirements.txt && python -m pip check
COPY pulsewatch/ pulsewatch/
COPY migrations/ migrations/
COPY alembic.ini ./
COPY --from=frontend /src/dist frontend/dist
USER 10001:10001
EXPOSE 8001
CMD ["python","-m","pulsewatch.production"]
