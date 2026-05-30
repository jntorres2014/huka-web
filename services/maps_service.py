"""Generacion de mapas con Folium para Huka."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

try:
    import folium
    from folium.plugins import HeatMap, MarkerCluster
    FOLIUM_AVAILABLE = True
except ImportError:
    FOLIUM_AVAILABLE = False

from services.firebase_service import normalize_especie

MAX_PECES_POR_PARTE = 50


def _filter_coords(partes_df):
    if partes_df is None or partes_df.empty:
        return pd.DataFrame()
    df = partes_df.copy()
    if "ubicacion_latitud" not in df.columns or "ubicacion_longitud" not in df.columns:
        return pd.DataFrame()
    df = df[
        (df["ubicacion_latitud"].astype(str) != "")
        & (df["ubicacion_longitud"].astype(str) != "")
        & df["ubicacion_latitud"].notna()
        & df["ubicacion_longitud"].notna()
    ].copy()
    df["lat"] = pd.to_numeric(df["ubicacion_latitud"], errors="coerce")
    df["lon"] = pd.to_numeric(df["ubicacion_longitud"], errors="coerce")
    df = df.dropna(subset=["lat", "lon"])
    return df


def _peces_de_parte(row):
    peces = []
    for i in range(1, MAX_PECES_POR_PARTE + 1):
        col_esp = "pez_" + str(i) + "_especie"
        if col_esp not in row.index:
            continue
        especie = row.get(col_esp)
        if especie is None or pd.isna(especie):
            continue
        especie_norm = normalize_especie(especie) or ""
        if especie_norm == "" or especie_norm == "Desconocida":
            continue
        peces.append({
            "especie": especie_norm,
            "cantidad": row.get("pez_" + str(i) + "_cantidad", "") or "",
            "peso": row.get("pez_" + str(i) + "_peso", "") or "",
        })
    return peces


def _matches_especie(peces, especie_filter):
    """
    Acepta:
      - None / "" / [] -> matchea siempre (sin filtro)
      - str           -> matchea si la especie del parte coincide
      - list[str]     -> matchea si CUALQUIERA de las especies del parte
                         coincide con alguna de la lista (OR logic)
    """
    if not especie_filter:
        return True
    if isinstance(especie_filter, str):
        targets = [especie_filter]
    else:
        targets = list(especie_filter)
    targets_norm = {(normalize_especie(t) or "").lower() for t in targets if t}
    if not targets_norm:
        return True
    for p in peces:
        if p["especie"].lower() in targets_norm:
            return True
    return False


def _format_peces_html(peces):
    if not peces:
        return '<i style="color:#888;">Sin especies registradas</i>'
    items = []
    for p in peces:
        cant = p["cantidad"]
        peso = p["peso"]
        extra = []
        if cant not in ("", 0, None):
            extra.append("x" + str(cant))
        if peso not in ("", 0, None):
            extra.append(str(peso) + " kg")
        suffix = " (" + ", ".join(extra) + ")" if extra else ""
        items.append("<li>&#128031; <b>" + p["especie"] + "</b>" + suffix + "</li>")
    return '<ul style="margin:4px 0 0 18px; padding:0;">' + "".join(items) + "</ul>"


def species_in_data(partes_df, only_with_coords=False):
    """
    Devuelve todas las especies presentes en los partes.
    only_with_coords=True -> solo cuenta partes con lat/lon validas.
    only_with_coords=False (default) -> cuenta TODAS las partes, asi el
    dropdown muestra mas especies (incluso las que aun no tienen ubicacion).
    """
    if partes_df is None or partes_df.empty:
        return []
    df = _filter_coords(partes_df) if only_with_coords else partes_df.copy()
    if df.empty:
        return []
    counter = {}
    for _, row in df.iterrows():
        for p in _peces_de_parte(row):
            esp = p["especie"]
            counter[esp] = counter.get(esp, 0) + 1
    items = sorted(counter.items(), key=lambda kv: kv[1], reverse=True)
    return [{"especie": k, "partes": v} for k, v in items]


def filter_by_date(partes_df, fecha_desde=None, fecha_hasta=None):
    """
    Filtra el DataFrame por rango de fechas. Acepta strings YYYY-MM-DD,
    pd.Timestamp, o None. Devuelve un DataFrame (no muta el original).
    """
    if partes_df is None or partes_df.empty:
        return partes_df
    if not fecha_desde and not fecha_hasta:
        return partes_df
    df = partes_df.copy()
    if "fecha" not in df.columns:
        return df
    df["_fecha_p"] = pd.to_datetime(df["fecha"], errors="coerce")
    if fecha_desde:
        try:
            d1 = pd.to_datetime(fecha_desde)
            df = df[df["_fecha_p"].notna() & (df["_fecha_p"] >= d1)]
        except Exception:
            pass
    if fecha_hasta:
        try:
            d2 = pd.to_datetime(fecha_hasta)
            # incluir todo el dia "hasta" (hasta 23:59:59)
            d2 = d2 + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
            df = df[df["_fecha_p"].notna() & (df["_fecha_p"] <= d2)]
        except Exception:
            pass
    df = df.drop(columns=["_fecha_p"], errors="ignore")
    return df


def build_map(partes_df, especie_filter=None):
    if not FOLIUM_AVAILABLE:
        return None, 0
    df = _filter_coords(partes_df)
    if df.empty:
        return None, 0
    df["_peces"] = df.apply(_peces_de_parte, axis=1)
    if especie_filter:
        mask = df["_peces"].apply(lambda lst: _matches_especie(lst, especie_filter))
        df = df[mask]
    if df.empty:
        return None, 0

    center_lat = df["lat"].mean()
    center_lon = df["lon"].mean()
    m = folium.Map(location=[center_lat, center_lon], zoom_start=6, tiles="OpenStreetMap")
    folium.TileLayer("CartoDB positron").add_to(m)
    folium.TileLayer("CartoDB dark_matter").add_to(m)

    heat_data = [[row["lat"], row["lon"]] for _, row in df.iterrows()]
    HeatMap(
        heat_data,
        name="Mapa de calor",
        min_opacity=0.2,
        max_zoom=18,
        radius=15,
        blur=15,
        gradient={0.4: "blue", 0.65: "lime", 0.8: "yellow", 1.0: "red"},
    ).add_to(m)

    cluster = MarkerCluster(name="Partes individuales").add_to(m)
    for _, row in df.iterrows():
        fecha = row.get("fecha", "Sin fecha") or "Sin fecha"
        zona = row.get("ubicacion_zona", "") or "-"
        nombre = row.get("ubicacion_nombre", "") or "Sin nombre"
        cantidad = row.get("cantidadTotal", 0)
        usuario = row.get("user_displayName") or row.get("userId") or ""
        peces_html = _format_peces_html(row["_peces"])

        popup_html = (
            '<div style="font-family: Arial, sans-serif; width: 260px; font-size: 12px;">'
            '<div style="font-size:14px; margin-bottom:4px;"><b>&#128205; ' + str(nombre) + '</b></div>'
            '<b>Zona:</b> ' + str(zona) + '<br>'
            '<b>Fecha:</b> ' + str(fecha) + '<br>'
            '<b>Capturas totales:</b> ' + str(cantidad if cantidad is not None else 0) + '<br>'
            '<b>Usuario:</b> ' + str(usuario) + '<br>'
            '<b>Coords:</b> ' + ('%.4f' % row["lat"]) + ', ' + ('%.4f' % row["lon"]) +
            '<hr style="margin:6px 0;">'
            '<b>Especies:</b>' + peces_html +
            '</div>'
        )

        primeras = ", ".join(p["especie"] for p in row["_peces"][:3]) or "Sin especies"
        tooltip = str(nombre) + " - " + str(fecha) + " - " + primeras

        folium.Marker(
            location=[row["lat"], row["lon"]],
            popup=folium.Popup(popup_html, max_width=300),
            tooltip=tooltip,
            icon=folium.Icon(color="blue", icon="fish", prefix="fa"),
        ).add_to(cluster)

    folium.LayerControl(collapsed=False).add_to(m)
    return m, len(df)


def render_map_html(partes_df, especie_filter=None):
    if not FOLIUM_AVAILABLE:
        return _placeholder("Folium no esta instalado. Ejecuta: pip install folium")
    m, _n = build_map(partes_df, especie_filter=especie_filter)
    if m is None:
        if especie_filter:
            if isinstance(especie_filter, (list, tuple, set)):
                label = ", ".join(str(x) for x in especie_filter if x)
            else:
                label = str(especie_filter)
            return _placeholder(
                "No hay partes con coordenadas y la(s) especie(s) <b>" + label + "</b>."
            )
        return _placeholder("No hay partes con coordenadas validas para mostrar en el mapa.")
    return m.get_root().render()


def _placeholder(msg):
    return (
        '<!doctype html><html><head><meta charset="utf-8"><title>Mapa</title>'
        '<style>'
        'body { font-family: Arial, sans-serif; margin: 0; height: 100vh;'
        ' display:flex; align-items:center; justify-content:center;'
        ' background: #f5f7fb; color:#444; }'
        '.box { background:#fff; padding:2rem 3rem; border-radius:.6rem;'
        ' box-shadow:0 2px 8px rgba(0,0,0,.06); text-align:center; max-width:420px; }'
        '</style></head><body><div class="box">' + msg + '</div></body></html>'
    )
