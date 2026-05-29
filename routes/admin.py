"""Panel de administracion: gestion de usuarios web."""
from __future__ import annotations

from flask import (
    Blueprint, current_app, flash, redirect, render_template, request, url_for,
)
from flask_login import current_user

from extensions import db
from models import User
from utils import admin_required

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/usuarios")
@admin_required
def users_list():
    users = User.query.order_by(User.created_at.desc()).all()
    return render_template("admin/usuarios.html", users=users)


@admin_bp.route("/usuarios/<int:user_id>/toggle-admin", methods=["POST"])
@admin_required
def toggle_admin(user_id: int):
    user = db.session.get(User, user_id)
    if not user:
        flash("Usuario no encontrado.", "danger")
        return redirect(url_for("admin.users_list"))
    if user.id == current_user.id:
        flash("No podes cambiar tu propio rol.", "warning")
        return redirect(url_for("admin.users_list"))
    user.is_admin = not user.is_admin
    db.session.commit()
    estado = "admin" if user.is_admin else "usuario"
    flash(f"{user.username} ahora es {estado}.", "success")
    return redirect(url_for("admin.users_list"))


@admin_bp.route("/usuarios/<int:user_id>/edit", methods=["POST"])
@admin_required
def edit_user(user_id: int):
    user = db.session.get(User, user_id)
    if not user:
        flash("Usuario no encontrado.", "danger")
        return redirect(url_for("admin.users_list"))
    user.firebase_uid = (request.form.get("firebase_uid") or "").strip() or None
    user.display_name = (request.form.get("display_name") or "").strip() or None
    db.session.commit()
    flash(f"Cuenta de {user.username} actualizada.", "success")
    return redirect(url_for("admin.users_list"))


@admin_bp.route("/usuarios/<int:user_id>/reset-password", methods=["POST"])
@admin_required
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
@admin_required
def delete_user(user_id: int):
    user = db.session.get(User, user_id)
    if not user:
        flash("Usuario no encontrado.", "danger")
        return redirect(url_for("admin.users_list"))
    if user.id == current_user.id:
        flash("No podes borrar tu propia cuenta.", "warning")
        return redirect(url_for("admin.users_list"))
    if user.is_admin:
        admins = User.query.filter_by(is_admin=True).count()
        if admins <= 1:
            flash("No podes borrar al unico admin que queda.", "warning")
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
@admin_required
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
