FROM node:22-bookworm-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS frontend
WORKDIR /src/prototype
COPY prototype/package.json prototype/package-lock.json ./
RUN PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm ci --no-audit --no-fund
COPY prototype/*.js prototype/*.vue prototype/*.css prototype/index.html ./
COPY prototype/runtime/ ./runtime/
RUN npm run build:server

FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend/requirements-dev.lock ./backend/
RUN python -m pip install --no-cache-dir --no-deps -r backend/requirements-dev.lock \
    && python -m pip check \
    && groupadd --gid 10001 zhixu \
    && useradd --uid 10001 --gid 10001 --no-create-home zhixu

COPY backend/app/ ./backend/app/
COPY backend/alembic.ini backend/demo-imports.json ./backend/
COPY backend/migrations/ ./backend/migrations/
COPY docs/superpowers/specs/examples/descriptive-statistics/manifest.json ./docs/superpowers/specs/examples/descriptive-statistics/
COPY ops/bootstrap.py ./ops/
COPY --from=frontend /src/prototype/dist/ ./prototype/dist/

USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
