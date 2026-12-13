"""
Script para contar y explorar usuarios en Firebase.
Ejecutar desde la carpeta huka_web:
  python contar_usuarios_firebase.py
"""
import os
import sys

# Asegura que importa desde la carpeta del proyecto
sys.path.insert(0, os.path.dirname(__file__))

import firebase_admin
from firebase_admin import credentials, firestore

CRED_PATH = os.path.join(os.path.dirname(__file__), "pesca-huka-firebase-adminsdk-fbsvc-b383f8ee00.json")

if not os.path.exists(CRED_PATH):
    print("ERROR: No se encontró el archivo de credenciales:", CRED_PATH)
    sys.exit(1)

# Inicializar Firebase (evitar reinicializar si ya está)
if not firebase_admin._apps:
    cred = credentials.Certificate(CRED_PATH)
    firebase_admin.initialize_app(cred)

db = firestore.client()

print("Conectando a Firebase...")
docs = list(db.collection("users").stream())
print(f"\n✅ Total de documentos en 'users': {len(docs)}\n")

if docs:
    print("--- Campos encontrados en el primer documento ---")
    first = docs[0].to_dict()
    if first:
        for k, v in first.items():
            print(f"  {k}: {repr(v)}")
    else:
        print("  (documento vacío — sin campos)")

    print("\n--- Vista rápida de todos los usuarios ---")
    print(f"{'ID':<30} {'displayName':<25} {'email'}")
    print("-" * 80)
    for doc in docs:
        data = doc.to_dict() or {}
        uid = doc.id
        name = data.get("displayName") or data.get("display_name") or data.get("name") or "(sin nombre)"
        email = data.get("email") or "(sin email)"
        print(f"{uid:<30} {name:<25} {email}")
else:
    print("La colección 'users' está vacía.")
