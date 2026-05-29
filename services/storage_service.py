"""
Proxy de imagenes de Firebase Storage.

El bucket usa URLs gs://, que el navegador no puede cargar directo. Esta capa
descarga las imagenes con la SDK de firebase-admin (que tiene acceso completo
via el service account) y las cachea en memoria para servirlas a los clientes.
"""
from __future__ import annotations

import threading
import time
from typing import Optional, Tuple

# Cache en memoria: id -> (timestamp, content_type, bytes)
_cache = {}
_lock = threading.Lock()
_TTL_SECONDS = 60 * 60  # 1 hora
_DEFAULT_BUCKET = "pesca-huka.firebasestorage.app"

# Posibles paths donde puede vivir la imagen del logro.
# El catalogo dice "images/<id>.png" pero en el bucket aparece directo en la
# raiz tambien, asi que probamos varias extensiones y prefijos.
_PATH_PATTERNS = [
    "{id}.png", "{id}.jpg", "{id}.jpeg", "{id}.webp",
    "images/{id}.png", "images/{id}.jpg", "images/{id}.jpeg",
    "achievements/{id}.png", "achievements/{id}.jpg",
]

_CONTENT_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg", ".webp": "image/webp",
}


def _content_type_from_path(p: str) -> str:
    p = p.lower()
    for ext, ct in _CONTENT_TYPES.items():
        if p.endswith(ext):
            return ct
    return "image/png"


def _parse_gs(url: str):
    """gs://bucket/path -> (bucket, path). Devuelve (None, None) si no aplica."""
    if not url or not url.startswith("gs://"):
        return None, None
    rest = url[5:]
    if "/" not in rest:
        return None, None
    bucket, path = rest.split("/", 1)
    return bucket, path


def _try_download(bucket_name: str, path: str) -> Optional[bytes]:
    try:
        from firebase_admin import storage
        bucket = storage.bucket(bucket_name)
        blob = bucket.blob(path)
        if blob.exists():
            return blob.download_as_bytes()
    except Exception as e:
        print(f"[storage] error fetching {bucket_name}/{path}: {e}")
    return None


def get_achievement_image(achievement_id: str, gs_url: Optional[str] = None) -> Optional[Tuple[str, bytes]]:
    """
    Devuelve (content_type, bytes) o None si no se encontro la imagen.
    Estrategia:
      1) Si gs_url apunta a algo, intenta ese path exacto.
      2) Si no, prueba varios patrones tipicos con achievement_id en el bucket default.
    Usa cache en memoria (TTL 1h) para no descargar la misma imagen multiples veces.
    """
    if not achievement_id and not gs_url:
        return None

    cache_key = (achievement_id or "") + "|" + (gs_url or "")
    now = time.time()
    with _lock:
        cached = _cache.get(cache_key)
        if cached and (now - cached[0]) < _TTL_SECONDS:
            return cached[1], cached[2]

    # 1) Si tenemos gs_url, intentar exactamente ese path
    if gs_url:
        bucket_name, path = _parse_gs(gs_url)
        if bucket_name and path:
            data = _try_download(bucket_name, path)
            if data:
                ct = _content_type_from_path(path)
                with _lock:
                    _cache[cache_key] = (now, ct, data)
                return ct, data

    # 2) Probar patrones con achievement_id en el bucket default
    if achievement_id:
        for pat in _PATH_PATTERNS:
            path = pat.format(id=achievement_id)
            data = _try_download(_DEFAULT_BUCKET, path)
            if data:
                ct = _content_type_from_path(path)
                with _lock:
                    _cache[cache_key] = (now, ct, data)
                return ct, data

    return None


def invalidate_image_cache():
    with _lock:
        _cache.clear()
