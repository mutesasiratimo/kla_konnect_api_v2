import sqlalchemy
import databases

from app.core.config import get_settings


settings = get_settings()

# Default to a local SQLite database if none is provided.
DATABASE_URL = settings.DATABASE_URL or "sqlite:///./dmmp_api_v2.db"

database = databases.Database(DATABASE_URL)
metadata = sqlalchemy.MetaData()

engine = sqlalchemy.create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)

