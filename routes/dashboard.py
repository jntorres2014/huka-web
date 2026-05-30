"""Blueprint del dashboard: vistas HTML + APIs JSON + exportaciones."""
from __future__ import annotations

import io
import math
from datetime import datetime
from typing import Any, Dict

import pandas as pd
from flask import (
    Blueprint,
    Response,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from flask_login import current_user, login_required

from services import firebase_service as fb
from services import maps_service as maps
from services import user_profile_service as ups
from utils import admin_required

dashboard_bp = Blueprint("dashboard", __name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _df_to_records(df: pd.DataFrame) -> list[dict]:
    """Convierte DataFrame a lista de dicts JSON-friendly."""
    if df is None or df.empty:
        return []
    out = df.copy()
    # Datetimes -> ISO strings
    for col in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[col]):
            out[col] = out[col].astype(str)
    # NaN -> None
    out = out.where(pd.notna(out), None)

    def clean(v: Any) -> Any:
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            return None
        return v

    return [{k: clean(v) for k, v in row.items()} for row in out.to_dict(orient="records")]


def _load_data():
    return fb.get_all_data(
        cred_path=current_app.config["FIREBASE_CRED_PATH"],
        cache_seconds=current_app.config.get("FIRESTORE_CACHE_SECONDS", 1800),
    )


def _safe_load_data():
    """Carga con manejo de error amistoso para vistas HTML."""
    try:
        return _load_data(), None
    except Exception as e:
        current_app.logger.exception("Error cargando datos de Firebase")
        return None, str(e)


# ---------------------------------------------------------------------------
# Vistas HTML
# ---------------------------------------------------------------------------
@dashboard_bp.route("/")
def root():
    if current_user.is_authenticated:
        if current_user.is_admin:
            return redirect(url_for("dashboard.index"))
        return redirect(url_for("profile.me"))
    return redirect(url_for("auth.login"))


@dashboard_bp.route("/dashboard")
@admin_required
def index():
    data, err = _safe_load_data()
    if err:
        flash(f"Error trayendo datos de Firebase: {err}", "danger")
        return render_template("dashboard.html", kpis={}, top_especies=[], err=err)

    partes = data["partes"]
    resumen = data["especies_resumen"]

    total_partes = len(partes)
    total_capturas = (
        int(pd.to_numeric(partes["cantidadTotal"], errors="coerce").fillna(0).sum())
        if not partes.empty and "cantidadTotal" in partes.columns
        else 0
    )
    usuarios_activos = (
        partes["userId"].nunique() if not partes.empty and "userId" in partes.columns else 0
    )
    especies_distintas = len(resumen) if not resumen.empty else 0

    kpis = {
        "total_partes": total_partes,
        "total_capturas": total_capturas,
        "usuarios_activos": usuarios_activos,
        "especies_distintas": especies_distintas,
        "fetched_at": data["fetched_at"].strftime("%Y-%m-%d %H:%M:%S"),
    }

    top_especies = (
        resumen.head(10).to_dict(orient="records") if not resumen.empty else []
    )

    return render_template(
        "dashboard.html", kpis=kpis, top_especies=top_especies, err=None
    )


@dashboard_bp.route("/partes")
@admin_required
def partes():
    return render_template("partes.html")


@dashboard_bp.route("/especies")
@admin_required
def especies():
    return render_template("especies.html")


@dashboard_bp.route("/encuestas")
@admin_required
def encuestas():
    return render_template("encuestas.html")


def _filtered_partes_for_user(data):
    """
    Devuelve el DataFrame de partes que el usuario actual puede ver.
    - Admin: todas.
    - Usuario comun: solo las suyas (resueltas por firebase_uid o email).
    """
    if data is None:
        return pd.DataFrame()
    all_partes = data["partes"]
    if current_user.is_admin:
        return all_partes
    user_partes, _info = ups.resolve_user_partes(
        all_partes,
        firebase_uid=current_user.firebase_uid,
        email=current_user.email,
    )
    return user_partes


@dashboard_bp.route("/mapa")
@login_required
def mapa():
    """
    Pagina contenedora del mapa (iframe -> /mapa/folium).
    Admin ve todas las partes; usuario comun ve solo las suyas.
    Soporta filtros: ?especie=X&desde=YYYY-MM-DD&hasta=YYYY-MM-DD
    """
    data, err = _safe_load_data()
    stats = {"total": 0, "con_coords": 0, "zonas": 0, "porcentaje": 0.0}
    especies_disponibles: list = []
    # ?especie=A&especie=B -> multi-select
    especie_filter = [
        e.strip() for e in request.args.getlist("especie") if e and e.strip()
    ]
    desde = (request.args.get("desde") or "").strip()
    hasta = (request.args.get("hasta") or "").strip()

    if not err and data is not None:
        partes_all = _filtered_partes_for_user(data)
        # Aplicar filtro de fechas para los KPIs y dropdown de especies
        partes = maps.filter_by_date(partes_all, fecha_desde=desde or None,
                                     fecha_hasta=hasta or None)
        stats["total"] = len(partes)
        if not partes.empty and "ubicacion_latitud" in partes.columns:
            mask = (
                (partes["ubicacion_latitud"].astype(str) != "")
                & (partes["ubicacion_longitud"].astype(str) != "")
                & partes["ubicacion_latitud"].notna()
                & partes["ubicacion_longitud"].notna()
            )
            stats["con_coords"] = int(mask.sum())
            if "ubicacion_zona" in partes.columns:
                stats["zonas"] = int(partes["ubicacion_zona"].nunique())
            if stats["total"]:
                stats["porcentaje"] = round(
                    100.0 * stats["con_coords"] / stats["total"], 1
                )
        # Dropdown muestra TODAS las especies del usuario (no solo con coords),
        # y se restringe al rango de fechas elegido.
        especies_disponibles = maps.species_in_data(partes, only_with_coords=False)

    return render_template(
        "mapa.html",
        stats=stats,
        err=err,
        especies=especies_disponibles,
        especie_filter=especie_filter,
        desde=desde,
        hasta=hasta,
    )


@dashboard_bp.route("/mapa/folium")
@login_required
def mapa_folium():
    """Devuelve el HTML del mapa Folium para incrustar en iframe."""
    data, err = _safe_load_data()
    if err:
        return Response(
            f"<pre>Error: {err}</pre>", mimetype="text/html", status=500
        )
    partes = _filtered_partes_for_user(data)
    desde = (request.args.get("desde") or "").strip() or None
    hasta = (request.args.get("hasta") or "").strip() or None
    if desde or hasta:
        partes = maps.filter_by_date(partes, fecha_desde=desde, fecha_hasta=hasta)
    especies_list = [
        e.strip() for e in request.args.getlist("especie") if e and e.strip()
    ]
    html = maps.render_map_html(partes, especie_filter=especies_list or None)
    return Response(html, mimetype="text/html")


# ---------------------------------------------------------------------------
# APIs JSON
# ---------------------------------------------------------------------------
@dashboard_bp.route("/api/refresh", methods=["POST"])
@login_required
def api_refresh():
    fb.invalidate_cache()
    return jsonify({"ok": True})


@dashboard_bp.route("/api/partes")
@admin_required
def api_partes():
    data, err = _safe_load_data()
    if err:
        return jsonify({"error": err}), 500
    df = data["partes"]
    return jsonify(
        {
            "rows": _df_to_records(df),
            "count": 0 if df is None else len(df),
            "fetched_at": data["fetched_at"].isoformat(),
        }
    )


@dashboard_bp.route("/api/especies")
@admin_required
def api_especies():
    data, err = _safe_load_data()
    if err:
        return jsonify({"error": err}), 500
    return jsonify(
        {
            "detalle": _df_to_records(data["especies_detalle"]),
            "resumen": _df_to_records(data["especies_resumen"]),
        }
    )


@dashboard_bp.route("/api/encuestas")
@admin_required
def api_encuestas():
    data, err = _safe_load_data()
    if err:
        return jsonify({"error": err}), 500
    return jsonify({"rows": _df_to_records(data["encuestas"])})


@dashboard_bp.route("/api/charts")
@admin_required
def api_charts():
    """Datos pre-agregados para los gráficos del dashboard."""
    data, err = _safe_load_data()
    if err:
        return jsonify({"error": err}), 500

    partes: pd.DataFrame = data["partes"]
    resumen: pd.DataFrame = data["especies_resumen"]

    # Top 10 especies
    top_especies = []
    if not resumen.empty:
        top = resumen.head(10)
        top_especies = [
            {"especie": r["Especie"], "total": int(r["Total Capturas"])}
            for _, r in top.iterrows()
        ]

    # Capturas por mes
    por_mes = []
    if not partes.empty and "fecha" in partes.columns:
        tmp = partes.copy()
        tmp["fecha_p"] = pd.to_datetime(tmp["fecha"], errors="coerce")
        tmp = tmp.dropna(subset=["fecha_p"])
        if not tmp.empty:
            tmp["mes"] = tmp["fecha_p"].dt.strftime("%Y-%m")
            grp = tmp.groupby("mes").size().reset_index(name="partes")
            por_mes = grp.to_dict(orient="records")

    # Partes por zona
    por_zona = []
    if not partes.empty and "ubicacion_zona" in partes.columns:
        grp = (
            partes[partes["ubicacion_zona"].astype(str) != ""]
            .groupby("ubicacion_zona")
            .size()
            .reset_index(name="partes")
            .sort_values("partes", ascending=False)
            .head(10)
        )
        por_zona = grp.rename(columns={"ubicacion_zona": "zona"}).to_dict(
            orient="records"
        )

    # Día de la semana
    por_dia = []
    if not partes.empty and "fecha" in partes.columns:
        tmp = partes.copy()
        tmp["fecha_p"] = pd.to_datetime(tmp["fecha"], errors="coerce")
        tmp = tmp.dropna(subset=["fecha_p"])
        if not tmp.empty:
            dias_es = {
                "Monday": "Lunes",
                "Tuesday": "Martes",
                "Wednesday": "Miércoles",
                "Thursday": "Jueves",
                "Friday": "Viernes",
                "Saturday": "Sábado",
                "Sunday": "Domingo",
            }
            tmp["dia"] = tmp["fecha_p"].dt.day_name().map(dias_es)
            orden = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
            grp = tmp.groupby("dia").size().reindex(orden, fill_value=0)
            por_dia = [{"dia": d, "partes": int(grp[d])} for d in orden]

    return jsonify(
        {
            "top_especies": top_especies,
            "por_mes": por_mes,
            "por_zona": por_zona,
            "por_dia": por_dia,
            "fetched_at": data["fetched_at"].isoformat(),
        }
    )


# ---------------------------------------------------------------------------
# Exportaciones
# ---------------------------------------------------------------------------
def _send_excel(data_dict, filename):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for sheet, df in data_dict.items():
            cleaned = fb._sanitize_for_excel(df)
            cleaned.to_excel(writer, sheet_name=sheet[:31], index=False)
    buffer.seek(0)
    return send_file(
        buffer,
        as_attachment=True,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _send_csv(df, filename):
    cleaned = fb._sanitize_for_excel(df)
    csv_bytes = cleaned.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")
    return Response(
        csv_bytes,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@dashboard_bp.route("/export/all.xlsx")
@admin_required
def export_all_xlsx():
    data, err = _safe_load_data()
    if err:
        flash(f"No se pudo exportar: {err}", "danger")
        return redirect(url_for("dashboard.index"))
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return _send_excel(
        {
            "Partes": data["partes"],
            "Especies_Detalle": data["especies_detalle"],
            "Especies_Resumen": data["especies_resumen"],
            "Encuestas": data["encuestas"],
        },
        f"huka_export_{ts}.xlsx",
    )


@dashboard_bp.route("/export/<dataset>.<fmt>")
@admin_required
def export_one(dataset, fmt):
    if fmt not in ("xlsx", "csv"):
        return "Formato no soportado", 400
    mapping = {
        "partes": "partes",
        "especies": "especies_detalle",
        "resumen": "especies_resumen",
        "encuestas": "encuestas",
    }
    if dataset not in mapping:
        return "Dataset no soportado", 400
    data, err = _safe_load_data()
    if err:
        flash(f"No se pudo exportar: {err}", "danger")
        return redirect(url_for("dashboard.index"))
    df = data[mapping[dataset]]
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"huka_{dataset}_{ts}.{fmt}"
    if fmt == "xlsx":
        return _send_excel({dataset: df}, fname)
    return _send_csv(df, fname)
