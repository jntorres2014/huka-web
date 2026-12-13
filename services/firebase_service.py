"""
Servicio de Firebase / Firestore.

Refactor de la logica de unificado3.py para que pueda llamarse desde Flask:
- Inicializa el SDK una sola vez.
- Trae partes de pesca, encuestas y pivote de especies.
- Cachea los DataFrames en memoria N segundos para no golpear Firestore en cada request.
- Expone funciones puras que devuelven DataFrames de pandas.
- Normaliza nombres de especies para evitar duplicados por mayusculas/espacios.
"""
from __future__ import annotations

import json
import os
import time
import threading
import traceback
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

import pandas as pd

from .achievements_catalog import ACHIEVEMENTS_CATALOG

_firebase_lock = threading.Lock()
_firebase_app = None
_firestore_client = None

_cache: Dict[str, Tuple[float, Any]] = {}
_cache_lock = threading.Lock()


def _init_firebase(cred_path: str) -> None:
    global _firebase_app, _firestore_client
    if _firestore_client is not None:
        return
    with _firebase_lock:
        if _firestore_client is not None:
            return
        import firebase_admin
        from firebase_admin import credentials, firestore
        if not firebase_admin._apps:
            # En producción (Render) se puede pasar el JSON completo como variable
            # de entorno FIREBASE_CREDENTIALS_JSON en lugar de un archivo.
            cred_json = os.getenv("FIREBASE_CREDENTIALS_JSON")
            if cred_json:
                cred = credentials.Certificate(json.loads(cred_json))
            elif os.path.exists(cred_path):
                cred = credentials.Certificate(cred_path)
            else:
                raise FileNotFoundError(
                    "No se encontraron credenciales de Firebase. "
                    "Definí FIREBASE_CREDENTIALS_JSON o FIREBASE_CRED_PATH."
                )
            _firebase_app = firebase_admin.initialize_app(cred)
        _firestore_client = firestore.client()


def get_db(cred_path: str):
    _init_firebase(cred_path)
    return _firestore_client


def _is_primitive(x):
    return isinstance(x, (int, float, str, bool, type(None)))


def _safe_serialize(obj):
    try:
        if obj is None:
            return None
        if isinstance(obj, (dict, list)):
            return json.dumps(obj, ensure_ascii=False, default=str)
        if hasattr(obj, "to_dict"):
            return json.dumps(obj.to_dict(), ensure_ascii=False, default=str)
        return obj
    except Exception:
        return str(obj)


def _extract_geopoint(coords):
    if coords is None:
        return "", ""
    if hasattr(coords, "latitude") and hasattr(coords, "longitude"):
        return coords.latitude, coords.longitude
    if hasattr(coords, "_latitude") and hasattr(coords, "_longitude"):
        return coords._latitude, coords._longitude
    if isinstance(coords, dict):
        lat = coords.get("latitude") or coords.get("_latitude") or coords.get("lat")
        lon = (
            coords.get("longitude")
            or coords.get("_longitude")
            or coords.get("lon")
            or coords.get("lng")
        )
        return lat or "", lon or ""
    return "", ""


def normalize_especie(name):
    """
    Unifica nombres de especies:
    1. Limpia espacios y normaliza capitalización.
    2. Aplica tabla de aliases para corregir errores tipográficos y variantes.

    Para agregar una corrección nueva: agregar en ALIASES como
      "nombre incorrecto": "Nombre correcto"
    Las claves deben estar en minúsculas (se compara en minúsculas).
    """
    # Aliases: clave en minúsculas → nombre canónico
    ALIASES = {
        # Pejerrey (variantes con una sola r)
        "pejerey":           "Pejerrey",
        "peje rrey":         "Pejerrey",
        "peje rey":          "Pejerrey",
        # Corvina
        "corvina rubia":     "Corvina rubia",
        "corvina":           "Corvina rubia",
        # Trucha arcoíris
        "trucha arco iris":  "Trucha arcoiris",
        "trucha arcoíris":   "Trucha arcoiris",
        "trucha":            "Trucha arcoiris",
        # Salmón
        "salmon":            "Salmón",
        "salmón":            "Salmón",
        "salmon chinook":    "Salmón chinook",
        "salmón chinook":    "Salmón chinook",
        # Robalo
        "róbalo":            "Robalo",
        # Agregar más aliases acá si aparecen nuevas variantes
    }

    if name is None:
        return None
    try:
        if pd.isna(name):
            return ""
    except (TypeError, ValueError):
        pass
    s = str(name).strip()
    if not s:
        return ""
    s = " ".join(s.split())
    # Buscar alias (comparación sin acento no es necesaria; los errores tipográficos
    # ya están listados arriba con sus variantes)
    alias = ALIASES.get(s.lower())
    if alias:
        return alias
    return s[0].upper() + s[1:].lower()


