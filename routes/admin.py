"""Panel de administracion: gestion de usuarios web."""
from __future__ import annotations

from flask import (
    Blueprint, current_app, flash, redirect, render_template, request, url_for,
)
from flask_login import current_user, login_required

from extensions import db
from models import User

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/usuarios")
@login_required
def users_list():
    users = User.query.order_by(User.created_at.desc()).all()
    return render_template("admin/usuarios.html", users=users)


@admin_bp.route("/usuarios/crear", methods=["POST"])
@login_required
def create_user():
    username = (request.form.get("username") or "").strip()
    email = (request.form.get("email") or "").strip().lower()
    password = (request.form.get("password") or "").strip()

    errors = []
    if len(username) < 3:
        errors.append("El usuario debe tener al menos 3 caracteres.")
    if "@" not in email or "." not in email:
        errors.append("El email no parece válido.")
    if len(password) < 6:
        errors.append("La contraseña debe tener al menos 6 caracteres.")
    if User.query.filter_by(username=username).first():
        errors.append(f"El usuario '{username}' ya existe.")
    if User.query.filter_by(email=email).first():
        errors.append(f"El email '{email}' ya está registrado.")

    if errors:
        for e in errors:
            flash(e, "danger")
        return redirect(url_for("admin.users_list"))

    user = User(username=username, email=email)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    flash(f"Cuenta de {username} creada correctamente.", "success")
    return redirect(url_for("admin.users_list"))


@admin_bp.route("/usuarios/<int:user_id>/reset-password", methods=["POST"])
@login_required
def reset_password(user_id: int):
    user = db.session.get(User, user_id)
    if not user:
        flash("Usuario no encontrado.", "danger")
        return redirect(url_for("admin.users_list"))
    new_pass = (request.form.get("new_password") or "").strip()
    if len(new_pass) < 6:
        flash("La nueva contrasena debe tener al menos 6 caracteres.", "danger")
        return redirect(url_for("admin.users_list"))
    user.set_password(new_pass)
    db.session.commit()
    flash(f"Contrasena de {user.username} actualizada.", "success")
    return redirect(url_for("admin.users_list"))


@admin_bp.route("/usuarios/<int:user_id>/delete", methods=["POST"])
@login_required
def delete_user(user_id: int):
    user = db.session.get(User, user_id)
    if not user:
        flash("Usuario no encontrado.", "danger")
        return redirect(url_for("admin.users_list"))
    if user.id == current_user.id:
        flash("No podes borrar tu propia cuenta.", "warning")
        return redirect(url_for("admin.users_list"))
    if User.query.count() <= 1:
        flash("No podes borrar la unica cuenta que queda.", "warning")
        return redirect(url_for("admin.users_list"))
    username = user.username
    db.session.delete(user)
    db.session.commit()
    flash(f"Cuenta de {username} eliminada.", "info")
    return redirect(url_for("admin.users_list"))


# ---------------------------------------------------------------------------
# Inspector raw de Firestore (para debuggear esquemas)
# ---------------------------------------------------------------------------
@admin_bp.route("/inspect")
@login_required
def inspect():
    """
    Navegador de Firestore. Soporta paths arbitrarios:
      ?path=                       -> lista collections top-level
      ?path=partes_pesca           -> lista docs de la coleccion
      ?path=partes_pesca/UID       -> muestra doc + sus subcollections
      ?path=partes_pesca/UID/partes/parte_xxx -> doc final
    """
    from flask import request, render_template
    from services import firebase_service as fb
    import json

    path = (request.args.get("path") or "").strip().strip("/")
    try:
        db = fb.get_db(current_app.config["FIREBASE_CRED_PATH"])
    except Exception as e:
        flash("Firebase no conectado: " + str(e), "danger")
        return redirect(url_for("admin.users_list"))

    parts = [p for p in path.split("/") if p] if path else []

    crumbs = []
    accum = ""
    for p in parts:
        accum = (accum + "/" + p).lstrip("/")
        crumbs.append({"label": p, "path": accum})

    view = {
        "path": path,
        "crumbs": crumbs,
        "collections": [],
        "documents": [],
        "doc_data": None,
        "doc_json": None,
        "subcollections": [],
        "is_collection_path": len(parts) % 2 == 1,
        "is_doc_path": len(parts) > 0 and len(parts) % 2 == 0,
    }

    try:
        if not parts:
            # Top-level collections
            for c in db.collections():
                view["collections"].append(c.id)
            view["collections"].sort()
        elif len(parts) % 2 == 1:
            # Path apunta a una coleccion: lista sus docs
            ref = db
            for i, segment in enumerate(parts):
                if i % 2 == 0:
                    ref = ref.collection(segment)
                else:
                    ref = ref.document(segment)
            # Tomamos hasta 100 docs (incluye phantoms)
            for d in list(ref.list_documents())[:100]:
                view["documents"].append(d.id)
        else:
            # Path apunta a un doc
            ref = db
            for i, segment in enumerate(parts):
                if i % 2 == 0:
                    ref = ref.collection(segment)
                else:
                    ref = ref.document(segment)
            snap = ref.get()
            data = snap.to_dict() if snap.exists else None
            view["doc_data"] = data
            try:
                view["doc_json"] = json.dumps(
                    data, indent=2, ensure_ascii=False, default=str
                )
            except Exception:
                view["doc_json"] = repr(data)
            for c in ref.collections():
                view["subcollections"].append(c.id)
    except Exception as e:
        flash("Error leyendo: " + str(e), "danger")

    return render_template("admin/inspect.html", view=view)
