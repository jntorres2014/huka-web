"""Generacion de mapas con Folium para Huka."""
from __future__ import annotations

import html
import os
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

try:
    import folium
    from folium.plugins import HeatMap, MarkerCluster
    from branca.element import Element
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
            "retenidos": row.get("pez_" + str(i) + "_retenidos", 0) or 0,
            "devueltos": row.get("pez_" + str(i) + "_devueltos", 0) or 0,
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
        devueltos = p.get("devueltos", 0) or 0
        retenidos = p.get("retenidos", 0) or 0
        peso = p.get("peso", "")
        parts = []
        if cant not in ("", 0, None):
            parts.append("x" + str(cant))
        if devueltos:
            parts.append('<span style="color:#0d9488;">&#8617;' + str(devueltos) + " dev.</span>")
        if retenidos:
            parts.append(str(retenidos) + " ret.")
        if peso not in ("", 0, None):
            parts.append(str(peso) + " kg")
        suffix = " (" + ", ".join(parts) + ")" if parts else ""
        items.append("<li>&#128031; <b>" + html.escape(p["especie"]) + "</b>" + suffix + "</li>")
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


def modalidades_in_data(partes_df):
    """Devuelve lista ordenada de modalidades presentes en los partes."""
    if partes_df is None or partes_df.empty or "modalidad" not in partes_df.columns:
        return []
    vals = partes_df["modalidad"].dropna().unique()
    return sorted(v for v in vals if v and str(v).strip())


def filter_by_modalidad(partes_df, modalidad_filter=None):
    """Filtra por una o varias modalidades. None o [] = sin filtro."""
    if partes_df is None or partes_df.empty or not modalidad_filter:
        return partes_df
    targets = [m.strip() for m in modalidad_filter if m and m.strip()]
    if not targets:
        return partes_df
    if "modalidad" not in partes_df.columns:
        return partes_df
    return partes_df[partes_df["modalidad"].isin(targets)]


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


def build_map(partes_df, especie_filter=None, modalidad_filter=None):
    if not FOLIUM_AVAILABLE:
        return None, 0
    df = _filter_coords(partes_df)
    if df.empty:
        return None, 0
    df["_peces"] = df.apply(_peces_de_parte, axis=1)
    if modalidad_filter:
        df = filter_by_modalidad(df, modalidad_filter)
    if especie_filter:
        mask = df["_peces"].apply(lambda lst: _matches_especie(lst, especie_filter))
        df = df[mask]
    if df.empty:
        return None, 0

    center_lat = df["lat"].mean()
    center_lon = df["lon"].mean()
    rapidapi_key = os.getenv("RAPIDAPI_KEY", "").strip()
    m = folium.Map(location=[center_lat, center_lon], zoom_start=6, tiles=None)
    if rapidapi_key:
        # Tiles en español vía MapTiles API (RapidAPI) — muestra "Islas Malvinas"
        folium.TileLayer(
            tiles=(
                "https://maptiles.p.rapidapi.com/es/map/v1/{z}/{x}/{y}.png"
                "?rapidapi-key=" + rapidapi_key
            ),
            name="Mapa en Español",
            attr='© <a href="https://www.maptilesapi.com/">MapTiles API</a> '
                 '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
            max_zoom=19,
        ).add_to(m)
    else:
        folium.TileLayer(
            tiles="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
            name="OpenStreetMap",
            attr='© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
            subdomains="abc",
            max_zoom=19,
        ).add_to(m)
    # CartoDB positron/dark_matter ahora requieren API key de Carto.
    # Reemplazamos con ESRI Canvas que son gratuitos y sin key.
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        name="Mapa Claro",
        attr="Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ",
        max_zoom=16,
    ).add_to(m)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        name="Mapa Oscuro",
        attr="Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ",
        max_zoom=16,
    ).add_to(m)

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
        fecha = html.escape(str(row.get("fecha", "Sin fecha") or "Sin fecha"))
        zona = html.escape(str(row.get("ubicacion_zona", "") or "-"))
        nombre = html.escape(str(row.get("ubicacion_nombre", "") or "Sin nombre"))
        cantidad = row.get("cantidadTotal", 0) or 0
        devueltos = row.get("cantidadDevuelta", 0) or 0
        usuario = html.escape(str(row.get("user_displayName") or row.get("userId") or ""))
        peces_html = _format_peces_html(row["_peces"])

        devueltos_html = (
            ' <span style="color:#0d9488;font-size:11px;">&#8617; ' + str(devueltos) + ' devueltos</span>'
            if devueltos else ""
        )

        # Horario y canas
        hora_inicio = html.escape(str(row.get("horaInicio") or ""))
        hora_fin    = html.escape(str(row.get("horaFin")    or ""))
        canas       = row.get("canas") or 0
        horario_html = ""
        if hora_inicio or hora_fin:
            h_txt = (hora_inicio + " - " + hora_fin) if (hora_inicio and hora_fin) else (hora_inicio or hora_fin)
            horario_html = '<b>Horario:</b> ' + h_txt + '<br>'
        canas_html = ('<b>Canas:</b> ' + str(int(canas)) + '<br>') if canas else ""

        popup_html = (
            '<div style="font-family: Arial, sans-serif; width: 270px; font-size: 12px;">'
            '<div style="font-size:14px; margin-bottom:4px;"><b>&#128205; ' + nombre + '</b></div>'
            '<b>Zona:</b> ' + zona + '<br>'
            '<b>Fecha:</b> ' + fecha + '<br>'
            + horario_html
            + canas_html +
            '<b>Capturas:</b> ' + str(cantidad) + devueltos_html + '<br>'
            '<b>Usuario:</b> ' + usuario + '<br>'
            '<b>Coords:</b> ' + ('%.4f' % row["lat"]) + ', ' + ('%.4f' % row["lon"]) +
            '<hr style="margin:6px 0;">'
            '<b>Especies:</b>' + peces_html +
            '</div>'
        )

        primeras = ", ".join(html.escape(p["especie"]) for p in row["_peces"][:3]) or "Sin especies"
        tooltip = nombre + " - " + fecha + " - " + primeras

        folium.Marker(
            location=[row["lat"], row["lon"]],
            popup=folium.Popup(popup_html, max_width=300),
            tooltip=tooltip,
            icon=folium.Icon(color="blue", icon="fish", prefix="fa"),
        ).add_to(cluster)

    folium.LayerControl(collapsed=False).add_to(m)

    # Label "Islas Malvinas": se muestra en CartoDB, se oculta en la capa española
    _inject_malvinas_label(m, has_spanish_tiles=bool(rapidapi_key))

    # Herramienta de rectángulo para esfuerzo de pesca
    _inject_draw_tool(m)

    return m, len(df)


