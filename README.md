   # Huka Web — Dashboard Flask

App web en Flask que se conecta a Firestore (proyecto `pesca-huka`) y muestra los datos de **partes de pesca**, **especies** y **encuestas** en un dashboard con login, tablas filtrables, gráficos y exportación a Excel/CSV.

Reemplaza al script `unificado3.py` (Streamlit) reusando toda la lógica de extracción.

## Estructura

```
huka_web/
├── app.py                  # entry point Flask
├── config.py               # config (lee .env)
├── extensions.py           # db + login_manager
├── models.py               # User (SQLAlchemy)
├── requirements.txt
├── .env.example
├── pesca-huka-firebase-adminsdk-...json   # credenciales (NO commitear)
├── data/                   # SQLite con usuarios
├── exports/                # exports temporales
├── routes/
│   ├── auth.py             # /login /logout
│   ├── admin.py            # /admin/usuarios (alta, clave, baja) e inspector Firestore
│   └── dashboard.py        # /dashboard /partes /especies /api/* /export/*
├── services/
│   └── firebase_service.py # conexión + parsers + cache
├── templates/              # Jinja2 (Bootstrap 5)
└── static/css/styles.css
```

## Cómo levantarlo

1. Crear y activar un virtualenv (podés reusar `env_huka` del proyecto viejo o uno nuevo):

   ```powershell
   cd C:\Users\Jony\Documents\huka_web
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

2. Instalar dependencias:

   ```powershell
   pip install -r requirements.txt
   ```

3. Copiar el archivo de variables de entorno:

   ```powershell
   copy .env.example .env
   ```

   Editá `.env` y por lo menos cambiá `SECRET_KEY` por una clave aleatoria larga.

4. Asegurate de que `pesca-huka-firebase-adminsdk-fbsvc-b383f8ee00.json` esté en la raíz (ya se copió desde `huka_excel`).

5. Levantar el server:

   ```powershell
   python app.py
   ```

   Abrí http://127.0.0.1:5000 en el navegador.

## Primer uso

La app tiene un único rol: **administrador**. No hay registro público; las cuentas se crean desde la terminal o desde `/admin/usuarios`.

1. Crear la primera cuenta:

   ```powershell
   python crear_admin.py
   ```

   (Si venís de una versión con roles, ejecutá antes `python migrar_solo_admin.py`.)
2. Iniciar sesión.
3. El dashboard muestra:
   - **KPIs**: partes totales, capturas, usuarios activos, especies distintas.
   - **Gráficos**: top especies, partes por mes, por zona, por día de la semana.
   - **Tabla de partes** filtrable y buscable (DataTables).
   - **Tabla de especies** con resumen + detalle.
   - **Encuestas** con todas las preguntas tipo `pregunta_X`.
4. El menú **Exportar** baja todo o por dataset a `.xlsx` / `.csv`.
5. El botón **Refrescar** invalida la caché y vuelve a leer de Firestore.

## Caché

Los datos se cachean `FIRESTORE_CACHE_SECONDS` segundos (por defecto 120) para no golpear Firestore en cada request. Tocá **Refrescar** o pegale a `POST /api/refresh` para invalidar.

## Endpoints principales

| Endpoint                       | Método | Descripción                              |
|--------------------------------|--------|------------------------------------------|
| `/login`, `/logout`            | GET/POST | Autenticación                          |
| `/dashboard`                   | GET    | Vista principal con KPIs y charts        |
| `/partes`                      | GET    | Tabla de partes                          |
| `/especies`                    | GET    | Resumen + detalle de especies            |
| `/encuestas`                   | GET    | Tabla de encuestas                       |
| `/api/charts`                  | GET    | Datos agregados (JSON) para los gráficos |
| `/api/partes`                  | GET    | Listado completo de partes (JSON)        |
| `/api/especies`                | GET    | Detalle + resumen (JSON)                 |
| `/api/encuestas`               | GET    | Encuestas (JSON)                         |
| `/api/refresh`                 | POST   | Limpia la caché                          |
| `/export/all.xlsx`             | GET    | Excel con todas las hojas                |
| `/export/<dataset>.<fmt>`      | GET    | dataset ∈ {partes,especies,resumen,encuestas} · fmt ∈ {xlsx,csv} |

## Producción

Para producción reemplazá `app.run` por gunicorn / waitress. En Windows, lo más fácil:

```powershell
pip install waitress
waitress-serve --host=0.0.0.0 --port=8080 app:app
```

Y poní `FLASK_DEBUG=0` y un `SECRET_KEY` largo en el `.env`.
