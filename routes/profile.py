"""Blueprint social: Mi Perfil, Perfil publico, Comunidad."""
from __future__ import annotations

from flask import (
    Blueprint, abort, current_app, flash, jsonify, redirect,
    render_template, request, url_for,
)
from flask_login import current_user, login_required

from extensions import db
from models import User
from services import firebase_service as fb
from services import storage_service
from services import user_profile_service as ups

profile_bp = Blueprint("profile", __name__)


def _load():
    return fb.get_all_data(
        cred_path=current_app.config["FIREBASE_CRED_PATH"],
        cache_seconds=current_app.config.get("FIRESTORE_CACHE_SECONDS", 1800),
    )


def _safe_load():
    try:
        return _load(), None
    except Exception as e:
        current_app.logger.exception("Error cargando datos para perfil")
        return None, str(e)


# ---------------------------------------------------------------------------
# Mi Perfil
# ---------------------------------------------------------------------------
@profile_bp.route("/mi-perfil")
@login_required
def me():
    data, err = _safe_load()
    if err:
        flash("No se pudieron cargar los datos: " + err, "danger")
        return render_template(
            "perfil.html", info={}, stats={}, partes=[], logros=[],
            es_propio=True, err=err
        )

    partes_user, info = ups.resolve_user_partes(
        data["partes"],
        firebase_uid=current_user.firebase_uid,
        email=current_user.email,
    )

    # Si encontramos partes y el usuario web no tenia firebase_uid, guardalo
    if (
        info.get("userId")
        and not current_user.firebase_uid
        and current_user.email
    ):
        try:
            user_db = db.session.get(User, current_user.id)
            user_db.firebase_uid = info["userId"]
            if not user_db.display_name and info.get("displayName"):
                user_db.display_name = info["displayName"]
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            current_app.logger.warning("No pude guardar firebase_uid: %s", e)

    stats = ups.compute_stats(partes_user)
    partes = ups.recent_partes(partes_user, limit=20)
    logros = ups.achievements_for_user(data.get("achievements"), info.get("userId"))

    return render_template(
        "perfil.html",
        info=info,
        stats=stats,
        partes=partes,
        logros=logros,
        es_propio=True,
        err=None,
    )


# ---------------------------------------------------------------------------
# Perfil publico de cualquier pescador
# ---------------------------------------------------------------------------
@profile_bp.route("/usuario/<uid>")
@login_required
def user_public(uid: str):
    data, err = _safe_load()
    if err:
        flash("No se pudieron cargar los datos: " + err, "danger")
        return redirect(url_for("profile.community"))

    partes_user, info = ups.resolve_user_partes(data["partes"], firebase_uid=uid)

    # Enriquecer con la coleccion `perfil` si existe
    users_df = data.get("users")
    if users_df is not None and not users_df.empty and "userId" in users_df.columns:
        match = users_df[users_df["userId"].astype(str) == str(uid)]
        if not match.empty:
            r = match.iloc[0]
            info["displayName"] = info.get("displayName") or r.get("displayName") or ""
            info["email"] = info.get("email") or r.get("email") or ""
            info["userId"] = uid
            info["photoUrl"] = r.get("photoUrl", "") or ""
            info["bio"] = r.get("bio", "") or ""
            info["location"] = r.get("location", "") or ""

    if partes_user.empty and not (info.get("displayName") or info.get("email")):
        flash("No se encontraron datos para ese usuario.", "warning")
        return redirect(url_for("profile.community"))

    stats = ups.compute_stats(partes_user)
    partes = ups.recent_partes(partes_user, limit=20)
    logros = ups.achievements_for_user(data.get("achievements"), info.get("userId"))

    es_propio = (current_user.firebase_uid == uid) or (
        info.get("email")
        and current_user.email
        and info["email"].lower() == current_user.email.lower()
    )

    return render_template(
        "perfil.html",
        info=info,
        stats=stats,
        partes=partes,
        logros=logros,
        es_propio=bool(es_propio),
        err=None,
    )


# ---------------------------------------------------------------------------
# Comunidad
# ---------------------------------------------------------------------------
@profile_bp.route("/comunidad")
@login_required
def community():
    data, err = _safe_load()
    pescadores = []
    if not err and data is not None:
        pescadores = ups.community_list(data["partes"], data.get("users"))
    return render_template("comunidad.html", pescadores=pescadores, err=err)


# ---------------------------------------------------------------------------
# Proxy de imagenes de logros (Firebase Storage)
# ---------------------------------------------------------------------------
@profile_bp.route("/img/achievement/<ach_id>")
@login_required
def achievement_image(ach_id: str):
    """Sirve la imagen del logro desde Firebase Storage con cache en memoria."""
    from flask import Response, send_file
    import io

    try:
        fb.get_db(current_app.config["FIREBASE_CRED_PATH"])
    except Exception as e:
        current_app.logger.warning("Firebase no inicializado para imagen: %s", e)
        return Response("", status=503)

    gs_url = request.args.get("gs") or None
    res = storage_service.get_achievement_image(ach_id, gs_url=gs_url)
    if res is None:
        return Response("", status=404)
    content_type, data = res
    return send_file(io.BytesIO(data), mimetype=content_type, max_age=3600)


# ---------------------------------------------------------------------------
# API JSON para charts del perfil (top especies / por mes)
# ---------------------------------------------------------------------------
@profile_bp.route("/api/perfil/<uid>/charts")
@login_required
def api_user_charts(uid: str):
    data, err = _safe_load()
    if err:
        return jsonify({"error": err}), 500
    partes_user, _info = ups.resolve_user_partes(data["partes"], firebase_uid=uid)
    if partes_user.empty:
        return jsonify({"top_especies": [], "por_mes": [], "por_dia_semana": []})
    stats = ups.compute_stats(partes_user)
    return jsonify({
        "top_especies": stats["top_especies"],
        "por_mes": stats["por_mes"],
        "por_dia_semana": stats["por_dia_semana"],
    })