def _inject_malvinas_label(m, has_spanish_tiles=False):
    """Label 'Islas Malvinas' adaptable al zoom.
    Se oculta cuando la capa española está activa (ya tiene el nombre correcto)
    y aparece en CartoDB u otras capas que muestran 'Falkland Islands'."""
    # En JS: si hay capa española, empezar oculto; mostrarse al cambiar a CartoDB
    initial_hidden = "true" if has_spanish_tiles else "false"
    js = """
<style>
.malvinas-lbl {
    background: rgba(255,255,255,0.96);
    border: 1px solid rgba(0,0,0,0.18);
    border-radius: 4px;
    box-shadow: 0 1px 5px rgba(0,0,0,.25);
    color: #1a1a1a;
    font-family: Arial, sans-serif;
    font-weight: bold;
    pointer-events: none;
    line-height: 1.4;
    letter-spacing: 0.02em;
}
</style>
<script>
window.addEventListener('load', function () {
  var map = null;
  for (var prop in window) {
    try {
      if (window[prop] && typeof window[prop].addControl === 'function'
          && window[prop]._leaflet_id !== undefined) {
        map = window[prop]; break;
      }
    } catch(e) {}
  }
  if (!map) return;

  var _malvMarker = null;
  var _malvHidden = """ + initial_hidden + """;

  function _malvUpdate() {
    if (_malvMarker) { map.removeLayer(_malvMarker); _malvMarker = null; }
    if (_malvHidden) return;
    var z = map.getZoom();
    if (z < 4 || z > 14) return;
    var fs  = z <= 5 ? '9px'  : z <= 6 ? '11px' : z <= 8 ? '13px' : z <= 10 ? '16px' : '19px';
    var w   = z <= 5 ? 110 : z <= 6 ? 140 : z <= 8 ? 170 : z <= 10 ? 200 : 240;
    var pad = z <= 6 ? '2px 6px' : '4px 10px';
    var html = '<div class="malvinas-lbl" style="font-size:' + fs + ';padding:' + pad
             + ';width:' + w + 'px;text-align:center;">Islas Malvinas</div>';
    _malvMarker = L.marker([-51.75, -59.3], {
      icon: L.divIcon({ className: '', html: html, iconSize: [w, 28], iconAnchor: [w/2, 14] }),
      interactive: false,
      zIndexOffset: 900
    }).addTo(map);
  }

  // Mostrar/ocultar según la capa base activa
  map.on('baselayerchange', function(e) {
    _malvHidden = (e.name === 'Mapa en Español');
    _malvUpdate();
  });

  map.on('zoomend', _malvUpdate);
  _malvUpdate();
});
</script>
"""
    m.get_root().html.add_child(Element(js))