def _convert_timestamp(ts):
    if hasattr(ts, "seconds") and hasattr(ts, "nanoseconds"):
        return datetime.fromtimestamp(
            ts.seconds + ts.nanoseconds / 1e9, tz=timezone.utc
        )
    if isinstance(ts, str):
        try:
            return pd.to_datetime(ts)
        except Exception:
            return ts
    return ts


def _parse_parte_row(pdoc, user_id):
    pdata = pdoc.to_dict() or {}
    row = {
        "id": pdoc.id,
        "userId": user_id,
        "fecha": pdata.get("fecha"),
        "horaInicio": pdata.get("horaInicio"),
        "horaFin": pdata.get("horaFin"),
        "duracionHoras": pdata.get("duracionHoras"),
        "cantidadTotal": pdata.get("cantidadTotal"),
        # Total devuelto al agua en todo el parte (nuevo campo en PartePesca)
        "cantidadDevuelta": pdata.get("cantidadDevuelta", 0),
        "tipo": pdata.get("tipo"),
        # modalidad: enum de Android (CON_LINEA_COSTA, etc.). Distinto de `tipo`
        # que puede ser texto libre si el usuario eligió "Otra".
        "modalidad": pdata.get("modalidad", ""),
        # Android escribe `numeroCanas`. Mantenemos `canas` como fallback
        # por si quedaron docs viejos con ese nombre.
        "canas": pdata.get("numeroCanas") or pdata.get("canas"),
        # Si el usuario eligió "Otra" modalidad, el texto libre va aca.
        "modalidadOtra": pdata.get("modalidadOtra", ""),
        "observaciones": pdata.get("observaciones", ""),
        "transcripcionOriginal": pdata.get("transcripcionOriginal"),
        "timestamp": _convert_timestamp(pdata.get("timestamp")),
        "estado": pdata.get("estado"),
    }

    # DeviceInfo (nuevo en PartePesca): modelo, marca, versionAndroid, versionApp
    device = pdata.get("deviceInfo") or {}
    if isinstance(device, dict):
        row["device_modelo"] = device.get("modelo", "")
        row["device_marca"] = device.get("marca", "")
        row["device_android"] = device.get("versionAndroid", "")
        row["device_app"] = device.get("versionApp", "")
    else:
        row["device_modelo"] = row["device_marca"] = row["device_android"] = row["device_app"] = ""

    fotos = pdata.get("fotos")
    if isinstance(fotos, list):
        row["fotos"] = [str(u) for u in fotos if u]
    elif isinstance(fotos, str) and fotos.strip():
        row["fotos"] = [fotos.strip()]
    else:
        row["fotos"] = []

    ubic = pdata.get("ubicacion")
    if isinstance(ubic, dict):
        row["ubicacion_nombre"] = ubic.get("nombre", "")
        row["ubicacion_zona"] = ubic.get("zona", "")
        lat = ubic.get("latitud", "")
        lon = ubic.get("longitud", "")
        if not lat or not lon:
            lat, lon = _extract_geopoint(
                ubic.get("coordenadas")
                or ubic.get("coordenia")
                or ubic.get("coords")
            )
        row["ubicacion_latitud"] = lat
        row["ubicacion_longitud"] = lon
    else:
        lat, lon = _extract_geopoint(ubic)
        row["ubicacion_nombre"] = ""
        row["ubicacion_zona"] = ""
        row["ubicacion_latitud"] = lat
        row["ubicacion_longitud"] = lon

    userinfo = pdata.get("userInfo") or {}
    if isinstance(userinfo, dict):
        row["user_email"] = userinfo.get("email", "")
        row["user_displayName"] = userinfo.get("displayName", "")
    else:
        row["user_email"] = ""
        row["user_displayName"] = ""

    peces = pdata.get("peces") or []
    if isinstance(peces, dict):
        peces = list(peces.values())
    if isinstance(peces, list) and peces:
        for i, pez in enumerate(peces, start=1):
            if not isinstance(pez, dict):
                continue
            especie_raw = (
                pez.get("especie")
                or pez.get("nombre")
                or pez.get("tipo")
                or "Desconocida"
            )
            especie = normalize_especie(especie_raw) or "Desconocida"
            cantidad = (
                pez.get("cantidad")
                or pez.get("numeroEjemplares")
                or pez.get("numero")
                or 0
            )
            # retenidos/devueltos: nuevo modelo Captura de Android
            retenidos = pez.get("retenidos", 0) or 0
            devueltos = pez.get("devueltos", 0) or 0
            # peso: campo legacy (ya removido del modelo Android, se conserva por retrocompat)
            peso = pez.get("peso") or pez.get("pesoKg") or ""
            row["pez_" + str(i) + "_especie"] = especie
            row["pez_" + str(i) + "_cantidad"] = cantidad
            row["pez_" + str(i) + "_retenidos"] = retenidos
            row["pez_" + str(i) + "_devueltos"] = devueltos
            row["pez_" + str(i) + "_peso"] = peso
        row["total_peces"] = len(peces)
    else:
        row["total_peces"] = 0

    return row


