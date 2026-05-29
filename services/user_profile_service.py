"""
Calcula stats por pescador, sirve para las paginas de Mi Perfil, Perfil
publico y Comunidad.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import pandas as pd

from services.firebase_service import normalize_especie


def parse_hours(val):
    """
    Convierte distintos formatos de duracion a horas (float):
      - 2.5 (numero)            -> 2.5
      - "2.5" o "2,5" (string)  -> 2.5
      - "2:30" o "02:30:00"     -> 2.5
      - "2h 30m" / "2 hs"       -> 2.5 / 2.0 (best effort)
    Devuelve 0.0 si no se pudo parsear.
    """
    if val is None:
        return 0.0
    if isinstance(val, bool):
        return 0.0
    if isinstance(val, (int, float)):
        try:
            if pd.isna(val):
                return 0.0
        except Exception:
            pass
        return float(val)
    s = str(val).strip()
    if not s:
        return 0.0
    if ":" in s:
        parts = s.split(":")
        try:
            h = int(parts[0])
            m = int(parts[1]) if len(parts) > 1 else 0
            sec = int(parts[2]) if len(parts) > 2 else 0
            return h + m / 60.0 + sec / 3600.0
        except (ValueError, IndexError):
            pass
    s2 = s.replace(",", ".").replace("h", "").replace("hs", "").replace("hr", "")
    s2 = s2.replace("m", "").strip()
    try:
        return float(s2.split()[0]) if s2 else 0.0
    except (ValueError, IndexError):
        return 0.0


def diff_horas(inicio, fin):
    """
    Calcula horas a partir de dos strings tipo HH:MM (o HH:MM:SS).
    Si fin < inicio asume que pasaron a la madrugada del dia siguiente.
    """
    h_ini = parse_hours(inicio)
    h_fin = parse_hours(fin)
    if h_ini <= 0 and h_fin <= 0:
        return 0.0
    delta = h_fin - h_ini
    if delta < 0:
        delta += 24
    return max(0.0, delta)


def gs_to_https(url):
    """
    Convierte gs://bucket/path a la URL publica de Firebase Storage.
    Si la URL no empieza con gs://, la devuelve sin tocar.
    """
    if not url or not isinstance(url, str):
        return url
    if not url.startswith("gs://"):
        return url
    rest = url[5:]  # quita gs://
    if "/" not in rest:
        return url
    bucket, path = rest.split("/", 1)
    from urllib.parse import quote
    encoded = quote(path, safe="")
    return f"https://firebasestorage.googleapis.com/v0/b/{bucket}/o/{encoded}?alt=media"


# ---------------------------------------------------------------------------
# Resolucion de identidad
# ---------------------------------------------------------------------------
def resolve_user_partes(partes_df, firebase_uid=None, email=None):
    """
    Devuelve un DataFrame con las partes del usuario identificado.
    - Primero busca por userId == firebase_uid (si se pasa).
    - Si no, busca por user_email == email.
    - Devuelve ademas el userId resuelto y datos del pescador (nombre, email).
    """
    if partes_df is None or partes_df.empty:
        return pd.DataFrame(), {"userId": None, "email": None, "displayName": None}

    df = pd.DataFrame()
    if firebase_uid:
        df = partes_df[partes_df["userId"].astype(str) == str(firebase_uid)]
    if df.empty and email:
        em = email.lower().strip()
        if "user_email" in partes_df.columns:
            df = partes_df[
                partes_df["user_email"].astype(str).str.lower().str.strip() == em
            ]

    info = {"userId": firebase_uid, "email": email, "displayName": None}
    if not df.empty:
        info["userId"] = df["userId"].iloc[0]
        info["email"] = (
            df["user_email"].iloc[0] if "user_email" in df.columns else email
        )
        info["displayName"] = (
            df["user_displayName"].iloc[0] if "user_displayName" in df.columns else None
        )
    return df, info


# ---------------------------------------------------------------------------
# Stats por usuario
# ---------------------------------------------------------------------------
def _peces_de_parte_row(row) -> List[Dict[str, Any]]:
    peces = []
    for i in range(1, 50):
        col = "pez_" + str(i) + "_especie"
        if col not in row.index:
            continue
        esp = row.get(col)
        if esp is None or pd.isna(esp) or str(esp).strip() == "":
            continue
        peces.append({
            "especie": normalize_especie(esp) or "Desconocida",
            "cantidad": row.get("pez_" + str(i) + "_cantidad", 0) or 0,
            "peso": row.get("pez_" + str(i) + "_peso", "") or "",
        })
    return peces


def compute_stats(partes_df) -> Dict[str, Any]:
    """Resumen de un usuario a partir de su DataFrame de partes."""
    stats = {
        "total_partes": 0,
        "total_capturas": 0,
        "especies_distintas": 0,
        "zonas_distintas": 0,
        "primer_parte": None,
        "ultimo_parte": None,
        "mejor_dia": None,
        "mejor_dia_capturas": 0,
        "horas_pescadas": 0.0,
        "top_especies": [],
        "top_zonas": [],
        "por_mes": [],
        "por_dia_semana": [],
    }
    if partes_df is None or partes_df.empty:
        return stats

    df = partes_df.copy()
    stats["total_partes"] = len(df)
    stats["total_capturas"] = int(
        pd.to_numeric(df.get("cantidadTotal", 0), errors="coerce").fillna(0).sum()
    )
    # Horas pescadas: parsear duracionHoras tolerante a strings tipo "2:30",
    # y como respaldo computar desde horaInicio/horaFin.
    total_horas = 0.0
    for _, _row in df.iterrows():
        h = parse_hours(_row.get("duracionHoras"))
        if h <= 0:
            h = diff_horas(_row.get("horaInicio"), _row.get("horaFin"))
        total_horas += h
    stats["horas_pescadas"] = round(total_horas, 1)

    # Fechas
    if "fecha" in df.columns:
        df["_fecha"] = pd.to_datetime(df["fecha"], errors="coerce")
        ok = df.dropna(subset=["_fecha"])
        if not ok.empty:
            stats["primer_parte"] = ok["_fecha"].min().strftime("%Y-%m-%d")
            stats["ultimo_parte"] = ok["_fecha"].max().strftime("%Y-%m-%d")

            # Mejor dia
            cant_num = pd.to_numeric(ok.get("cantidadTotal", 0), errors="coerce").fillna(0)
            if cant_num.sum() > 0:
                idx = cant_num.idxmax()
                stats["mejor_dia"] = ok.loc[idx, "_fecha"].strftime("%Y-%m-%d")
                stats["mejor_dia_capturas"] = int(cant_num.loc[idx])

            # Por mes
            ok["_mes"] = ok["_fecha"].dt.strftime("%Y-%m")
            por_mes = ok.groupby("_mes").size().reset_index(name="partes")
            stats["por_mes"] = por_mes.to_dict(orient="records")

            # Por dia semana
            dias_es = {
                "Monday": "Lun", "Tuesday": "Mar", "Wednesday": "Mie",
                "Thursday": "Jue", "Friday": "Vie", "Saturday": "Sab", "Sunday": "Dom",
            }
            ok["_dia"] = ok["_fecha"].dt.day_name().map(dias_es)
            orden = ["Lun", "Mar", "Mie", "Jue", "Vie", "Sab", "Dom"]
            grp = ok.groupby("_dia").size().reindex(orden, fill_value=0)
            stats["por_dia_semana"] = [{"dia": d, "partes": int(grp[d])} for d in orden]

    # Zonas
    if "ubicacion_zona" in df.columns:
        zonas = df["ubicacion_zona"].astype(str)
        zonas = zonas[zonas != ""]
        stats["zonas_distintas"] = int(zonas.nunique())
        top_z = zonas.value_counts().head(5).reset_index()
        top_z.columns = ["zona", "partes"]
        stats["top_zonas"] = top_z.to_dict(orient="records")

    # Especies
    counter = {}
    for _, row in df.iterrows():
        for p in _peces_de_parte_row(row):
            esp = p["especie"]
            try:
                cant = int(p["cantidad"]) if p["cantidad"] not in ("", None) else 0
            except (TypeError, ValueError):
                cant = 0
            counter[esp] = counter.get(esp, 0) + max(cant, 1)
    stats["especies_distintas"] = len(counter)
    top = sorted(counter.items(), key=lambda kv: kv[1], reverse=True)[:8]
    stats["top_especies"] = [{"especie": k, "capturas": v} for k, v in top]

    return stats


# ---------------------------------------------------------------------------
# Timeline / partes recientes
# ---------------------------------------------------------------------------
def recent_partes(partes_df, limit=15):
    if partes_df is None or partes_df.empty:
        return []
    df = partes_df.copy()
    if "fecha" in df.columns:
        df["_fecha"] = pd.to_datetime(df["fecha"], errors="coerce")
        df = df.sort_values("_fecha", ascending=False, na_position="last")
    df = df.head(limit)
    out = []
    for _, row in df.iterrows():
        out.append({
            "id": row.get("id"),
            "fecha": str(row.get("fecha", "") or ""),
            "ubicacion": row.get("ubicacion_nombre", "") or "",
            "zona": row.get("ubicacion_zona", "") or "",
            "cantidad": int(
                pd.to_numeric(row.get("cantidadTotal", 0), errors="coerce") or 0
            ),
            "duracion": (
                round(parse_hours(row.get("duracionHoras"))
                      or diff_horas(row.get("horaInicio"), row.get("horaFin")), 1)
                or ""
            ),
            "tipo": row.get("tipo", "") or "",
            "peces": _peces_de_parte_row(row),
            "lat": row.get("ubicacion_latitud", ""),
            "lon": row.get("ubicacion_longitud", ""),
        })
    return out


# ---------------------------------------------------------------------------
# Achievements del usuario
# ---------------------------------------------------------------------------
def achievements_for_user(achievements_df, user_id):
    """
    Logros desbloqueados por un usuario. El DataFrame ya viene joineado con el
    catalogo, con columnas: userId, achievement_id, title, description,
    imageUrl, type, unlockedAt.
    """
    if achievements_df is None or achievements_df.empty or not user_id:
        return []
    df = achievements_df
    if "userId" not in df.columns:
        return []
    rows = df[df["userId"].astype(str) == str(user_id)]
    out = []
    for _, r in rows.iterrows():
        out.append({
            "id": r.get("achievement_id", "") or "",
            "title": r.get("title") or r.get("achievement_id", ""),
            "description": r.get("description", "") or "",
            "imageUrl": gs_to_https(r.get("imageUrl", "") or ""),
            "type": r.get("type", "") or "",
            "unlockedAt": str(r.get("unlockedAt", "") or ""),
        })
    out.sort(key=lambda x: x["unlockedAt"], reverse=True)
    return out


# ---------------------------------------------------------------------------
# Listado de comunidad
# ---------------------------------------------------------------------------
def community_list(partes_df, users_df=None) -> List[Dict[str, Any]]:
    """
    Lista de pescadores para la pagina de Comunidad.
    Une las dos fuentes:
      - users_df  (coleccion `perfil`): displayName, email, photoUrl, bio, etc.
      - partes_df: stats (partes, capturas, especies, ultima_actividad).
    Cualquier UID que aparezca en alguna de las dos fuentes entra al listado.
    """
    # 1) Recolectar todos los UIDs unicos
    uids = set()
    if partes_df is not None and not partes_df.empty and "userId" in partes_df.columns:
        for uid in partes_df["userId"].dropna().astype(str).unique():
            if uid:
                uids.add(uid)
    if users_df is not None and not users_df.empty and "userId" in users_df.columns:
        for uid in users_df["userId"].dropna().astype(str).unique():
            if uid:
                uids.add(uid)

    if not uids:
        return []

    # 2) Lookup de perfil (rico)
    perfil_lookup: Dict[str, Dict[str, Any]] = {}
    if users_df is not None and not users_df.empty and "userId" in users_df.columns:
        for _, r in users_df.iterrows():
            perfil_lookup[str(r["userId"])] = {
                "displayName": r.get("displayName", "") or "",
                "email": r.get("email", "") or "",
                "photoUrl": r.get("photoUrl", "") or "",
                "bio": r.get("bio", "") or "",
                "location": r.get("location", "") or "",
            }

    # 3) Calcular stats por UID
    out = []
    for uid in uids:
        perfil = perfil_lookup.get(uid, {})
        nombre = perfil.get("displayName", "")
        email = perfil.get("email", "")
        photo = perfil.get("photoUrl", "")
        bio = perfil.get("bio", "")
        location = perfil.get("location", "")

        partes_count = 0
        capturas = 0
        especies = set()
        ultima = ""

        if partes_df is not None and not partes_df.empty and "userId" in partes_df.columns:
            sub = partes_df[partes_df["userId"].astype(str) == uid]
            if not sub.empty:
                partes_count = int(len(sub))
                capturas = int(
                    pd.to_numeric(sub.get("cantidadTotal", 0), errors="coerce").fillna(0).sum()
                )
                for _, row in sub.iterrows():
                    for p in _peces_de_parte_row(row):
                        especies.add(p["especie"])
                if "fecha" in sub.columns:
                    f = pd.to_datetime(sub["fecha"], errors="coerce").dropna()
                    if not f.empty:
                        ultima = f.max().strftime("%Y-%m-%d")

                # Fallback a partes si perfil no tenia nombre/email
                if not nombre and "user_displayName" in sub.columns:
                    vals = sub["user_displayName"].dropna().astype(str)
                    vals = vals[vals != ""]
                    if not vals.empty:
                        nombre = vals.iloc[0]
                if not email and "user_email" in sub.columns:
                    vals = sub["user_email"].dropna().astype(str)
                    vals = vals[vals != ""]
                    if not vals.empty:
                        email = vals.iloc[0]

        # Fallbacks para mostrar algo en vez de "(sin nombre)"
        display = nombre
        if not display and email:
            display = email.split("@")[0]  # usa el local-part del email
        if not display and uid:
            display = "Usuario " + uid[:8]
        if not display:
            display = "(sin nombre)"

        out.append({
            "userId": uid,
            "displayName": display,
            "has_real_name": bool(nombre),
            "email": email,
            "photoUrl": photo,
            "bio": bio,
            "location": location,
            "partes": partes_count,
            "capturas": capturas,
            "especies": len(especies),
            "ultima_actividad": ultima,
        })

    # Ordenar: primero por cantidad de partes desc, luego nombre
    out.sort(key=lambda x: (-x["partes"], x["displayName"].lower()))
    return out
