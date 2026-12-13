"""
Servicio de lectura desde la base de datos local (PostgreSQL/SQLite).

Devuelve la misma estructura de diccionario que firebase_service.get_all_data()
para que dashboard.py no necesite saber de donde vienen los datos.

Estructura retornada:
  {
    "partes":           pd.DataFrame,
    "encuestas":        pd.DataFrame,
    "especies_detalle": pd.DataFrame,
    "especies_resumen": pd.DataFrame,
    "achievements":     pd.DataFrame,
    "users":            pd.DataFrame,
    "fetched_at":       datetime,
  }
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd


# ---------------------------------------------------------------------------
# API publica
# ---------------------------------------------------------------------------

def has_local_data() -> bool:
    """True si hay al menos un parte activo (no borrado) en la DB local."""
    from models import PartePescaDB
    return PartePescaDB.query.filter_by(is_deleted=False).limit(1).first() is not None


def get_all_data_local() -> dict:
    """Lee desde la DB local y devuelve la misma estructura que firebase_service."""
    from models import FirebaseUserDB, PartePescaDB
    from services.firebase_service import pivot_especies

    # ---- Partes (excluye soft-deleted) ----
    partes_rows = PartePescaDB.query.filter_by(is_deleted=False).all()
    results_partes = [_parte_to_dict(p) for p in partes_rows]
    partes_df = _rows_to_df(results_partes) if results_partes else pd.DataFrame()

    # ---- Usuarios ----
    user_rows = FirebaseUserDB.query.all()
    users_df = _users_to_df(user_rows) if user_rows else pd.DataFrame()

    # ---- Enriquecer partes: rellenar user_displayName vacio desde la tabla de usuarios ----
    # Pasa cuando el parte en Firebase no tenia displayName pero el usuario si existe en la DB.
    if not partes_df.empty and not users_df.empty:
        # Mapa userId -> displayName desde la tabla de usuarios
        uid_to_name = (
            users_df[users_df["displayName"].astype(str).str.strip() != ""]
            .set_index("userId")["displayName"]
            .to_dict()
        )
        def _fill_name(row):
            name = str(row.get("user_displayName") or "").strip()
            if not name and row.get("userId"):
                name = uid_to_name.get(str(row["userId"]), "")
            return name or row.get("userId", "")
        partes_df["user_displayName"] = partes_df.apply(_fill_name, axis=1)

    # ---- Encuestas (reconstruidas desde encuesta_json) ----
    encuestas_df = _encuestas_to_df(user_rows)

    # ---- Pivot de especies ----
    especies_detalle, especies_resumen = pivot_especies(results_partes)

    return {
        "partes": partes_df,
        "encuestas": encuestas_df,
        "especies_detalle": especies_detalle,
        "especies_resumen": especies_resumen,
        "achievements": pd.DataFrame(),
        "users": users_df,
        "fetched_at": datetime.now(),
    }


# ---------------------------------------------------------------------------
# Helpers de conversion
# ---------------------------------------------------------------------------

def _parse_json_field(value, default=None):
    """
    Garantiza que el valor de una columna JSON sea el tipo Python correcto.

    Casos que maneja:
    - None                    -> default
    - list / dict             -> devuelve tal cual (caso normal post-fix)
    - string JSON simple      -> json.loads() -> lista/dict
    - string doblemente cod.  -> json.loads() dos veces (registros viejos guardados
                                 con _json.dumps() antes del fix de doble codificacion)
    """
    import json as _json
    if value is None:
        return default if default is not None else None
    if isinstance(value, (list, dict)):
        return value
    if isinstance(value, str):
        try:
            parsed = _json.loads(value)
            # Si sigue siendo string, estaba doblemente codificado
            if isinstance(parsed, str):
                try:
                    return _json.loads(parsed)
                except Exception:
                    return default if default is not None else []
            return parsed
        except Exception:
            return default if default is not None else []
    return value


def _parte_to_dict(p) -> dict:
    """
    Convierte un objeto PartePescaDB en el mismo dict que produce
    firebase_service._parse_parte_row(), incluyendo las columnas pez_N_*.
    """
    row = {
        "id": p.id,
        "userId": p.user_id or "",
        "fecha": p.fecha,
        "horaInicio": p.hora_inicio,
        "horaFin": p.hora_fin,
        "duracionHoras": p.duracion_horas or 0,
        "cantidadTotal": p.cantidad_total or 0,
        "cantidadDevuelta": p.cantidad_devuelta or 0,
        "tipo": p.tipo or "",
        "modalidad": p.modalidad or "",
        "canas": p.canas,
        "observaciones": p.observaciones or "",
        "ubicacion_nombre": p.ubicacion_nombre or "",
        "ubicacion_zona": p.ubicacion_zona or "",
        "ubicacion_latitud": p.ubicacion_latitud or "",
        "ubicacion_longitud": p.ubicacion_longitud or "",
        "user_email": p.user_email or "",
        "user_displayName": p.user_display_name or "",
        "total_peces": p.total_peces or 0,
        "device_modelo": p.device_modelo or "",
        "device_marca": p.device_marca or "",
        "device_android": p.device_android or "",
        "device_app": p.device_app or "",
        "fotos": _parse_json_field(p.fotos, default=[]),
        "estado": p.estado or "",
        "synced_at": p.synced_at,
    }

    # Expandir capturas JSON -> columnas pez_N_*
    capturas = _parse_json_field(p.capturas, default=[])
    for i, cap in enumerate(capturas, start=1):
        if not isinstance(cap, dict):
            continue
        prefix = "pez_" + str(i) + "_"
        row[prefix + "especie"]   = cap.get("especie", "")
        row[prefix + "cantidad"]  = cap.get("cantidad", 0)
        row[prefix + "retenidos"] = cap.get("retenidos", 0)
        row[prefix + "devueltos"] = cap.get("devueltos", 0)
        row[prefix + "peso"]      = cap.get("peso", "")

    return row


def _rows_to_df(rows: list) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    for col in [
        "ubicacion_latitud", "ubicacion_longitud", "ubicacion_nombre",
        "ubicacion_zona", "user_email", "user_displayName",
        "modalidad", "device_modelo", "device_marca", "device_android", "device_app",
    ]:
        if col in df.columns:
            df[col] = df[col].fillna("")
    # fotos es una lista — no usar fillna("") porque pandas la convierte a string
    if "fotos" in df.columns:
        df["fotos"] = df["fotos"].apply(lambda v: v if isinstance(v, list) else [])
    for col in ["cantidadTotal", "cantidadDevuelta", "total_peces", "duracionHoras"]:
        if col in df.columns:
            df[col] = df[col].fillna(0)
    return df


def _encuestas_to_df(rows: list) -> pd.DataFrame:
    """Reconstruye el DataFrame de encuestas desde el campo encuesta_json de cada usuario."""
    import re
    data = []
    for u in rows:
        if not u.encuesta_completa or not u.encuesta_json:
            continue
        row = {"user_id": u.user_id}
        row.update(u.encuesta_json)
        data.append(row)
    if not data:
        return pd.DataFrame()
    df = pd.DataFrame(data)
    # Columnas no-pregunta primero (alpha), luego pregunta_N en orden numerico
    def _col_key(c):
        m = re.match(r"pregunta_(\d+)$", c)
        return (1, int(m.group(1))) if m else (0, c)
    return df[sorted(df.columns, key=_col_key)]



def _users_to_df(rows: list) -> pd.DataFrame:
    data = []
    for u in rows:
        entry = {
            'userId':           u.user_id,
            'displayName':      u.display_name or '',
            'email':            u.email or '',
            'photoUrl':         u.photo_url or '',
            'bio':              u.bio or '',
            'location':         u.location_info or '',
            'encuestaCompleta': bool(u.encuesta_completa),
            'createdAt':        u.created_at,
            'lastLogin':        u.last_login,
        }
        data.append(entry)
    return pd.DataFrame(data) if data else pd.DataFrame()
