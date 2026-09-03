"""Seleccion de tabla Kardex por fecha y deteccion de fila de desperdicio."""
import re
from datetime import date


KARDEX_TABLAS = ("Kardex", "KardexA", "Kardexhi")
KARDEX_TABLAS_VALIDAS = set(KARDEX_TABLAS)


def _tabla_kardex_por_fecha(fecha_t, hoy=None):
    """
    Resuelve en cuál de las tres tablas Kardex está una OP farmacéutica, según
    su FECHA_T (fecha de TÉRMINO; FECHA_I NO sirve para esto), relativa a la
    fecha actual — las tres particionan por antigüedad (validado con datos
    reales: OP 461221 FECHA_T=2026-07-06 -> "Kardex"; OP 445393
    FECHA_T=2025-12-22 -> "Kardexhi"):

        mismo año y mismo mes que hoy   -> "Kardex"
        mismo año, mes ANTERIOR a hoy   -> "KardexA"
        año ANTERIOR a hoy              -> "Kardexhi"

    Se compara contra la fecha actual en cada ejecución (nunca un valor
    fijo). Devuelve None si fecha_t es nula o si no encaja en ninguna de las
    tres ventanas (p. ej. una fecha futura, que no debería darse en una OP ya
    terminada) — la orden queda "sin cálculo" con alerta, sin reventar.
    `hoy` es inyectable para pruebas; por defecto date.today().
    """
    if fecha_t is None:
        return None
    if hoy is None:
        hoy = date.today()
    if fecha_t.year == hoy.year and fecha_t.month == hoy.month:
        return "Kardex"
    if fecha_t.year == hoy.year and fecha_t.month < hoy.month:
        return "KardexA"
    if fecha_t.year < hoy.year:
        return "Kardexhi"
    return None

# Detecta si un movimiento Kardex es una fila de desperdicio: su campo DES,
# ya normalizado con strip() (tolera espacios al inicio/fin del dato crudo),
# EMPIEZA con "DES X" (ancla ^ sobre el texto normalizado — a diferencia de
# NOTA_DESPERDICIO_PATRONES que busca en cualquier posición, aquí NUNCA se
# detecta "DES X" en mitad de otro texto). No se filtra por COD: la selección
# es por el contenido de DES, la orden puede tener filas de todo tipo en
# Kardex.
FILA_DESPERDICIO_PATRON = re.compile(r"^DES\s*X", re.IGNORECASE)


def _es_fila_desperdicio(des):
    """True si el campo DES (normalizado con strip()) de un movimiento Kardex
    es una fila de desperdicio."""
    return bool(des) and bool(FILA_DESPERDICIO_PATRON.match(str(des).strip()))
