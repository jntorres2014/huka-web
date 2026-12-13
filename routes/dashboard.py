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
from services import db_service
from services import sync_service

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
    """Lee SIEMPRE desde la DB local. Firebase solo alimenta la DB via sync_service."""
    return db_service.get_all_data_local()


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
        return redirect(url_for("dashboard.index"))
    return redirect(url_for("auth.login"))


@dashboard_bp.route("/dashboard")
@login_required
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
    total_devueltos = (
        int(pd.to_numeric(partes["cantidadDevuelta"], errors="coerce").fillna(0).sum())
        if not partes.empty and "cantidadDevuelta" in partes.columns
        else 0
    )
    usuarios_activos = (
        partes["userId"].nunique() if not partes.empty and "userId" in partes.columns else 0
    )
    especies_distintas = len(resumen) if not resumen.empty else 0

    # Total usuarios registrados en la app (colección users en Firebase, synced local)
    from models import FirebaseUserDB
    total_usuarios_app = FirebaseUserDB.query.count()

    kpis = {
        "total_partes": total_partes,
        "total_capturas": total_capturas,
        "total_devueltos": total_devueltos,
        "usuarios_activos": usuarios_activos,
        "especies_distintas": especies_distintas,
        "total_usuarios_app": total_usuarios_app,
        "fetched_at": data["fetched_at"].strftime("%Y-%m-%d %H:%M:%S"),
    }

    top_especies = (
        resumen.head(10).to_dict(orient="records") if not resumen.empty else []
    )

    return render_template(
        "dashboard.html", kpis=kpis, top_especies=top_especies, err=None
    )


@dashboard_bp.route("/partes")
@login_required
def partes():
    return render_template("partes.html")


@dashboard_bp.route("/especies")
@login_required
def especies():
    return render_template("especies.html")


@dashboard_bp.route("/encuestas")
@login_required
def encuestas():
    return render_template("encuestas.html")


def _all_partes(data):
    """DataFrame con todas las partes (vacío si no hay datos)."""
    if data is None:
        return pd.DataFrame()
    return data["partes"]


