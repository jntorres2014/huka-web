"""
Servicio de sincronizacion Firebase -> PostgreSQL local.

Flujo:
  1. Al arrancar la app, init_sync() corre la primera sync de inmediato.
  2. Cada 12 horas repite automaticamente (via threading.Timer).
  3. El boton "Refrescar" del dashboard llama trigger_sync("manual").

La sync es idempotente: upsert por primary key.
Los partes borrados en Firebase se marcan con is_deleted=True (soft-delete).
"""
from __future__ import annotations

import threading
import traceback
from datetime import datetime, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from flask import Flask

_app_ref = None
_cred_path: str = ""
_timer = None
_timer_lock = threading.Lock()
_sync_lock = threading.Lock()
_SYNC_INTERVAL_SECONDS = 12 * 60 * 60  # 12 horas

# Estado de la sync (leido por /api/sync/status)
_sync_running: bool = False
last_sync_status: dict = {}


# ---------------------------------------------------------------------------
# API publica
# ---------------------------------------------------------------------------

def init_sync(app, cred_path: str) -> None:
    """Llamar una vez desde app.py despues de create_app().
    delay=0 -> la primera sync corre de inmediato en background.
    """
    global _app_ref, _cred_path
    _app_ref = app
    _cred_path = cred_path
    _schedule_next(triggered_by="startup", delay=0)


def trigger_sync(triggered_by: str = "manual") -> dict:
    """Trigger manual (boton Refrescar). Devuelve el estado resultante."""
    if _sync_running:
        return {"ok": False, "msg": "Sync ya en progreso"}
    _cancel_current_timer()
    _schedule_next(triggered_by=triggered_by, delay=0)
    return {"ok": True, "triggered_by": triggered_by}


def get_last_status() -> dict:
    status = last_sync_status.copy()
    status["running"] = _sync_running
    return status


# ---------------------------------------------------------------------------
# Scheduler interno
# ---------------------------------------------------------------------------

def _cancel_current_timer() -> None:
    global _timer
    with _timer_lock:
        if _timer is not None:
            _timer.cancel()
            _timer = None


def _schedule_next(triggered_by: str = "schedule", delay=None) -> None:
    global _timer
    if delay is None:
        delay = _SYNC_INTERVAL_SECONDS

    def _fire():
        _run_sync(triggered_by)
        _schedule_next(triggered_by="schedule")

    with _timer_lock:
        _timer = threading.Timer(delay, _fire)
        _timer.daemon = True
        _timer.start()


# ---------------------------------------------------------------------------
# Ejecucion de la sync
# ---------------------------------------------------------------------------

def _run_sync(triggered_by: str) -> None:
    """Wrapper que inyecta el app context de Flask para poder usar SQLAlchemy."""
    global _sync_running
    if _app_ref is None:
        print("[sync] ERROR: init_sync() no fue llamado antes de _run_sync()")
        return
    # Adquirir el lock de forma NO-bloqueante: si ya hay una sync corriendo, salir.
    # Antes el lock se soltaba inmediatamente despues de setear el flag, permitiendo
    # que dos syncs corran al mismo tiempo y compitan por SQLite -> "database is locked".
    if not _sync_lock.acquire(blocking=False):
        print("[sync] Otra sync en progreso, omitiendo ({}).".format(triggered_by))
        return
    _sync_running = True
    try:
        with _app_ref.app_context():
            _do_sync(triggered_by)
    finally:
        _sync_running = False
        _sync_lock.release()