def fetch_partes(db, collection_partes="partes_pesca", subcollection_name="partes"):
    results = []
    fail_count = 0
    user_refs = list(db.collection(collection_partes).list_documents())
    print("[partes] usuarios encontrados en " + collection_partes + " (list_documents): " + str(len(user_refs)))
    # Fallback: list_documents() puede devolver 0 si los docs son "phantom".
    # En ese caso usamos stream() para obtener referencias via documentos existentes.
    if not user_refs:
        stream_docs = list(db.collection(collection_partes).stream())
        print("[partes] fallback stream(): " + str(len(stream_docs)) + " docs")
        user_refs = [d.reference for d in stream_docs]

    for user_ref in user_refs:
        user_id = user_ref.id
        partes_ref = user_ref.collection(subcollection_name)
        docs = list(partes_ref.stream())
        if docs:
            print(f"[partes]   {user_id[:12]}... -> {len(docs)} partes")
        for pdoc in docs:
            try:
                row = _parse_parte_row(pdoc, user_id)
                results.append(row)
            except Exception as e:
                fail_count += 1
                print(f"[partes]   ERROR parseando {user_id[:8]}/{pdoc.id}: {e}")

    if fail_count:
        print(f"[partes] FALLARON al parsear {fail_count} partes (ver logs arriba).")
    print(f"[partes] total cargado: {len(results)} partes")

    if results:
        df = pd.DataFrame(results)
        for col in [
            "ubicacion_latitud", "ubicacion_longitud", "ubicacion_nombre",
            "ubicacion_zona", "user_email", "user_displayName", "fotos",
            "modalidad", "device_modelo", "device_marca", "device_android", "device_app",
        ]:
            if col in df.columns:
                df[col] = df[col].fillna("")
        for col in ["cantidadTotal", "cantidadDevuelta", "total_peces", "duracionHoras"]:
            if col in df.columns:
                df[col] = df[col].fillna(0)
    else:
        df = pd.DataFrame()
    return results, df