@dashboard_bp.route("/mapa")
@login_required
def mapa():
    """
    Pagina contenedora del mapa (iframe -> /mapa/folium).
    Muestra todas las partes.
    Soporta filtros: ?especie=X&desde=YYYY-MM-DD&hasta=YYYY-MM-DD
    """
    data, err = _safe_load_data()
    stats = {"total": 0, "con_coords": 0, "zonas": 0, "porcentaje": 0.0}
    especies_disponibles: list = []
    modalidades_disponibles: list = []
    especie_filter = [
        e.strip() for e in request.args.getlist("especie") if e and e.strip()
    ]
    modalidad_filter = [
        m.strip() for m in request.args.getlist("modalidad") if m and m.strip()
    ]
    desde = (request.args.get("desde") or "").strip()
    hasta = (request.args.get("hasta") or "").strip()

    if not err and data is not None:
        partes_all = _all_partes(data)
        partes = maps.filter_by_date(partes_all, fecha_desde=desde or None,
                                     fecha_hasta=hasta or None)
        modalidades_disponibles = maps.modalidades_in_data(partes_all)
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
        especies_disponibles = maps.species_in_data(partes, only_with_coords=False)

    return render_template(
        "mapa.html",
        stats=stats,
        err=err,
        especies=especies_disponibles,
        especie_filter=especie_filter,
        modalidades=modalidades_disponibles,
        modalidad_filter=modalidad_filter,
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
    partes = _all_partes(data)
    desde = (request.args.get("desde") or "").strip() or None
    hasta = (request.args.get("hasta") or "").strip() or None
    if desde or hasta:
        partes = maps.filter_by_date(partes, fecha_desde=desde, fecha_hasta=hasta)
    especies_list = [
        e.strip() for e in request.args.getlist("especie") if e and e.strip()
    ]
    modalidad_list = [
        m.strip() for m in request.args.getlist("modalidad") if m and m.strip()
    ]
    html_map = maps.render_map_html(
        partes,
        especie_filter=especies_list or None,
        modalidad_filter=modalidad_list or None,
    )
    return Response(html_map, mimetype="text/html")


# ---------------------------------------------------------------------------
# APIs JSON
# ---------------------------------------------------------------------------
@dashboard_bp.route("/api/refresh", methods=["POST"])
@login_required
def api_refresh():
    """Dispara una sincronización Firebase → DB local en background."""
    result = sync_service.trigger_sync(triggered_by="manual")
    return jsonify(result)


@dashboard_bp.route("/api/sync/status")
@login_required
def api_sync_status():
    """Devuelve el estado de la última sincronización."""
    return jsonify(sync_service.get_last_status())


@dashboard_bp.route("/api/restore-partes", methods=["POST"])
@login_required
def api_restore_partes():
    """Restaura todos los partes soft-deleted (emergencia)."""
    from models import PartePescaDB
    from extensions import db
    count = (
        db.session.query(PartePescaDB)
        .filter(PartePescaDB.is_deleted == True)
        .update({"is_deleted": False, "deleted_at": None})
    )
    db.session.commit()
    return jsonify({"ok": True, "restored": count})


@dashboard_bp.route("/api/partes")
@login_required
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


@dashboard_bp.route("/api/actividad-reciente")
@login_required
def api_actividad_reciente():
    """
    Devuelve dos listas de 15 partes cada una:
    - por_sync:  ordenados por synced_at desc (ultimos cargados a la app)
    - por_fecha: ordenados por fecha de pesca desc (salidas mas recientes)
    """
    data, err = _safe_load_data()
    if err:
        return jsonify({"error": err}), 500
    df = data["partes"]
    if df is None or df.empty:
        return jsonify({"por_sync": [], "por_fecha": []})

    def _to_rows(sorted_df):
        rows = []
        for _, row in sorted_df.iterrows():
            rows.append({
                "fecha":     str(row.get("fecha") or ""),
                "synced_at": str(row.get("synced_at") or ""),
                "usuario":   str(row.get("user_displayName") or row.get("userId") or ""),
                "ubicacion": str(row.get("ubicacion_nombre") or ""),
                "zona":      str(row.get("ubicacion_zona") or ""),
                "capturas":  int(pd.to_numeric(row.get("cantidadTotal", 0), errors="coerce") or 0),
                "tipo":      str(row.get("tipo") or ""),
                "modalidad": str(row.get("modalidad") or ""),
            })
        return rows

    df = df.copy()

    # Por fecha de sincronización
    if "synced_at" in df.columns:
        df["_sync_dt"] = pd.to_datetime(df["synced_at"], errors="coerce")
        por_sync = _to_rows(df.sort_values("_sync_dt", ascending=False).head(15))
    else:
        por_sync = []

    # Por fecha de pesca
    df["_fecha_dt"] = pd.to_datetime(df["fecha"], errors="coerce")
    por_fecha = _to_rows(df.sort_values("_fecha_dt", ascending=False).head(15))

    return jsonify({"por_sync": por_sync, "por_fecha": por_fecha})


@dashboard_bp.route("/api/especies")
@login_required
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
@login_required
def api_encuestas():
    from services.encuesta_labels import col_label
    import re

    data, err = _safe_load_data()
    if err:
        return jsonify({"error": err}), 500

    df = data["encuestas"]
    if not df.empty:
        # Ordenar columnas: no-pregunta primero (alpha), luego pregunta_N numerico
        def _col_sort_key(c):
            m = re.match(r"pregunta_(\d+)$", c)
            return (1, int(m.group(1))) if m else (0, c)
        df = df[sorted(df.columns, key=_col_sort_key)]

        # Formatear fecha_encuesta como DD/MM/YYYY
        if "fecha_encuesta" in df.columns:
            def _fmt_fecha(v):
                if not v:
                    return ""
                s = str(v)[:10]
                if len(s) == 10 and s[4] == "-":
                    return s[8:10] + "/" + s[5:7] + "/" + s[0:4]
                return s
            df = df.copy()
            df["fecha_encuesta"] = df["fecha_encuesta"].apply(_fmt_fecha)

        # Renombrar columnas pregunta_N -> texto real
        df = df.rename(columns={c: col_label(c) for c in df.columns})

    return jsonify({"rows": _df_to_records(df)})


@dashboard_bp.route("/api/charts")
@login_required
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
@login_required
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
        f"huka_export_" + ts + ".xlsx",
    )


@dashboard_bp.route("/export/<dataset>.<fmt>")
@login_required
def export_one(dataset, fmt):
    if fmt not in ("xlsx", "csv"):
        return "Formato no soportado", 400
    mapping = {
        "partes": "partes",
        "encuestas": "encuestas",
        "especies_detalle": "especies_detalle",
        "especies_resumen": "especies_resumen",
    }
    key = mapping.get(dataset)
    if not key:
        return "Dataset no encontrado", 404

    data, err = _safe_load_data()
    if err:
        return jsonify({"error": err}), 500

    df = data.get(key, pd.DataFrame())
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = dataset + "_" + ts

    if fmt == "csv":
        buf = io.StringIO()
        df.to_csv(buf, index=False)
        buf.seek(0)
        return Response(
            buf.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=" + fname + ".csv"},
        )
    else:
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name=dataset[:31])
        buf.seek(0)
        return Response(
            buf.getvalue(),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": "attachment; filename=" + fname + ".xlsx"},
        )
