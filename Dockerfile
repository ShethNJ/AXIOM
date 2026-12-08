FROM node:24-slim AS ui
WORKDIR /w/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir fastapi uvicorn pydantic numpy scipy ortools networkx pyyaml mcp
COPY --from=ui /w/web/dist ./web/dist
ENV AXIOM_HOST=0.0.0.0 PYTHONUNBUFFERED=1
CMD ["sh", "-c", "python -m cpath.cli serve --port ${PORT:-8080}"]