def _extraer_respuesta(resp: dict):
    """
    Extrae el valor "real" de una RespuestaPregunta de Android.

    El modelo Kotlin (`data class RespuestaPregunta`) tiene 7 campos
    de respuesta posibles, todos nullable salvo `opcionesSeleccionadas`
    (lista, default emptyList). Solo UNO de esos campos tiene un valor
    real segun el tipo de pregunta — los otros llegan como null.

    El orden de chequeo va de MAS especifico a MENOS para evitar el bug
    historico en el que `respuestaSiNo: false` ganaba contra los demas
    campos (porque `False is not None == True` en Python).

    Mapeo de nombres Android → Web:
        opcionesSeleccionadas  → respuestaMultipleSeleccion (lista)
        opcionSeleccionada     → respuestaSeleccionUnica (string)
        valorEscala            → respuestaCalificacion (int)
        respuestaNumero        → respuestaNumero (int)
        respuestaFecha         → respuestaFecha (string)
        respuestaTexto         → respuestaTextoLibre (string)
        respuestaSiNo          → respuestaSiNo (bool, mostrar "Sí"/"No")
    """
    # 1. Multiple opciones (lista no vacia)
    opciones_multi = resp.get("opcionesSeleccionadas") or resp.get("respuestaMultipleSeleccion")
    if isinstance(opciones_multi, list) and opciones_multi:
        return ", ".join(str(x) for x in opciones_multi)

    # 2. Opcion unica (string no vacio)
    op_unica = resp.get("opcionSeleccionada") or resp.get("respuestaSeleccionUnica")
    if isinstance(op_unica, str) and op_unica.strip():
        return op_unica

    # 3. Valor de escala (int, puede ser 0)
    escala = resp.get("valorEscala")
    if escala is None:
        escala = resp.get("respuestaCalificacion")
    if isinstance(escala, (int, float)) and not isinstance(escala, bool):
        return escala

    # 4. Numero (edad, cantidad, etc.)
    numero = resp.get("respuestaNumero")
    if isinstance(numero, (int, float)) and not isinstance(numero, bool):
        return numero

    # 5. Fecha (string formato dd/MM/yyyy)
    fecha = resp.get("respuestaFecha")
    if isinstance(fecha, str) and fecha.strip():
        return fecha

    # 6. Texto libre
    texto = resp.get("respuestaTexto") or resp.get("respuestaTextoLibre")
    if isinstance(texto, str) and texto.strip():
        return texto

    # 7. Si/No: ULTIMO porque False is not None en Python causaba el bug
    #    historico. Mostramos como "Si"/"No" en lugar del bool crudo.
    sino = resp.get("respuestaSiNo")
    if isinstance(sino, bool):
        return "Sí" if sino else "No"

    # 8. Fallback: alguna estructura legacy/distinta
    for cand in ["respuesta", "valor", "value", "answer", "text"]:
        val = resp.get(cand)
        if val is not None and val != "":
            return val

    return ""


def fetch_encuestas(db, users_collection_name="users"):
    rows = []
    users_ref = db.collection(users_collection_name)
    for user_doc in users_ref.stream():
        uid = user_doc.id
        udata = user_doc.to_dict() or {}
        # Aceptamos cualquiera de los 3 nombres del flag por compat
        # historica. El canonico es `encuestaCompleta`; los otros dos son
        # legacy (la app Android escribia variantes inconsistentes).
        completo = (
            udata.get("encuestaCompleta")
            or udata.get("encuestaCompletada")
            or udata.get("surveyCompleted")
        )
        if not completo:
            continue
        try:
            enc_ref = users_ref.document(uid).collection("encuestas").document("respuestas")
            enc_doc = enc_ref.get()
            if enc_doc.exists:
                enc_data = enc_doc.to_dict() or {}
            else:
                enc_data = {}
                for d in users_ref.document(uid).collection("encuestas").stream():
                    enc_data.update(d.to_dict() or {})

            row = {
                "user_id": uid,
                "fecha_encuesta": udata.get("fechaEncuesta"),
                "dispositivo": (
                    enc_data.get("dispositivo")
                    or udata.get("device")
                    or udata.get("dispositivo")
                ),
                "version_app": enc_data.get("versionApp") or udata.get("versionApp"),
            }
            respuestas = enc_data.get("respuestas") or []
            if isinstance(respuestas, dict):
                respuestas = [v for v in respuestas.values()]
            for resp in respuestas:
                if not isinstance(resp, dict):
                    continue
                pid = resp.get("preguntaId") or resp.get("id") or resp.get("pregunta")
                if pid is None:
                    continue
                key = "pregunta_" + str(pid)
                row[key] = _extraer_respuesta(resp)
            rows.append(row)
        except Exception as e:
            print("Error procesando encuesta user", uid, ":", e)
            traceback.print_exc()

    return pd.DataFrame(rows) if rows else pd.DataFrame()


