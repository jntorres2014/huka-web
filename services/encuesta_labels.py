"""
Mapeo de preguntas de encuesta: preguntaId -> texto y metadatos.
Extraido de PreguntasEncuesta.kt de la app Android.
"""

PREGUNTAS = {
    1:  {"texto": "Ano de nacimiento",           "tipo": "numero"},
    2:  {"texto": "Genero",                       "tipo": "opcion"},
    3:  {"texto": "Edad al comenzar a pescar",    "tipo": "numero"},
    4:  {"texto": "Socio de club de pesca",       "tipo": "si_no"},
    5:  {"texto": "Participo en concursos",       "tipo": "si_no"},
    6:  {"texto": "Habilidad como pescador (1-7)", "tipo": "escala"},
    7:  {"texto": "Expectativa: pieza trofeo (1-7)", "tipo": "escala"},
    8:  {"texto": "Expectativa: gran cantidad (1-7)", "tipo": "escala"},
    9:  {"texto": "Importancia del consumo (1-7)", "tipo": "escala"},
    10: {"texto": "Amistades vinculadas a pesca", "tipo": "si_no"},
    11: {"texto": "Percepcion: pasa mucho tiempo pescando", "tipo": "si_no"},
    12: {"texto": "Pesca es actividad favorita",  "tipo": "si_no"},
}


def label(pregunta_id: int) -> str:
    """Devuelve el texto corto de la pregunta, o 'Pregunta N' si no existe."""
    p = PREGUNTAS.get(pregunta_id)
    return p["texto"] if p else "Pregunta " + str(pregunta_id)


def col_label(col_name: str) -> str:
    """Convierte 'pregunta_N' al texto de la pregunta. Pasa otros nombres sin cambio."""
    if col_name.startswith("pregunta_"):
        try:
            pid = int(col_name.split("_", 1)[1])
            return label(pid)
        except (ValueError, IndexError):
            pass
    return col_name