# ---------------------------------------------------------------------------
# Diagnostico: ver que esta cacheado y como matchea con el usuario actual
# ---------------------------------------------------------------------------
@profile_bp.route("/diagnostico")
@login_required
def diagnostico():
    from datetime import datetime as _dt
    import pandas as _pd

    # Fuerza un refresh si llega ?refresh=1
    if request.args.get("refresh"):
        fb.invalidate_cache()
        flash("Cache invalidado. Datos refrescados desde Firestore.", "success")
        return redirect(url_for("profile.diagnostico"))

    try:
        data = _load()
        load_err = None
    except Exception as e:
        data = None
        load_err = str(e)

    diag = {
        "user": {
            "id": current_user.id,
            "username": current_user.username,
            "email": current_user.email,
            "is_admin": current_user.is_admin,
            "firebase_uid": current_user.firebase_uid or "(no linkeado)",
        },
        "cache": {},
        "match": {},
        "latest_partes": [],
        "all_userIds": [],
        "load_err": load_err,
    }

    if data is not None:
        # Estado del cache
        fetched_at = data.get("fetched_at")
        if fetched_at:
            age = (_dt.now() - fetched_at).total_seconds()
            diag["cache"] = {
                "fetched_at": fetched_at.strftime("%Y-%m-%d %H:%M:%S"),
                "age_seconds": round(age, 1),
                "ttl_seconds": current_app.config.get("FIRESTORE_CACHE_SECONDS", 120),
            }

        partes = data.get("partes")
        diag["global_partes"] = int(len(partes)) if partes is not None else 0

        if partes is not None and not partes.empty:
            # Listar todos los userIds presentes en partes
            uids = partes["userId"].dropna().astype(str).unique().tolist()
            diag["all_userIds"] = sorted(uids)

            # Matchear con el usuario actual
            match_by_uid = 0
            match_by_email = 0
            if current_user.firebase_uid:
                match_by_uid = int(
                    (partes["userId"].astype(str) == str(current_user.firebase_uid)).sum()
                )
            if current_user.email and "user_email" in partes.columns:
                em = current_user.email.lower().strip()
                match_by_email = int(
                    (partes["user_email"].astype(str).str.lower().str.strip() == em).sum()
                )
            diag["match"] = {
                "by_firebase_uid": match_by_uid,
                "by_email": match_by_email,
            }

            # Ultimos 10 partes ordenados por fecha desc (globales)
            tmp = partes.copy()
            if "fecha" in tmp.columns:
                tmp["_f"] = _pd.to_datetime(tmp["fecha"], errors="coerce")
                tmp = tmp.sort_values("_f", ascending=False, na_position="last")
            for _, r in tmp.head(10).iterrows():
                diag["latest_partes"].append({
                    "id": r.get("id", ""),
                    "userId": r.get("userId", ""),
                    "email": r.get("user_email", ""),
                    "fecha": str(r.get("fecha", "") or ""),
                    "ubicacion": r.get("ubicacion_nombre", "") or "",
                    "cantidad": r.get("cantidadTotal", 0) or 0,
                })

            # Logros: cuantos hay en total y cuantos matchean a este usuario
            achievements_df = data.get("achievements")
            diag["achievements_total"] = (
                int(len(achievements_df)) if achievements_df is not None else 0
            )
            diag["my_achievements"] = []
            diag["achievements_by_user"] = []
            if achievements_df is not None and not achievements_df.empty and "userId" in achievements_df.columns:
                # Conteo por usuario (top 20)
                grp = achievements_df.groupby("userId").size().sort_values(ascending=False).head(20)
                diag["achievements_by_user"] = [
                    {"userId": uid, "count": int(n)} for uid, n in grp.items()
                ]
                # Mis logros (por uid o email)
                target_uid = (current_user.firebase_uid or "").strip()
                if target_uid:
                    mine = achievements_df[achievements_df["userId"].astype(str) == target_uid]
                    for _, r in mine.iterrows():
                        diag["my_achievements"].append({
                            "achievement_id": r.get("achievement_id", ""),
                            "title": r.get("title", ""),
                            "unlockedAt": str(r.get("unlockedAt", "") or ""),
                        })

            # Tus partes (todos los que matchean tu UID o email)
            diag["my_partes"] = []
            target_uid = (current_user.firebase_uid or "").strip()
            target_email = (current_user.email or "").lower().strip()
            mask = _pd.Series(False, index=partes.index)
            if target_uid:
                mask = mask | (partes["userId"].astype(str) == target_uid)
            if target_email and "user_email" in partes.columns:
                mask = mask | (
                    partes["user_email"].astype(str).str.lower().str.strip() == target_email
                )
            mine = partes[mask].copy()
            for _, r in mine.iterrows():
                diag["my_partes"].append({
                    "id": r.get("id", ""),
                    "userId": r.get("userId", ""),
                    "fecha": str(r.get("fecha", "") or ""),
                    "ubicacion": r.get("ubicacion_nombre", "") or "",
                    "cantidad": r.get("cantidadTotal", 0) or 0,
                    "total_peces": r.get("total_peces", 0) or 0,
                    "estado": r.get("estado", "") or "",
                    "tipo": r.get("tipo", "") or "",
                })

    return render_template("diagnostico.html", diag=diag)

