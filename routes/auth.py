"""Blueprint de autenticación: login, logout, registro."""
from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import login_required, login_user, logout_user, current_user

from extensions import db
from models import User

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))

    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip()
        password = request.form.get("password") or ""
        remember = bool(request.form.get("remember"))

        user = User.query.filter(
            (User.username == identifier) | (User.email == identifier.lower())
        ).first()

        if user is None or not user.check_password(password):
            flash("Usuario o contraseña incorrectos.", "danger")
            return render_template("login.html"), 401

        login_user(user, remember=remember)
        flash(f"¡Bienvenido, {user.username}!", "success")
        # Admins van al dashboard; usuarios comunes a su perfil
        default_url = url_for("dashboard.index") if user.is_admin else url_for("profile.me")
        next_url = request.args.get("next") or default_url
        return redirect(next_url)

    return render_template("login.html")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if not current_app.config.get("ALLOW_REGISTRATION", True):
        flash("El registro público está deshabilitado.", "warning")
        return redirect(url_for("auth.login"))

    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        password2 = request.form.get("password2") or ""

        errors = []
        if len(username) < 3:
            errors.append("El usuario tiene que tener al menos 3 caracteres.")
        if "@" not in email or "." not in email:
            errors.append("El email no parece válido.")
        if len(password) < 6:
            errors.append("La contraseña tiene que tener al menos 6 caracteres.")
        if password != password2:
            errors.append("Las contraseñas no coinciden.")
        if User.query.filter_by(username=username).first():
            errors.append("Ese usuario ya está tomado.")
        if User.query.filter_by(email=email).first():
            errors.append("Ese email ya está registrado.")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("register.html", username=username, email=email), 400

        user = User(username=username, email=email)
        user.set_password(password)
        # primer usuario que se registra queda como admin
        if User.query.count() == 0:
            user.is_admin = True
        db.session.add(user)
        db.session.commit()
        login_user(user)
        flash("Cuenta creada. ¡Bienvenido!", "success")
        return redirect(
            url_for("dashboard.index") if user.is_admin else url_for("profile.me")
        )

    return render_template("register.html")


@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    flash("Cerraste sesion.", "info")
    return redirect(url_for("auth.login"))
