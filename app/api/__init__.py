from fastapi import APIRouter

from app.api.v2 import api_router as api_v2_router
from app.core.config import get_settings


settings = get_settings()

api_router = APIRouter()
api_router.include_router(api_v2_router, prefix=settings.API_PREFIX)

