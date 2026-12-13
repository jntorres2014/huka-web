"""Modelos de la app Flask (usuarios locales + réplica local de Firebase)."""
from datetime import datetime

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    # Vinculo opcional con la cuenta de la app movil (Firestore userId).
    # Si esta vacio, las paginas de perfil intentan resolver por email.
    firebase_uid = db.Column(db.String(128), nullable=True, index=True)
    display_name = db.Column(db.String(120), nullable=True)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def __repr__(self) -> str:
        return f"<User {self.username}>"


# ---------------------------------------------------------------------------
# Réplica local de Firebase (alimentada por sync_service)
# ---------------------------------------------------------------------------

class PartePescaDB(db.Model):
    """Réplica local de un parte de pesca de Firestore."""
    __tablename__ = "partes_pesca_local"

    id = db.Column(db.String(128), primary_key=True)
    user_id = db.Column(db.String(128), index=True)
    fecha = db.Column(db.String(50))
    hora_inicio = db.Column(db.String(50))
    hora_fin = db.Column(db.String(50))
    duracion_horas = db.Column(db.Float)
    cantidad_total = db.Column(db.Integer, default=0)
    cantidad_devuelta = db.Column(db.Integer, default=0)
    tipo = db.Column(db.String(200))
    modalidad = db.Column(db.String(200))
    canas = db.Column(db.Integer)
    observaciones = db.Column(db.Text)
    ubicacion_nombre = db.Column(db.String(500))
    ubicacion_zona = db.Column(db.String(500))
    ubicacion_latitud = db.Column(db.Float)
    ubicacion_longitud = db.Column(db.Float)
    user_email = db.Column(db.String(255))
    user_display_name = db.Column(db.String(255))
    # Lista de capturas: [{especie, cantidad, retenidos, devueltos, peso}, ...]
    capturas = db.Column(db.JSON)
    total_peces = db.Column(db.Integer, default=0)
    device_modelo = db.Column(db.String(255))
    device_marca = db.Column(db.String(255))
    device_android = db.Column(db.String(50))
    device_app = db.Column(db.String(50))
    fotos = db.Column(db.JSON)   # lista de URLs de Firebase Storage
    estado = db.Column(db.String(100))
    synced_at = db.Column(db.DateTime)
    # Soft-delete: True si fue borrado en Firebase pero se conserva localmente
    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    deleted_at = db.Column(db.DateTime, nullable=True)

    def __repr__(self) -> str:
        return f"<PartePescaDB {self.id} user={self.user_id}>"


class FirebaseUserDB(db.Model):
    """Réplica local de un usuario de Firebase."""
    __tablename__ = "firebase_users_local"

    user_id = db.Column(db.String(128), primary_key=True)
    display_name = db.Column(db.String(255))
    email = db.Column(db.String(255))
    photo_url = db.Column(db.Text)
    bio = db.Column(db.Text)
    location_info = db.Column(db.String(255))
    encuesta_completa = db.Column(db.Boolean, default=False)
    encuesta_json = db.Column(db.JSON)   # fila completa de respuestas (pregunta_N: valor)
    created_at = db.Column(db.DateTime)
    last_login = db.Column(db.DateTime)
    synced_at = db.Column(db.DateTime)

    def __repr__(self) -> str:
        return f"<FirebaseUserDB {self.user_id}>"


class SyncLog(db.Model):
    """Registro de cada sincronización Firebase → local."""
    __tablename__ = "sync_log"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    started_at = db.Column(db.DateTime)
    finished_at = db.Column(db.DateTime)
    partes_synced = db.Column(db.Integer, default=0)
    users_synced = db.Column(db.Integer, default=0)
    # 'running' | 'success' | 'error'
    status = db.Column(db.String(50))
    error_msg = db.Column(db.Text)
    # 'startup' | 'schedule' | 'manual'
    triggered_by = db.Column(db.String(50))

    def __repr__(self) -> str:
        return f"<SyncLog #{self.id} {self.status}>"
