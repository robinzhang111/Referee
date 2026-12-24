from asyncio import Lock
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.api.router import router
from app.config import Settings
from app.db.instance_lock import instance_lock
from app.db.seed import seed_builtin_tags
from app.db.session import create_db_engine, migrate_database
from app.logging_utils import LoggedTaskRunner, log_activity, runtime_logging


FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        with instance_lock(settings.data_dir, settings.server_port), runtime_logging(settings.log_path) as logger:
            app.state.runtime_logger = logger
            logger.info("service_start port=%s", settings.server_port)
            try:
                # Warm the native runtime before background detector threads can import it.
                try:
                    import numpy
                except ImportError:
                    pass
                settings.db_path.parent.mkdir(parents=True, exist_ok=True)
                (settings.files_dir / "导出文件").mkdir(parents=True, exist_ok=True)
                engine = create_db_engine(settings.db_path)
                try:
                    app.state.engine = engine
                    app.state.session_factory = sessionmaker(engine, expire_on_commit=False)
                    app.state.task_runner = LoggedTaskRunner(logger)
                    try:
                        migrate_database(settings, engine)
                        with app.state.session_factory.begin() as db:
                            seed_builtin_tags(db)
                        from app.live.service import LiveIrsService

                        app.state.live_service = LiveIrsService(settings, app.state.session_factory)
                        try:
                            yield
                        finally:
                            app.state.live_service.shutdown()
                    finally:
                        app.state.task_runner.shutdown()
                finally:
                    engine.dispose()
            except Exception as error:
                logger.error("service_failure type=%s", type(error).__name__)
                raise
            finally:
                logger.info("service_stop")
                app.state.runtime_logger = None

    app = FastAPI(title="Referee Review V2", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.include_router(router)

    def guard_upload_during_cleanup(app):
        lock = Lock()

        async def guarded(scope, receive, send):
            path = scope.get("path", "")
            if scope.get("method") == "POST" and (path == "/api/system/orphans/clean" or (
                path.startswith("/api/matches/") and path.endswith("/media/upload")
            )):
                # Uploads write files before their database references are committed.
                async with lock:
                    await app(scope, receive, send)
            else:
                await app(scope, receive, send)

        return guarded

    app.add_middleware(guard_upload_during_cleanup)
    app.add_middleware(log_activity)

    @app.exception_handler(IntegrityError)
    async def integrity_error(_request: Request, _error: IntegrityError):
        return JSONResponse(status_code=409, content={"detail": "数据约束冲突"})

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, error: RequestValidationError):
        detail = "; ".join(
            f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
            for item in error.errors()
        )
        return JSONResponse(status_code=422, content={"detail": detail})

    frontend_dist = FRONTEND_DIST.resolve()
    if (frontend_dist / "index.html").is_file():
        if (frontend_dist / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=frontend_dist / "assets"), name="assets")

        @app.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                       include_in_schema=False)
        def frontend(path: str, request: Request):
            if path == "api" or path.startswith("api/"):
                raise HTTPException(404, "Not Found")
            if request.method not in ("GET", "HEAD"):
                raise HTTPException(405, "Method Not Allowed", headers={"Allow": "GET, HEAD"})
            target = (frontend_dist / path).resolve()
            if not target.is_relative_to(frontend_dist):
                raise HTTPException(404, "Not Found")
            return FileResponse(target if target.is_file() else frontend_dist / "index.html")

    return app


app = create_app()
