import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from src.api.routes import etl_router, router
from src.api.scenarios import router as scenarios_router
from src.api.settings import Settings
from src.db.config import PROJECT_ROOT
from src.etl.scheduler import EtlScheduler

LOGGER = logging.getLogger(__name__)
API_REFERENCE = PROJECT_ROOT / "docs" / "api" / "index.html"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        scheduler = EtlScheduler(settings) if settings.scheduler_enabled else None
        if scheduler is not None:
            scheduler.start()
        try:
            yield
        finally:
            if scheduler is not None:
                await asyncio.to_thread(scheduler.stop)

    app = FastAPI(title="Yield Curves API", version="1.0.0", lifespan=lifespan)
    app.state.settings = settings
    app.include_router(router)
    app.include_router(etl_router)
    app.include_router(scenarios_router)

    @app.get("/reference", include_in_schema=False)
    def api_reference():
        return FileResponse(API_REFERENCE, media_type="text/html")

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError):
        LOGGER.error("Database error serving %s", request.url.path, exc_info=exc)
        return JSONResponse(
            status_code=503,
            content={"detail": "База данных недоступна или схема не обновлена"},
        )

    return app


app = create_app()
