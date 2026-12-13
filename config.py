"""Configuracion central de la app Flask."""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _build_db_uri() -> str:
    """
    Render (y Heroku) proveen DATABASE_URL con prefijo 'postgres://'
    que SQLAlchemy 1.4+ rechaza — hay que convertirlo a 'postgresql://'.
    Si no hay DATABASE_URL, usa SQLite local (desarrollo).
    """
    url = os.getenv("DATABASE_URL", "")
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url:
        return url
    return "sqlite:///" + str(BASE_DIR / "data" / "huka.db")


class Config:
    # Seguridad
    SECRET_KEY = os.getenv("SECRET_KEY", "cambiame-en-produccion-por-favor-1234567890")

    # Base de datos: PostgreSQL en produccion, SQLite en desarrollo
    SQLALCHEMY_DATABASE_URI = _build_db_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Pool de conexiones (solo aplica a PostgreSQL, SQLite lo ignora)
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,       # detecta conexiones caidas antes de usarlas
        "pool_recycle": 280,         # recicla conexiones cada 4.5 min (Render corta a 5 min)
        "pool_size": 5,
        "max_overflow": 10,
    }

    # Firebase
    FIREBASE_CRED_PATH = os.getenv(
        "FIREBASE_CRED_PATH",
        str(BASE_DIR / "pesca-huka-firebase-adminsdk-fbsvc-b383f8ee00.json"),
    )

    # Carpeta de exports temporales
    EXPORT_DIR = BASE_DIR / "exports"