def _inject_draw_tool(m):
    """Agrega Leaflet.Draw (solo rectángulo) al mapa y envía los bounds
    al padre vía postMessage cuando se dibuja o elimina una selección."""
    draw_js = """
<link rel="stylesheet"
  href="https://cdnjs.cloudflare.com/ajax/libs/leaflet.draw/1.0.4/leaflet.draw.css"/>
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet.draw/1.0.4/leaflet.draw.js"></script>
<script>
window.addEventListener('load', function () {
  // Encuentra la instancia del mapa Leaflet generada por Folium
  var map = null;
  for (var prop in window) {
    try {
      if (window[prop] && typeof window[prop].addControl === 'function'
          && window[prop]._leaflet_id !== undefined) {
        map = window[prop]; break;
      }
    } catch(e) {}
  }
  if (!map) return;

  // Traducción al español de los controles Leaflet.Draw
  L.drawLocal.draw.toolbar.buttons.rectangle = 'Dibujar un rectángulo';
  L.drawLocal.draw.toolbar.actions.title = 'Cancelar dibujo';
  L.drawLocal.draw.toolbar.actions.text = 'Cancelar';
  L.drawLocal.draw.toolbar.finish.title = 'Terminar dibujo';
  L.drawLocal.draw.toolbar.finish.text = 'Terminar';
  L.drawLocal.draw.toolbar.undo.title = 'Eliminar último punto';
  L.drawLocal.draw.toolbar.undo.text = 'Deshacer';
  L.drawLocal.draw.handlers.rectangle.tooltip.start = 'Hacé click y arrastrá para dibujar el área.';
  L.drawLocal.edit.toolbar.actions.save.title = 'Guardar cambios';
  L.drawLocal.edit.toolbar.actions.save.text = 'Guardar';
  L.drawLocal.edit.toolbar.actions.cancel.title = 'Cancelar y descartar cambios';
  L.drawLocal.edit.toolbar.actions.cancel.text = 'Cancelar';
  L.drawLocal.edit.toolbar.actions.clearAll.title = 'Eliminar todas las capas';
  L.drawLocal.edit.toolbar.actions.clearAll.text = 'Borrar todo';
  L.drawLocal.edit.toolbar.buttons.edit = 'Editar capas';
  L.drawLocal.edit.toolbar.buttons.editDisabled = 'Sin capas para editar';
  L.drawLocal.edit.toolbar.buttons.remove = 'Eliminar capas';
  L.drawLocal.edit.toolbar.buttons.removeDisabled = 'Sin capas para eliminar';
  L.drawLocal.edit.handlers.edit.tooltip.text = 'Arrastrá los vértices para editar.';
  L.drawLocal.edit.handlers.edit.tooltip.subtext = 'Hacé click en Cancelar para deshacer los cambios.';
  L.drawLocal.edit.handlers.remove.tooltip.text = 'Hacé click en una figura para eliminarla.';

  var drawnItems = new L.FeatureGroup();
  map.addLayer(drawnItems);

  var drawControl = new L.Control.Draw({
    position: 'topleft',
    draw: {
      rectangle: {
        shapeOptions: { color: '#0d6efd', weight: 2, opacity: 0.9, fillOpacity: 0.08 },
        showArea: false
      },
      polygon: false, polyline: false, circle: false,
      marker: false, circlemarker: false
    },
    edit: { featureGroup: drawnItems, remove: true }
  });
  map.addControl(drawControl);

  function sendBounds(layer) {
    var b = layer.getBounds();
    window.parent.postMessage({
      type: 'huka_esfuerzo_bounds',
      north: b.getNorth(), south: b.getSouth(),
      east: b.getEast(), west: b.getWest()
    }, '*');
  }

  map.on(L.Draw.Event.CREATED, function (e) {
    drawnItems.clearLayers();
    drawnItems.addLayer(e.layer);
    sendBounds(e.layer);
  });

  map.on(L.Draw.Event.EDITSTOP, function () {
    var layers = drawnItems.getLayers();
    if (layers.length) sendBounds(layers[0]);
  });

  map.on(L.Draw.Event.DELETED, function () {
    window.parent.postMessage({ type: 'huka_esfuerzo_clear' }, '*');
  });
});
</script>
"""
    m.get_root().html.add_child(Element(draw_js))


def render_map_html(partes_df, especie_filter=None, modalidad_filter=None):
    if not FOLIUM_AVAILABLE:
        return _placeholder("Folium no esta instalado. Ejecuta: pip install folium")
    m, _n = build_map(partes_df, especie_filter=especie_filter, modalidad_filter=modalidad_filter)
    if m is None:
        parts = []
        if especie_filter:
            if isinstance(especie_filter, (list, tuple, set)):
                label = ", ".join(str(x) for x in especie_filter if x)
            else:
                label = str(especie_filter)
            parts.append("especie(s) <b>" + label + "</b>")
        if modalidad_filter:
            if isinstance(modalidad_filter, (list, tuple, set)):
                mlabel = ", ".join(str(x) for x in modalidad_filter if x)
            else:
                mlabel = str(modalidad_filter)
            parts.append("modalidad(es) <b>" + mlabel + "</b>")
        if parts:
            return _placeholder("No hay partes con coordenadas para los filtros: " + " y ".join(parts) + ".")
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