def pivot_especies(results_partes):
    especies_data = []
    for parte in results_partes:
        base = {
            "id": parte.get("id"),
            "userId": parte.get("userId"),
            "fecha": parte.get("fecha"),
            "zona": parte.get("ubicacion_zona", ""),
            "ubicacion": parte.get("ubicacion_nombre", ""),
            "latitud": parte.get("ubicacion_latitud", ""),
            "longitud": parte.get("ubicacion_longitud", ""),
        }
        for i in range(1, 50):
            key_especie = "pez_" + str(i) + "_especie"
            if key_especie not in parte:
                continue
            esp = normalize_especie(parte[key_especie]) or "Desconocida"
            cant = parte.get("pez_" + str(i) + "_cantidad", 0)
            retenidos = parte.get("pez_" + str(i) + "_retenidos", 0) or 0
            devueltos = parte.get("pez_" + str(i) + "_devueltos", 0) or 0
            peso = parte.get("pez_" + str(i) + "_peso", "")
            if esp and esp != "Desconocida":
                row = base.copy()
                row["especie"] = esp
                row["cantidad"] = cant
                row["retenidos"] = retenidos
                row["devueltos"] = devueltos
                row["peso"] = peso
                especies_data.append(row)

    if not especies_data:
        return pd.DataFrame(), pd.DataFrame()

    pivot_df = pd.DataFrame(especies_data)
    summary = (
        pivot_df.groupby("especie")
        .agg({"cantidad": "sum", "devueltos": "sum", "id": "count"})
        .rename(columns={
            "cantidad": "Total Capturas",
            "devueltos": "Total Devueltos",
            "id": "Partes con esta especie",
        })
        .reset_index()
        .rename(columns={"especie": "Especie"})
        .sort_values("Total Capturas", ascending=False)
    )
    return pivot_df, summary


def get_all_data(cred_path: str, cache_seconds: int = 120):
    now = time.time()
    with _cache_lock:
        cached = _cache.get("data")
        if cached and (now - cached[0]) < cache_seconds:
            return cached[1]

    db = get_db(cred_path)
    results_partes, partes_df = fetch_partes(db)
    encuestas_df = fetch_encuestas(db)
    especies_detalle, especies_resumen = pivot_especies(results_partes)
    achievements_df = fetch_achievements(db)
    users_df = fetch_users(db)

    data = {
        "partes": partes_df,
        "encuestas": encuestas_df,
        "especies_detalle": especies_detalle,
        "especies_resumen": especies_resumen,
        "achievements": achievements_df,
        "users": users_df,
        "fetched_at": datetime.now(),
    }
    with _cache_lock:
        _cache["data"] = (now, data)
    return data


def invalidate_cache():
    with _cache_lock:
        _cache.clear()


def _sanitize_for_excel(df):
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.copy()
    for col in df.columns:
        df[col] = df[col].apply(
            lambda x: _safe_serialize(x)
            if isinstance(x, (list, dict)) or not _is_primitive(x)
            else x
        )
    for col in df.select_dtypes(include=["datetimetz"]).columns:
        df[col] = df[col].dt.tz_localize(None)
    for col in df.columns:
        df[col] = df[col].apply(
            lambda x: x.replace(tzinfo=None) if hasattr(x, "tzinfo") and x.tzinfo else x
        )
    return df


