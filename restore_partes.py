"""
Ejecutar UNA SOLA VEZ con la app DETENIDA para restaurar partes soft-deleted.
Uso: python restore_partes.py
"""
import sqlite3, os

DB = os.path.join(os.path.dirname(__file__), "data", "huka.db")
conn = sqlite3.connect(DB)
cur = conn.cursor()

cur.execute("SELECT COUNT(*) FROM partes_pesca_local WHERE is_deleted=1")
count = cur.fetchone()[0]
print(f"Partes soft-deleted a restaurar: {count}")

cur.execute("UPDATE partes_pesca_local SET is_deleted=0, deleted_at=NULL WHERE is_deleted=1")
conn.commit()
print(f"Restaurados: {cur.rowcount}")

cur.execute("SELECT COUNT(*) FROM partes_pesca_local WHERE is_deleted=0")
print(f"Partes activos ahora: {cur.fetchone()[0]}")
conn.close()
