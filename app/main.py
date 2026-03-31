from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi_pagination import add_pagination

from app.api import api_router
from app.core.config import get_settings
from app.db.database import database


settings = get_settings()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.PROJECT_NAME,
        description=settings.PROJECT_DESCRIPTION,
        version="2.0.0",
        contact={
            "name": "KCCA",
            "url": "http://kcca.go.ug/",
            "email": "info@kcca.go.ug",
        },
        license_info={
            "name": "Apache 2.0",
            "url": "https://www.apache.org/licenses/LICENSE-2.0.html",
        },
    )

    # CORS (origins may be comma-separated string from env or list from default)
    cors_origins = settings.BACKEND_CORS_ORIGINS
    if isinstance(cors_origins, str):
        cors_origins = [o.strip() for o in cors_origins.split(",") if o.strip()]
    # Regex covers any localhost / 127.0.0.1 port (e.g. Vite 5173) even if env is mis-set.
    # If wildcard is configured, disable credentials so browsers accept `*` CORS responses.
    allow_all_origins = "*" in cors_origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_origin_regex=None if allow_all_origins else r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
        allow_credentials=False if allow_all_origins else True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Routers
    app.include_router(api_router)

    # Static files (uploads, stages UI, etc.)
    # Ensure directory exists before mounting so /static routes are always available.
    static_dir = Path(__file__).resolve().parent.parent / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    # Pagination
    add_pagination(app)

    @app.on_event("startup")
    async def on_startup() -> None:
        if not database.is_connected:
            await database.connect()

    @app.on_event("shutdown")
    async def on_shutdown() -> None:
        if database.is_connected:
            await database.disconnect()

    return app


app = create_app()

