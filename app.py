"""Punto de entrada de la app Flask."""
from __future__ import annotations

import os
from pathlib import Path

from flask import Flask

from config import Config
from extensions import db, login_manager


def create_app(config_class: type = Config) -> Flask:
    app = Flask(__name__, instance_relative_config=False)
    app.config.from_object(config_class)

    Path(app.config["EXPORT_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(Path(__file__).resolve().parent / "data").mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)

    from models import User

    @login_manager.user_loader
    def load_user(user_id: str):
        try:
            return db.session.get(User, int(user_id))
        except Exception:
            return None

    from routes.auth import auth_bp
    from routes.dashboard import dashboard_bp
    from routes.profile import profile_bp
    from routes.admin import admin_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(admin_bp)

    with app.app_context():
        db.create_all()
        _lazy_migrate_users()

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


app = create_app()


if __name__ == "__main__":
    host = os.getenv("FLASK_HOST", "127.0.0.1")
    port = int(os.getenv("FLASK_PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "1") == "1"
    print(f"Huka web -> http://{host}:{port}")
    app.run(host=host, port=port, debug=debug)