def _do_sync(triggered_by: str) -> None:
    """Lee de Firebase y escribe en PostgreSQL. Idempotente (upsert + soft-delete)."""
    global last_sync_status

    from extensions import db
    from models import PartePescaDB, FirebaseUserDB, SyncLog
    from services.firebase_service import fetch_partes, fetch_users, fetch_encuestas, get_db

    log = SyncLog(
        started_at=datetime.now(timezone.utc),
        status="running",
        triggered_by=triggered_by,
        partes_synced=0,
        users_synced=0,
    )
    db.session.add(log)
    db.session.commit()

    try:
        firestore_db = get_db(_cred_path)

        # ---- Partes de pesca ----
        results_partes, _ = fetch_partes(firestore_db)
        partes_count = 0

        is_pg = db.engine.dialect.name == "postgresql"
        if is_pg:
            from sqlalchemy.dialects.postgresql import insert as _insert
        else:
            from sqlalchemy.dialects.sqlite import insert as _insert

        for parte in results_partes:
            capturas = _extract_capturas(parte)
            try:
                lat = float(parte.get("ubicacion_latitud") or 0) or None
                lon = float(parte.get("ubicacion_longitud") or 0) or None
            except (ValueError, TypeError):
                lat = lon = None
            try:
                dur = float(parte.get("duracionHoras") or 0) or None
            except (ValueError, TypeError):
                dur = None

            import json as _json
            # IMPORTANTE: capturas y fotos se pasan como lista Python (NO json.dumps).
            # SQLAlchemy JSON type ya serializa al guardar; si pasamos un string
            # pre-serializado se produce doble codificacion y los datos no se leen bien.
            row = {
                "id":                parte["id"],
                "user_id":           parte.get("userId", ""),
                "fecha":             parte.get("fecha"),
                "hora_inicio":       parte.get("horaInicio"),
                "hora_fin":          parte.get("horaFin"),
                "duracion_horas":    dur,
                "cantidad_total":    _int_or(parte.get("cantidadTotal")),
                "cantidad_devuelta": _int_or(parte.get("cantidadDevuelta")),
                "tipo":              _str(parte.get("tipo")),
                "modalidad":         _str(parte.get("modalidad")),
                "canas":             _int_or(parte.get("canas")),
                "observaciones":     _str(parte.get("observaciones")),
                "ubicacion_nombre":  _str(parte.get("ubicacion_nombre")),
                "ubicacion_zona":    _str(parte.get("ubicacion_zona")),
                "ubicacion_latitud": lat,
                "ubicacion_longitud":lon,
                "user_email":        _str(parte.get("user_email")),
                "user_display_name": _str(parte.get("user_displayName")),
                "capturas":          capturas,           # lista Python directa
                "total_peces":       _int_or(parte.get("total_peces")),
                "device_modelo":     _str(parte.get("device_modelo")),
                "device_marca":      _str(parte.get("device_marca")),
                "device_android":    _str(parte.get("device_android")),
                "device_app":        _str(parte.get("device_app")),
                "fotos":             parte.get("fotos") or [],  # lista Python directa
                "estado":            _str(parte.get("estado")),
                "synced_at":         datetime.now(timezone.utc),
                "is_deleted":        False,
                "deleted_at":        None,
            }
            update_cols = {k: v for k, v in row.items() if k != "id"}
            stmt = _insert(PartePescaDB).values(**row)
            stmt = stmt.on_conflict_do_update(
                index_elements=["id"],
                set_=update_cols,
            )
            db.session.execute(stmt)
            partes_count += 1

            # Commit cada 10 partes para liberar el lock de SQLite rapidamente.
            # Evita que una sync grande bloquee las peticiones web por mucho tiempo.
            if partes_count % 10 == 0:
                db.session.commit()

        db.session.flush()

        # ---- Soft-delete: marcar partes que ya no estan en Firebase ----
        # GUARDIA DE SEGURIDAD: solo hacemos soft-delete si Firebase devolvio
        # al menos el 80% de los partes que tenemos localmente.
        # Si devuelve mucho menos, algo salio mal (red, cuota, etc.) y no borramos.
        deleted_count = 0
        local_active_count = (
            db.session.query(PartePescaDB)
            .filter(PartePescaDB.is_deleted == False)
            .count()
        )
        min_expected = max(1, int(local_active_count * 0.8))
        if partes_count < min_expected:
            print("[sync] WARNING: Firebase devolvio {} partes, DB tiene {} activos. "
                  "Omitiendo soft-delete por seguridad.".format(partes_count, local_active_count))
        else:
            firebase_ids = {p["id"] for p in results_partes}
            orphans = (
                db.session.query(PartePescaDB)
                .filter(PartePescaDB.is_deleted == False)
                .filter(PartePescaDB.id.notin_(firebase_ids))
                .all()
            )
            now_utc = datetime.now(timezone.utc)
            for orphan in orphans:
                orphan.is_deleted = True
                orphan.deleted_at = now_utc
                deleted_count += 1
            if deleted_count:
                print("[sync] soft-delete: {} partes ya no estan en Firebase".format(deleted_count))
        db.session.flush()

        # ---- Encuestas (indexadas por user_id para merge rapido) ----
        enc_df = fetch_encuestas(firestore_db)
        enc_by_user = {}
        if not enc_df.empty and "user_id" in enc_df.columns:
            for _, enc_row in enc_df.iterrows():
                uid = enc_row.get("user_id", "")
                if uid:
                    enc_by_user[uid] = {
                        k: _json_safe(v)
                        for k, v in enc_row.items()
                        if k != "user_id"
                    }

        # ---- Usuarios ----
        users_df = fetch_users(firestore_db)
        users_count = 0
        for _, row in users_df.iterrows():
            uid = row.get("userId", "")
            if not uid:
                continue
            obj = db.session.get(FirebaseUserDB, uid)
            if obj is None:
                obj = FirebaseUserDB(user_id=uid)
                db.session.add(obj)

            obj.display_name = _str(row.get("displayName"))
            obj.email = _str(row.get("email"))
            obj.photo_url = _str(row.get("photoUrl"))
            obj.bio = _str(row.get("bio"))
            obj.location_info = _str(row.get("location"))
            obj.encuesta_completa = bool(row.get("encuestaCompleta", False))
            obj.encuesta_json = enc_by_user.get(uid)
            obj.created_at = _to_dt(row.get("createdAt"))
            obj.last_login = _to_dt(row.get("lastLogin"))
            obj.synced_at = datetime.now(timezone.utc)
            users_count += 1

        db.session.flush()

        # ---- Cerrar log ----
        log.finished_at = datetime.now(timezone.utc)
        log.status = "success"
        log.partes_synced = partes_count
        log.users_synced = users_count
        db.session.commit()

        last_sync_status = {
            "status": "success",
            "finished_at": log.finished_at.isoformat(),
            "partes_synced": partes_count,
            "users_synced": users_count,
            "deleted_count": deleted_count,
            "triggered_by": triggered_by,
        }
        print("[sync] OK - {} partes, {} usuarios, {} soft-deleted ({})".format(
            partes_count, users_count, deleted_count, triggered_by))

    except Exception as exc:
        db.session.rollback()
        msg = str(exc)
        traceback.print_exc()
        try:
            log.finished_at = datetime.now(timezone.utc)
            log.status = "error"
            log.error_msg = msg[:2000]
            db.session.commit()
        except Exception:
            pass
        last_sync_status = {
            "status": "error",
            "error": msg,
            "triggered_by": triggered_by,
        }
        print("[sync] ERROR - {}".format(msg))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _extract_capturas(parte: dict) -> list:
    """Convierte las columnas pez_N_* en lista [{especie, cantidad, ...}]."""
    capturas = []
    for i in range(1, 50):
        key = "pez_" + str(i) + "_especie"
        if key not in parte:
            break
        prefix = "pez_" + str(i) + "_"
        capturas.append({
            "especie":   parte.get(prefix + "especie", ""),
            "cantidad":  parte.get(prefix + "cantidad", 0),
            "retenidos": parte.get(prefix + "retenidos", 0),
            "devueltos": parte.get(prefix + "devueltos", 0),
            "peso":      parte.get(prefix + "peso", ""),
        })
    return capturas


def _json_safe(val):
    """Convierte valores pandas no-serializables a tipos JSON nativos."""
    import math
    import pandas as pd
    if val is None:
        return None
    if isinstance(val, float) and math.isnan(val):
        return None
    if isinstance(val, pd.Timestamp):
        return val.isoformat() if not pd.isnull(val) else None
    if hasattr(val, "item"):          # numpy int/float scalars
        return val.item()
    return val


def _str(val):
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None


def _int_or(val, default=0):
    try:
        return int(val or 0)
    except (ValueError, TypeError):
        return default


def _to_dt(val):
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.replace(tzinfo=None) if val.tzinfo else val
    try:
        import pandas as pd
        ts = pd.Timestamp(val)
        if ts.tzinfo:
            ts = ts.tz_localize(None)
        return ts.to_pydatetime()
    except Exception:
        return None
