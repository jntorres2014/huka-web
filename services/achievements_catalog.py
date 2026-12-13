"""
Catalogo de achievements (logros) de Huka.

Esto es un MIRROR del archivo `AchievementCatalog.kt` de la app Android.
La app Android NO persiste el catalogo en Firestore (solo persiste los
IDs desbloqueados por usuario en `users/{uid}/unlocked_achievements`).
Por eso aca mantenemos una copia con titulos y descripciones para que la
web pueda mostrar nombres legibles en lugar de IDs crudos.

Si en Android se agrega/quita un logro, hay que reflejarlo aca tambien.
Categorias: EVENTOS, ESPECIES, HORARIOS, ESPECIALES.
"""

ACHIEVEMENTS_CATALOG = {
    # === EVENTOS ESTACIONALES ===
    "pescador_navideño": {
        "title": "Pescador Navideño",
        "description": "Pescaste durante las fiestas navideñas (24-31 dic)",
        "category": "EVENTOS",
    },
    "pescador_año_nuevo": {
        "title": "Pescador de Año Nuevo",
        "description": "Empezaste el año pescando (1-7 enero)",
        "category": "EVENTOS",
    },
    "regalo_de_reyes": {
        "title": "Regalo de Reyes",
        "description": "Pescaste el día de Reyes Magos",
        "category": "EVENTOS",
    },
    "pescador_invernal": {
        "title": "Pescador Invernal",
        "description": "Desafiaste el frío del invierno argentino",
        "category": "EVENTOS",
    },
    "pescador_primaveral": {
        "title": "Pescador Primaveral",
        "description": "Aprovechaste la primavera para pescar",
        "category": "EVENTOS",
    },

    # === ESPECIES ===
    "variedad_es_vida": {
        "title": "La Variedad es Vida",
        "description": "Pescaste 5 especies diferentes en un parte",
        "category": "ESPECIES",
    },
    "rey_del_rio": {
        "title": "Rey del Río",
        "description": "Pescaste 5+ dorados en una jornada",
        "category": "ESPECIES",
    },
    "cazador_de_dorados": {
        "title": "Cazador de Dorados",
        "description": "Registraste tu primer dorado",
        "category": "ESPECIES",
    },
    "amigo_del_surubi": {
        "title": "Amigo del Surubí",
        "description": "Pescaste el gigante del río",
        "category": "ESPECIES",
    },
    "pejerreyes_master": {
        "title": "Maestro del Pejerrey",
        "description": "Pescaste 10 o más pejerreyes",
        "category": "ESPECIES",
    },

    # === HORARIOS ===
    "madrugador": {
        "title": "Madrugador",
        "description": "Pescaste antes del amanecer (5-7 AM)",
        "category": "HORARIOS",
    },
    "pescador_nocturno": {
        "title": "Pescador Nocturno",
        "description": "Pescaste después del atardecer (19-23 hs)",
        "category": "HORARIOS",
    },
    "noctambulo": {
        "title": "Noctámbulo Extremo",
        "description": "Pescaste de madrugada (0-4 AM)",
        "category": "HORARIOS",
    },

    # === PESCADEX (colección de especies via Pescadex) ===
    "pescadex_primer_pez": {
        "title": "Primer Pez",
        "description": "Tu primera especie en el Pescadex",
        "category": "ESPECIES",
    },
    "pescadex_explorador": {
        "title": "Explorador del Pescadex",
        "description": "Capturaste 5 especies diferentes",
        "category": "ESPECIES",
    },
    "pescadex_coleccionista": {
        "title": "Coleccionista",
        "description": "10 especies diferentes en tu Pescadex",
        "category": "ESPECIES",
    },
    "pescadex_especialista": {
        "title": "Especialista",
        "description": "15 especies diferentes en tu Pescadex",
        "category": "ESPECIES",
    },
    "pescadex_maestro": {
        "title": "Maestro Pescador",
        "description": "20 especies diferentes en tu Pescadex",
        "category": "ESPECIES",
    },
    "pescadex_cazador_raros": {
        "title": "Cazador de Raros",
        "description": "Capturaste al menos una especie rara",
        "category": "ESPECIES",
    },
    "pescadex_cazador_epicos": {
        "title": "Cazador Épico",
        "description": "Capturaste al menos una especie épica o legendaria",
        "category": "ESPECIES",
    },
    "pescadex_completista": {
        "title": "Completista",
        "description": "Capturaste 30 especies diferentes",
        "category": "ESPECIES",
    },

    # === ESPECIALES (iniciación, hitos, exploración) ===
    "mi_primer_parte": {
        "title": "Mi Primer Parte",
        "description": "¡Bienvenido a Huka! Creaste tu primer reporte de pesca",
        "category": "ESPECIALES",
    },
    "solo_un_pez": {
        "title": "Solo Un Pez",
        "description": "No pescaste nada... bueno, casi nada",
        "category": "ESPECIALES",
    },
    "zapatero_wade": {
        "title": "Zapatero Wade",
        "description": "¡No tuviste suerte hoy, espero esto te ayude la próxima!",
        "category": "ESPECIALES",
    },
    "pesca_abundante": {
        "title": "Pesca Abundante",
        "description": "¡Pescaste 10 o más peces en una salida!",
        "category": "ESPECIALES",
    },
    "explorador": {
        "title": "Explorador",
        "description": "Compartiste la ubicación de tu pesca",
        "category": "ESPECIALES",
    },
    # Desbloqueado por AchievementsChecker cuando el parte incluye al menos una foto.
    # No aparece en AchievementCatalog.kt (bug en la app Android), pero sí se
    # persiste en Firestore — lo incluimos para mostrar título legible en el dashboard.
    "primera_foto": {
        "title": "Primera Foto",
        "description": "Adjuntaste una foto en tu parte de pesca",
        "category": "ESPECIALES",
    },
}


def lookup(achievement_id: str):
    """Devuelve el dict del logro o None si el id no esta en el catalogo."""
    return ACHIEVEMENTS_CATALOG.get(achievement_id)