def export_to_excel(data, path):
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        _sanitize_for_excel(data.get("partes", pd.DataFrame())).to_excel(
            writer, sheet_name="Partes", index=False
        )
        _sanitize_for_excel(data.get("especies_detalle", pd.DataFrame())).to_excel(
            writer, sheet_name="Especies_Detalle", index=False
        )
        _sanitize_for_excel(data.get("especies_resumen", pd.DataFrame())).to_excel(
            writer, sheet_name="Especies_Resumen", index=False
        )
        _sanitize_for_excel(data.get("encuestas", pd.DataFrame())).to_excel(
            writer, sheet_name="Encuestas", index=False
        )
    return path


def export_df_to_csv(df, path):
    _sanitize_for_excel(df).to_csv(path, index=False, encoding="utf-8-sig")
    return path


# ---------------------------------------------------------------------------
# Usuarios (coleccion `users`)
# ---------------------------------------------------------------------------
def fetch_users(db, collection_name="users"):
    """
    Trae todos los usuarios desde la coleccion `users` de Firestore.

    OJO: el nombre de coleccion original era `perfil` pero Android NUNCA
    escribe ahi — siempre lo hace en `users/{uid}` (ver AuthManager
    `firebaseAuthWithGoogle` y SimpleProfileScreen `guardarProfileData`).

    Devuelve un DataFrame con: userId, displayName, email, photoUrl, bio,
    location, occupation, phoneNumber, birthDate, createdAt, lastLogin,
    encuestaCompleta, fcmToken.

    Si el doc del usuario tiene una subcoleccion `perfil` con datos
    extendidos (caso legacy), tambien la mergeamos como fallback.
    """
    rows = []
    try:
        for d in db.collection(collection_name).stream():
            data = d.to_dict() or {}

            # Fallback legacy: si existia data en users/{uid}/perfil/main
            # se mergea para no perder histori­co.
            try:
                perfil_subcol = (
                    db.collection(collection_name)
                    .document(d.id)
                    .collection("perfil")
                    .limit(1)
                    .get()
                )
                for sub in perfil_subcol:
                    sub_data = sub.to_dict() or {}
                    for k, v in sub_data.items():
                        # No pisar campos que ya estan en el doc raiz
                        data.setdefault(k, v)
            except Exception:
                pass

            rows.append({
                "userId": d.id,
                "displayName": data.get("displayName", "") or "",
                "email": data.get("email", "") or "",
                "photoUrl": data.get("photoUrl", "") or "",
                "bio": data.get("bio", "") or "",
                "location": data.get("location", "") or "",
                "occupation": data.get("occupation", "") or "",
                "phoneNumber": data.get("phoneNumber", "") or "",
                "birthDate": data.get("birthDate", "") or "",
                # Campos que escribe AuthManager / encuesta:
                "encuestaCompleta": bool(
                    data.get("encuestaCompleta")
                    or data.get("encuestaCompletada")
                    or data.get("surveyCompleted")
                    or False
                ),
                "fcmToken": data.get("fcmToken", "") or "",
                "createdAt": _convert_timestamp(data.get("createdAt")),
                "lastLogin": _convert_timestamp(data.get("lastLogin")),
            })
    except Exception as e:
        print(f"[users] error fetching {collection_name}: {e}")
        return pd.DataFrame()
    print(f"[users] {len(rows)} perfiles leidos desde `{collection_name}`")
    return pd.DataFrame(rows)


# Achievements / Logros
# ---------------------------------------------------------------------------
def _achievements_catalog(db=None, collection_name=None):
    """
    Devuelve el catalogo de logros: dict id -> {title, description, imageUrl, type}.

    IMPORTANTE: la app Android NO persiste el catalogo en Firestore.
    El catalogo vive en `AchievementCatalog.kt` y aca lo espejamos via
    `services.achievements_catalog.ACHIEVEMENTS_CATALOG`.

    Los parametros `db` y `collection_name` se mantienen por compatibilidad
    con llamadas existentes pero no se usan. Antes esto leia una coleccion
    top-level `achievements` que no existe → catalogo vacio → logros se
    mostraban sin titulo (solo el ID).
    """
    catalog = {}
    for ach_id, meta in ACHIEVEMENTS_CATALOG.items():
        catalog[ach_id] = {
            "title": meta.get("title", ach_id),
            "description": meta.get("description", ""),
            "imageUrl": "",  # imagenes viven en Firebase Storage, no en el catalogo
            "type": meta.get("category", ""),
            "active": True,
        }
    return catalog


