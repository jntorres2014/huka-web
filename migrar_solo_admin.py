"""Migra la base de la version con roles (admin / usuario) a la version solo-admin.

Que hace:
  1. Lista las cuentas SIN permisos de admin (tabla `users`).
  2. Si hay, pide confirmacion escribiendo BORRAR y las elimina.
  3. Quita la columna `users.is_admin`.

Por que hace falta: la app ya no chequea roles, asi que cualquier cuenta que quede
en la tabla tiene acceso total. Por eso app.py se niega a arrancar si encuentra
cuentas no-admin sin migrar.

Uso (local):      python migrar_solo_admin.py
Uso (Render/PG):  correrlo con DATABASE_URL apuntando a la base de produccion.
Hacer un backup de la base antes de correrlo.
"""
import sys

from flask import Flask
from sqlalchemy import inspect, text

from config import Config
from extensions import db


def main() -> int:
    flask_app = Flask(__name__)
    flask_app.config.from_object(Config)
    db.init_app(flask_app)

    with flask_app.app_context():
        insp = inspect(db.engine)
        if "users" not in insp.get_table_names():
            print("No existe la tabla 'users'. Nada que migrar.")
            return 0
        if "is_admin" not in {c["name"] for c in insp.get_columns("users")}:
            print("La columna 'is_admin' ya no existe. Nada que migrar.")
            return 0

        print("Base:", db.engine.url.render_as_string(hide_password=True))
        with db.engine.begin() as conn:
            no_admin = conn.execute(
                text("SELECT id, username, email FROM users WHERE is_admin IS NULL OR is_admin = :f"),
                {"f": False},
            ).fetchall()
            total = conn.execute(text("SELECT COUNT(*) FROM users")).scalar()

        if no_admin:
            print("\nCuentas SIN permisos de admin ({} de {}):".format(len(no_admin), total))
            for r in no_admin:
                print("  id={}  {}  <{}>".format(r[0], r[1], r[2]))
            if len(no_admin) == total:
                print("\nSon TODAS las cuentas: borrarlas te dejaria sin acceso. Cancelo.")
                print("Hacé admin a una desde el panel (version vieja) o por SQL y reintentá.")
                return 1
            if input("\nEscribí BORRAR para eliminarlas (otra cosa cancela): ").strip() != "BORRAR":
                print("Cancelado, no se tocó nada.")
                return 1
            with db.engine.begin() as conn:
                conn.execute(
                    text("DELETE FROM users WHERE is_admin IS NULL OR is_admin = :f"),
                    {"f": False},
                )
            print("Cuentas eliminadas.")
        else:
            print("Todas las cuentas ({}) ya son admin.".format(total))

        is_pg = db.engine.dialect.name == "postgresql"
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE users DROP COLUMN " + ("IF EXISTS " if is_pg else "") + "is_admin"))
        print("Columna 'is_admin' eliminada. Migración lista.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
