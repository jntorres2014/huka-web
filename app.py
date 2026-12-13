"""Punto de entrada de la app Flask."""
from __future__ import annotations

import os
from pathlib import Path

from flask import Flask

from config import Config
from extensions import db, login_manager, csrf


def _configure_sqlite_wal(app: Flask) -> None:
    """
    En SQLite (desarrollo), activa WAL mode y aumenta busy_timeout.
    WAL permite lecturas y escrituras concurrentes sin bloquearse entre si,
    lo que evita 'database is locked' cuando la sync corre en background.
    No hace nada en PostgreSQL.
    """
    if "sqlite" not in app.config.get("SQLALCHEMY_DATABASE_URI", ""):
        return

    # Timeout a nivel de la libreria sqlite3 de Python (en segundos).
    # Es la primera linea de defensa antes de que SQLite reporte "database is locked".
    opts = app.config.setdefault("SQLALCHEMY_ENGINE_OPTIONS", {})
    opts.setdefault("connect_args", {})["timeout"] = 60  # 60 segundos

    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    @event.listens_for(Engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _rec):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=60000")  # 60 segundos
        cursor.close()


def create_app(config_class: type = Config) -> Flask:
    app = Flask(__name__, instance_relative_config=False)
    app.config.from_object(config_class)

    # Preservar el orden de las claves en las respuestas JSON
    # (Flask 2.x sortea por defecto, lo que rompe el orden de columnas en encuestas)
    app.json.sort_keys = False

    # WAL mode para SQLite en desarrollo (evita 'database is locked' con sync en background)
    _configure_sqlite_wal(app)

    Path(app.config["EXPORT_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(Path(__file__).resolve().parent / "data").mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    from models import User

    @login_manager.user_loader
    def load_user(user_id: str):
        try:
            return db.session.get(User, int(user_id))
        except Exception:
            return None

    from routes.auth import auth_bp
    from routes.dashboard import dashboard_bp
    from routes.admin import admin_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(admin_bp)

    @app.template_filter("fmtfecha")
    def fmtfecha_filter(s):
        """Normaliza cualquier formato de fecha a DD/MM/YYYY."""
        if not s:
            return "—"
        s = str(s)[:10]
        if len(s) == 10 and s[4] == "-":
            return s[8:10] + "/" + s[5:7] + "/" + s[0:4]
        return s

    with app.app_context():
        db.create_all()
        _migrate_drop_is_admin()
        _lazy_migrate_users()
        _lazy_migrate_local_tables()

    return app


def _lazy_migrate_users() -> None:
    """Agrega columnas nuevas a la tabla users si faltan (SQLite)."""
    from sqlalchemy import inspect, text

    insp = inspect(db.engine)
    if "users" not in insp.get_table_names():
        return
    cols = {c["name"] for c in insp.get_columns("users")}
    statements = []
    if "firebase_uid" not in cols:
        statements.append("ALTER TABLE users ADD COLUMN firebase_uid VARCHAR(128)")
    if "display_name" not in cols:
        statements.append("ALTER TABLE users ADD COLUMN display_name VARCHAR(120)")
    if not statements:
        return
    with db.engine.begin() as conn:
        for sql in statements:
            try:
                conn.execute(text(sql))
            except Exception as e:
                print("Migracion (users):", sql, "->", e)


def _migrate_drop_is_admin() -> None:
    """Quita la columna users.is_admin: la app ahora tiene un unico rol (administrador).

    Falla cerrado: si quedan cuentas sin permisos de admin, NO arranca, porque sin
    el chequeo de rol esas cuentas ganarian acceso total. Se resuelve con
    `python migrar_solo_admin.py` (borra esas cuentas y quita la columna).
    """
    from sqlalchemy import inspect, text

    insp = inspect(db.engine)
    if "users" not in insp.get_table_names():
        return
    if "is_admin" not in {c["name"] for c in insp.get_columns("users")}:
        return

    with db.engine.begin() as conn:
        pendientes = conn.execute(
            text("SELECT COUNT(*) FROM users WHERE is_admin IS NULL OR is_admin = :f"),
            {"f": False},
        ).scalar()
    if pendientes:
        raise RuntimeError(
            "Hay {} cuenta(s) sin permisos de admin en la tabla users. Esta version solo "
            "tiene el rol administrador, asi que esas cuentas tendrian acceso total. "
            "Ejecuta `python migrar_solo_admin.py` para revisarlas/borrarlas y "
            "migrar la base antes de arrancar.".format(pendientes)
        )

    is_pg = db.engine.dialect.name == "postgresql"
    sql = "ALTER TABLE users DROP COLUMN " + ("IF EXISTS " if is_pg else "") + "is_admin"
    with db.engine.begin() as conn:
        conn.execute(text(sql))
    print("Migracion: columna 'is_admin' eliminada de 'users'")


def _lazy_migrate_local_tables() -> None:
    """Agrega columnas nuevas a las tablas de replica local si faltan.
    Compatible con SQLite (desarrollo) y PostgreSQL (produccion).
    """
    from sqlalchemy import inspect, text

    is_pg = db.engine.dialect.name == "postgresql"
    insp = inspect(db.engine)

    # Definicion: (nombre_col, tipo_sqlite, tipo_pg)
    # Todas las columnas que se agregaron despues de la creacion inicial de la tabla.
    # Seguro ejecutar multiples veces: SQLite verifica existencia, PG usa IF NOT EXISTS.
    migrations = {
        "partes_pesca_local": [
            # Campos de horario y duracion
            ("hora_inicio",       "TEXT",                     "VARCHAR(50)"),
            ("hora_fin",          "TEXT",                     "VARCHAR(50)"),
            ("duracion_horas",    "REAL",                     "DOUBLE PRECISION"),
            # Modalidad y equipo
            ("modalidad",         "TEXT",                     "VARCHAR(200)"),
            ("canas",             "INTEGER",                  "INTEGER"),
            # Datos del usuario
            ("user_email",        "TEXT",                     "VARCHAR(255)"),
            ("user_display_name", "TEXT",                     "VARCHAR(255)"),
            # Totales y device
            ("total_peces",       "INTEGER",                  "INTEGER"),
            ("device_modelo",     "TEXT",                     "VARCHAR(255)"),
            ("device_marca",      "TEXT",                     "VARCHAR(255)"),
            ("device_android",    "TEXT",                     "VARCHAR(50)"),
            ("device_app",        "TEXT",                     "VARCHAR(50)"),
            # JSON y estado
            ("fotos",             "TEXT",                     "TEXT"),
            ("estado",            "TEXT",                     "VARCHAR(100)"),
            # Soft-delete
            ("is_deleted",        "BOOLEAN NOT NULL DEFAULT 0", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("deleted_at",        "DATETIME",                   "TIMESTAMP WITH TIME ZONE"),
        ],
        "firebase_users_local": [
            ("encuesta_json", "TEXT", "TEXT"),
        ],
    }

    for table, cols in migrations.items():
        if table not in insp.get_table_names():
            continue
        existing = {c["name"] for c in insp.get_columns(table)}
        with db.engine.begin() as conn:
            for col_name, sqlite_type, pg_type in cols:
                if col_name in existing:
                    continue
                col_type = pg_type if is_pg else sqlite_type
                if is_pg:
                    # PostgreSQL soporta IF NOT EXISTS
                    sql = "ALTER TABLE {} ADD COLUMN IF NOT EXISTS {} {}".format(
                        table, col_name, col_type)
                else:
                    sql = "ALTER TABLE {} ADD COLUMN {} {}".format(
                        table, col_name, col_type)
                try:
                    conn.execute(text(sql))
                    print("Migracion: columna '{}' en '{}'".format(col_name, table))
                except Exception as e:
                    print("Migracion ({}.{}): {}".format(table, col_name, e))


app = create_app()

import os as _os
from services.sync_service import init_sync as _init_sync

# En debug mode, Werkzeug levanta DOS procesos (reloader + worker).
# Si iniciamos sync en ambos, compiten por escribir en SQLite -> "database is locked".
# WERKZEUG_RUN_MAIN='true' solo esta seteado en el proceso worker (el real).
# En produccion (gunicorn), app.debug=False y siempre se inicia.
_is_worker = not app.debug or _os.environ.get("WERKZEUG_RUN_MAIN") == "true"
if _is_worker:
    _init_sync(app, app.config["FIREBASE_CRED_PATH"])


if __name__ == "__main__":
    host = os.getenv("FLASK_HOST", "127.0.0.1")
    port = int(os.getenv("FLASK_PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "1") == "1"
    print("Huka web -> http://{}:{}".format(host, port))
    app.run(host=host, port=port, debug=debug)
