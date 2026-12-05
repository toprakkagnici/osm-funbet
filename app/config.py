import os
from datetime import datetime
from zoneinfo import ZoneInfo


def _db_url() -> str:
    url = os.getenv("DATABASE_URL", "sqlite:///./funbet.db")
    # Railway "postgresql://..." verir; SQLAlchemy'ye psycopg3 sürücüsünü söylüyoruz
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


DATABASE_URL = _db_url()
SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-degistir")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
# Doluysa kayıt olurken bu davet kodu istenir
REGISTER_CODE = os.getenv("REGISTER_CODE", "").strip()
TZ = ZoneInfo(os.getenv("APP_TIMEZONE", "Europe/Istanbul"))


def now_local() -> datetime:
    """Lig saat dilimine göre şu an (tz bilgisi olmadan, DB'deki saatlerle karşılaştırmak için)."""
    return datetime.now(TZ).replace(tzinfo=None, microsecond=0)