def _row_for_unlock(uid, ach_id, catalog, unlocked_at=None, extra_title=None,
                    extra_desc=None, extra_img=None):
    """Helper: arma un row joineando con el catalogo."""
    meta = catalog.get(ach_id, {}) if ach_id else {}
    return {
        "userId": uid,
        "achievement_id": ach_id or "",
        "title": extra_title or meta.get("title", ach_id or ""),
        "description": extra_desc or meta.get("description", ""),
        "imageUrl": extra_img or meta.get("imageUrl", ""),
        "type": meta.get("type", ""),
        "unlockedAt": _convert_timestamp(unlocked_at),
    }


def fetch_achievements(db, catalog_collection="achievements", users_collection="users"):
    """
    Devuelve un DataFrame con los logros DESBLOQUEADOS por usuario.

    Esquemas que prueba (en orden):
      A) Subcoleccion users/{uid}/achievements (cada doc = un logro desbloqueado).
      B) Subcoleccion users/{uid}/logros.
      C) Subcoleccion users/{uid}/unlockedAchievements.
      D) Campo en el doc del usuario:
         - users/{uid}.achievements         (array de IDs o array de dicts)
         - users/{uid}.unlockedAchievements (array de IDs o array de dicts)
         - users/{uid}.logros               (array o dict id->info)
      E) Subcoleccion partes_pesca/{uid}/achievements.

    Joinea con el catalogo top-level `achievements` para enriquecer titulo,
    descripcion e imageUrl.
    """
    catalog = _achievements_catalog(db, catalog_collection)
    if not catalog:
        print("[achievements] catalogo vacio (revisa coleccion top-level)")

    rows = []
    diag = {"sub_achievements": 0, "sub_logros": 0, "sub_unlocked": 0,
            "field_array": 0, "field_dict": 0, "partes_sub": 0}

    def _try_subcol(parent_collection, uid, subname, counter_key):
        try:
            stream = (
                db.collection(parent_collection)
                .document(uid)
                .collection(subname)
                .stream()
            )
            for adoc in stream:
                adata = adoc.to_dict() or {}
                ach_id = (
                    adata.get("achievementId")
                    or adata.get("id")
                    or adata.get("achievement_id")
                    or adoc.id
                )
                ts = (
                    adata.get("unlockedAt")
                    or adata.get("fecha")
                    or adata.get("timestamp")
                    or adata.get("createdAt")
                    or adata.get("achievedAt")
                )
                rows.append(_row_for_unlock(
                    uid, ach_id, catalog, unlocked_at=ts,
                    extra_title=adata.get("title"),
                    extra_desc=adata.get("description"),
                    extra_img=adata.get("imageUrl"),
                ))
                diag[counter_key] += 1
        except Exception:
            pass  # subcoleccion puede no existir

    user_refs = []
    try:
        user_refs = list(db.collection(users_collection).list_documents())
        print(f"[achievements] usuarios en `{users_collection}`: {len(user_refs)}")
    except Exception as e:
        print(f"[achievements] error listando users: {e}")

    for user_ref in user_refs:
        uid = user_ref.id
        try:
            try:
                snap = user_ref.get()
                udata = snap.to_dict() if snap.exists else {}
            except Exception:
                udata = {}
            udata = udata or {}

            before = len(rows)
            _try_subcol(users_collection, uid, "achievements", "sub_achievements")
            _try_subcol(users_collection, uid, "logros", "sub_logros")
            _try_subcol(users_collection, uid, "unlockedAchievements", "sub_unlocked")
            _try_subcol(users_collection, uid, "unlocked_achievements", "sub_unlocked")
            added = len(rows) - before
            if added:
                print(f"[achievements]   {uid[:12]}... -> {added} logros (via subcol)")

            for fieldname in ("achievements", "unlockedAchievements", "logros"):
                val = udata.get(fieldname)
                if not val:
                    continue
                if isinstance(val, list):
                    for item in val:
                        if isinstance(item, str):
                            rows.append(_row_for_unlock(uid, item, catalog))
                            diag["field_array"] += 1
                        elif isinstance(item, dict):
                            ach_id = (
                                item.get("id") or item.get("achievementId")
                                or item.get("achievement_id")
                            )
                            ts = (item.get("unlockedAt") or item.get("fecha")
                                  or item.get("timestamp"))
                            rows.append(_row_for_unlock(uid, ach_id, catalog,
                                unlocked_at=ts,
                                extra_title=item.get("title"),
                                extra_desc=item.get("description"),
                                extra_img=item.get("imageUrl")))
                            diag["field_array"] += 1
                elif isinstance(val, dict):
                    for ach_id, info in val.items():
                        ts = None
                        if isinstance(info, dict):
                            ts = (info.get("unlockedAt") or info.get("fecha")
                                  or info.get("timestamp"))
                        elif info is True:
                            ts = None
                        rows.append(_row_for_unlock(uid, ach_id, catalog,
                                                    unlocked_at=ts))
                        diag["field_dict"] += 1
        except Exception as e:
            print("[achievements] error en user " + str(uid)[:8] + ": " + str(e))

    diag_str = ", ".join(k + "=" + str(v) for k, v in diag.items())
    print("[achievements] " + str(len(rows)) + " logros leidos (" + diag_str + ")")
    return pd.DataFrame(rows)


