"""Helpers compartidos: decoradores de autorizacion."""
from functools import wraps

from flask import abort, flash, redirect, url_for
from flask_login import current_user


def admin_required(f):
    """Solo permite ejecutar la vista si current_user es admin."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for("auth.login"))
        if not getattr(current_user, "is_admin", False):
            flash("Esta seccion es solo para administradores.", "warning")
            return redirect(url_for("profile.me"))
        return f(*args, **kwargs)
    return wrapper
