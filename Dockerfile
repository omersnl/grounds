FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
COPY backend/ backend/
RUN pip install --no-cache-dir ./backend
COPY data/campus/ data/campus/
ENV GROUNDS_DATA=/app/data/campus/campus.json
COPY pipeline/precompute_games.py pipeline/
RUN OPENBLAS_NUM_THREADS=1 python pipeline/precompute_games.py /app/forecasts
ENV GROUNDS_FORECASTS=/app/forecasts
COPY --from=web /web/dist web/dist
ENV GROUNDS_WEB=/app/web/dist
RUN useradd --system grounds
USER grounds
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn grounds.api:app --host 0.0.0.0 --port ${PORT:-8000}"]