def fetch_encuestas(db, collection_name="users"):
    """
    Lee respuestas de encuesta desde users/{uid}/encuestas/respuestas.
    Solo procesa usuarios con encuestaCompleta=True en su doc raiz.
    """
    rows = []
    try:
        for user_doc in db.collection(collection_name).stream():
            uid = user_doc.id
            data = user_doc.to_dict() or {}
            if not (data.get("encuestaCompleta") or data.get("encuestaCompletada")):
                continue
            try:
                enc_ref = (
                    db.collection(collection_name)
                    .document(uid)
                    .collection("encuestas")
                    .document("respuestas")
                )
                enc_doc = enc_ref.get()
                if not enc_doc.exists:
                    continue
                enc_data = enc_doc.to_dict() or {}
                respuestas = enc_data.get("respuestas", [])
                row = {
                    "user_id": uid,
                    "dispositivo": enc_data.get("dispositivo", ""),
                    "fecha_encuesta": _convert_timestamp(enc_data.get("fechaCompletado")),
                }
                for resp in sorted(respuestas, key=lambda r: r.get("preguntaId", 0) if isinstance(r, dict) else 0):
                    if not isinstance(resp, dict):
                        continue
                    pid = resp.get("preguntaId")
                    if pid is None:
                        continue
                    # Extraer valor segun tipo — sin usar "or" para no perder False/0
                    rt  = resp.get("respuestaTexto")
                    rsn = resp.get("respuestaSiNo")
                    rn  = resp.get("respuestaNumero")
                    ve  = resp.get("valorEscala")      # preguntas tipo ESCALA (1-7)
                    os_ = resp.get("opcionSeleccionada")
                    oss = resp.get("opcionesSeleccionadas") or []
                    if rt is not None:
                        val = str(rt)
                    elif rsn is not None:
                        val = "Si" if rsn else "No"
                    elif rn is not None:
                        val = rn
                    elif ve is not None:
                        val = ve
                    elif os_ is not None:
                        val = str(os_)
                    elif oss:
                        val = ", ".join(str(x) for x in oss)
                    else:
                        val = None
                    row["pregunta_" + str(pid)] = val
                rows.append(row)
            except Exception as e:
                print("[encuestas] error uid " + str(uid) + ": " + str(e))
    except Exception as e:
        print("[encuestas] error general: " + str(e))
        return pd.DataFrame()
    print("[encuestas] " + str(len(rows)) + " encuestas leidas")
    return pd.DataFrame(rows)
