"""
Almacenamiento del mapeo código (2A10) -> uso/detalle, en usos.json.

Espejo del patrón de clientes.py (portalocker + escritura atómica), pero SIN
cifrado: el "uso" de un código de producto (p. ej. "Bolsa 300mL") no es
información sensible, a diferencia de la relación producto->cliente.

Se espera que esta lista CREZCA con nuevos códigos 2A10 a futuro, por eso es
un mapeo administrable (/admin/usos) y no una tabla hardcodeada en el código.

Clave = sufijo numérico de 4 dígitos del código completo de producto (p. ej.
de "2A10008047" se extrae "8047"). Estructura (en memoria):
    { "8047": { "uso": "Bolsa 500mL", "detalle": "2 rollos de 220mm" }, ... }

usos.json vive junto a este módulo (fuera de /static, no es público), igual
que clientes.dat.
"""
import json
import os
import re
import tempfile

import portalocker

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USOS_JSON = os.path.join(BASE_DIR, "usos.json")
LOCK_FILE = USOS_JSON + ".lock"
LOCK_TIMEOUT = 10  # segundos

_SUFIJO_PATRON = re.compile(r"(\d{4})$")


class UsosError(Exception):
    """Error controlado del mapeo de usos (archivo corrupto/no legible)."""


def _escribir_sin_lock(datos):
    """Escribe usos.json de forma atómica (temporal + os.replace)."""
    contenido = json.dumps(datos, ensure_ascii=False, indent=2).encode("utf-8")
    directorio = os.path.dirname(USOS_JSON)
    fd, tmp = tempfile.mkstemp(dir=directorio, prefix=".usos_", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(contenido)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, USOS_JSON)  # atómico en el mismo sistema de archivos
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def _leer_sin_lock():
    """
    Devuelve el dict de usos.json. Si el archivo no existe, lo inicializa
    vacío. Lanza UsosError si el contenido no es un JSON válido.
    """
    if not os.path.exists(USOS_JSON):
        _escribir_sin_lock({})
        return {}
    try:
        with open(USOS_JSON, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise UsosError("usos.json no contiene un JSON válido.") from exc


def cargar_usos():
    """Devuelve el dict de usos (lectura bajo lock)."""
    with portalocker.Lock(LOCK_FILE, "a", timeout=LOCK_TIMEOUT):
        return _leer_sin_lock()


def guardar_usos(datos):
    """Reemplaza por completo el mapeo (escritura bajo lock)."""
    with portalocker.Lock(LOCK_FILE, "a", timeout=LOCK_TIMEOUT):
        _escribir_sin_lock(datos)


def modificar_usos(mutador):
    """
    Read-modify-write atómico: bajo un único lock lee el dict, aplica
    mutador(dict) in place y lo guarda. El mutador puede lanzar ValueError
    para abortar sin guardar. Devuelve lo que retorne el mutador.
    """
    with portalocker.Lock(LOCK_FILE, "a", timeout=LOCK_TIMEOUT):
        datos = _leer_sin_lock()
        resultado = mutador(datos)
        _escribir_sin_lock(datos)
        return resultado


def sufijo_codigo(codigo_completo):
    """
    Extrae el sufijo numérico de 4 dígitos de un código completo (p. ej.
    "2A10008047" -> "8047"). Devuelve None si el código no termina en 4
    dígitos (no debería pasar para 2A10, pero no se fuerza).
    """
    m = _SUFIJO_PATRON.search(str(codigo_completo or ""))
    return m.group(1) if m else None


def obtener_uso(codigo_completo):
    """
    Devuelve el dict {"uso":..., "detalle":...} mapeado para `codigo_completo`
    (vía su sufijo de 4 dígitos), o None si no hay entrada. Solo lectura;
    no lanza UsosError -- si el archivo no es legible, se propaga hacia quien
    llama para que decida cómo degradar (igual criterio que ClientesError).
    """
    sufijo = sufijo_codigo(codigo_completo)
    if sufijo is None:
        return None
    return cargar_usos().get(sufijo)
