"""ASGI factory. The existing command-line grader stays independent of the API."""

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from .api import drafts, evaluation, reports, runs, session, works
from .db.base import configured_engine
from .domain.imports import ImportFault
from .services.imports import ImportProfile, read_profiles


def build_app(engine: Engine, auth: session.Auth, *,
              imports: dict[str, ImportProfile] | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="知序 · 学情分析", lifespan=lifespan)
    app.state.engine = engine
    app.state.auth = auth
    app.state.imports = {} if imports is None else imports
    app.include_router(session.router, prefix="/api")
    app.include_router(works.router, prefix="/api")
    app.include_router(runs.router, prefix="/api")
    app.include_router(drafts.router, prefix="/api")
    app.include_router(reports.router, prefix="/api")
    app.include_router(evaluation.router, prefix="/api")

    @app.get("/api/health")
    def health():
        try:
            with engine.connect() as db:
                # Validate connectivity and that the published-report schema exists.
                db.execute(text("SELECT draft_id FROM personal_report LIMIT 0"))
        except SQLAlchemyError:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ready"}

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError):
        # FastAPI's normal error object can contain the supplied credential.
        if request.scope.get("endpoint") is session.login:
            return JSONResponse({"detail": "登录参数无效，请检查账号和密码格式"}, status_code=422)
        return await request_validation_exception_handler(request, exc)

    @app.exception_handler(ImportFault)
    async def invalid_packet(request: Request, exc: ImportFault):
        return JSONResponse({"detail": str(exc), "missing": sorted(exc.missing),
                             "duplicates": sorted(exc.duplicates)}, status_code=422)

    @app.exception_handler(OperationalError)
    async def database_unavailable(request: Request, exc: OperationalError):
        return JSONResponse({"detail": "数据库暂不可用，请稍后重试"}, status_code=503)

    @app.middleware("http")
    async def prevent_private_caching(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    return app


def create_app() -> FastAPI:
    path = Path(os.environ["ZHIXU_ACCOUNTS_FILE"])
    auth = session.Auth(
        origin=os.environ["ZHIXU_ORIGIN"],
        secret=os.environ["ZHIXU_SESSION_SECRET"],
        accounts=json.loads(path.read_text(encoding="utf-8-sig")),
    )
    config = os.environ.get("ZHIXU_IMPORTS_FILE")
    profiles = read_profiles(Path(config)) if config is not None else {}
    app = build_app(configured_engine(), auth, imports=profiles)
    dist = Path(__file__).resolve().parents[2] / "prototype" / "dist"
    if (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dist, html=True), name="workspace")
    return app
