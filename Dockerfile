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
# Public demo: visitors approve SIMULATED actions on the synthetic project without the terminal token (README
# "Public demo mode"). Spend caps below are defaults; the host's environment settings override them. The model key
# (CLINE_API_KEY) is set only in the host's environment, never here.
ENV AXIOM_PUBLIC_DEMO=1     CPATH_MISSION_MODEL_BUDGET_USD=0.05     CPATH_LLM_PROCESS_BUDGET_USD=0.50
CMD ["sh", "-c", "python -m cpath.cli serve --port ${PORT:-8080}"]
