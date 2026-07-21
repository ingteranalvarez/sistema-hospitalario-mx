"""Normalización de nombres humanos para médicos, pacientes y usuarios.

Reglas:
- Trim + colapsa espacios múltiples a uno solo.
- Cada palabra inicia con mayúscula, el resto en minúscula.
- Partículas españolas (de/la/los/del/y/e/...) en minúscula salvo al inicio.
- Preserva acentos y ñ tal cual (UTF-8).
- Idempotente: aplicar dos veces da el mismo resultado.

Casos:
    "ANA MARIA PEREZ LOPEZ"              → "Ana Maria Perez Lopez"
    "DE LA ROSA BARRERA"                 → "De la Rosa Barrera"
    "  martin   andrade  "               → "Martin Andrade"
    "ma. eugenia"                        → "Ma. Eugenia"
"""

_LOWER_PARTICLES = {
    'de', 'del', 'la', 'las', 'los', 'el',
    'y', 'e',
    'da', 'das', 'do', 'dos',
    'van', 'von', 'der',
}


def normalize_name(s):
    """Normaliza un nombre humano. None / vacío → devuelve tal cual."""
    if s is None:
        return None
    s = ' '.join(s.split())
    if not s:
        return s
    out = []
    for i, w in enumerate(s.split()):
        lw = w.lower()
        if i > 0 and lw in _LOWER_PARTICLES:
            out.append(lw)
        else:
            out.append(lw[0].upper() + lw[1:])
    return ' '.join(out)
