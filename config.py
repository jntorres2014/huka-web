"""Configuración central de la app Flask."""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    # Seguridad
    SECRET_KEY = os.getenv("SECRET_KEY", "cambiame-en-produccion-por-favor-1234567890")

    # Base de datos local SQLite (usuarios de la app)
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        f"sqlite:///{BASE_DIR / 'data' / 'huka.db'}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Firebase
    FIREBASE_CRED_PATH = os.getenv(
        "FIREBASE_CRED_PATH",
        str(BASE_DIR / "pesca-huka-firebase-adminsdk-fbsvc-b383f8ee00.json"),
    )

    # Cache de Firestore (segundos). Evita golpear la DB en cada request.
    # Se actualiza automáticamente cada media hora o cuando el usuario toca "Refrescar".
    FIRESTORE_CACHE_SECONDS = int(os.getenv("FIRESTORE_CACHE_SECONDS", "1800"))

    # Carpeta de exports temporales
    EXPORT_DIR = BASE_DIR / "exports"

    # Permite registrar nuevos usuarios desde la pantalla pública
    ALLOW_REGISTRATION = os.getenv("ALLOW_REGISTRATION", "true").lower() == "true"
