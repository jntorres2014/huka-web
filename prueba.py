import firebase_admin
from firebase_admin import credentials, firestore

cred = credentials.Certificate("pesca-huka-firebase-adminsdk-fbsvc-b383f8ee00.json")
firebase_admin.initialize_app(cred)

db = firestore.client()

docs = db.collection("perfil").stream()

for doc in docs:
    print(doc.id, doc.to_dict())