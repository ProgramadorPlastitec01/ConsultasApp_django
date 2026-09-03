"""
Cifrado de la lista de clientes por producto (Fernet), misma clave
CLIENTES_KEY que ya usa clientes.py en Flask.

Decision de la Fase 2 (ver PENDIENTES.md): se MANTIENE el cifrado a nivel de
aplicacion aunque el dato ahora viva en PostgreSQL (con sus propios
controles de acceso por rol), en vez de retirarlo por considerarlo
redundante. Razon: el cifrado protege contra un riesgo DISTINTO al control
de acceso de la base -- un backup o dump de la base, una consulta ad-hoc con
un rol de lectura mas amplio del previsto, o acceso de un DBA/tercero no
autorizado especificamente para ver la relacion producto->cliente, seguirian
exponiendo el dato en texto plano si no estuviera cifrado. El desarrollador
original ya trato este dato como "informacion sensible" (ver clientes.py);
esta migracion no reduce esa proteccion sin una decision de negocio
explicita en sentido contrario.

Cambio respecto a Flask: alla se cifraba el archivo COMPLETO (un solo token
Fernet para todo clientes.dat); aqui se cifra la lista de clientes POR FILA
(un token por producto) -- granularidad mas fina, natural en una tabla, y
evita re-cifrar todo el dataset para modificar un solo producto.

`cod` y `nombre` NO se cifran (no son el dato sensible -- el codigo de
producto y su nombre ya son visibles en cualquier consulta a Factory; lo
sensible es EXCLUSIVAMENTE la lista de clientes).
"""
import json

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


class CifradoClientesError(Exception):
    """Error controlado: falta CLIENTES_KEY, o el valor cifrado es invalido."""


def _fernet():
    if not settings.CLIENTES_KEY:
        raise CifradoClientesError(
            "Falta la variable CLIENTES_KEY en el entorno (.env)."
        )
    clave = settings.CLIENTES_KEY
    try:
        return Fernet(clave.encode("utf-8") if isinstance(clave, str) else clave)
    except (ValueError, TypeError) as exc:
        raise CifradoClientesError(
            "CLIENTES_KEY no es una clave Fernet valida."
        ) from exc


def cifrar_clientes(lista_clientes):
    """Cifra una lista de nombres de cliente -> bytes para guardar en
    ProductoCliente.clientes_cifrado."""
    payload = json.dumps(list(lista_clientes or []), ensure_ascii=False).encode("utf-8")
    return _fernet().encrypt(payload)


def descifrar_clientes(datos_cifrados):
    """Descifra bytes de ProductoCliente.clientes_cifrado -> lista de
    nombres de cliente."""
    if not datos_cifrados:
        return []
    try:
        plano = _fernet().decrypt(bytes(datos_cifrados))
        return json.loads(plano.decode("utf-8"))
    except InvalidToken as exc:
        raise CifradoClientesError(
            "No se pudo descifrar la lista de clientes: la clave CLIENTES_KEY "
            "no corresponde a este dato, o el dato esta danado."
        ) from exc
