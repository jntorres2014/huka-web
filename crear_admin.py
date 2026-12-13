"""Crea una cuenta de administrador desde la terminal (reemplaza al viejo /register).

Uso:
    python crear_admin.py

No arranca la sincronizacion con Firebase: solo toca la tabla `users`.
Si la base viene de una version con roles, correr antes `python migrar_solo_admin.py`.
"""
import getpass
import sys

from flask import Flask

from config import Config
from extensions import db
from models import User


def main() -> int:
    flask_app = Flask(__name__)
    flask_app.config.from_object(Config)
    db.init_app(flask_app)

    username = input("Usuario: ").strip()
    email = input("Email: ").strip().lower()
    password = getpass.getpass("Contraseña (mínimo 6): ")
    password2 = getpass.getpass("Repetir contraseña: ")

    errors = []
    if len(username) < 3:
        errors.append("El usuario tiene que tener al menos 3 caracteres.")
    if "@" not in email or "." not in email:
        errors.append("El email no parece válido.")
    if len(password) < 6:
        errors.append("La contraseña tiene que tener al menos 6 caracteres.")
    if password != password2:
        errors.append("Las contraseñas no coinciden.")

    with flask_app.app_context():
        db.create_all()
        if User.query.filter_by(username=username).first():
            errors.append("Ese usuario ya existe.")
        if User.query.filter_by(email=email).first():
            errors.append("Ese email ya está registrado.")
        if errors:
            print("\n".join("- " + e for e in errors))
            return 1

        user = User(username=username, email=email)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        print("Cuenta de administrador '{}' creada.".format(username))
    return 0


if __name__ == "__main__":
    sys.exit(main())
