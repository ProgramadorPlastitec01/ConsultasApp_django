"""
Hasher de compatibilidad para autenticar, SIN resetear contrasenas, los
hashes scrypt que ya existen en usuarios.json (generados con
werkzeug.security.generate_password_hash, formato "scrypt:N:r:p$salt$hex").

Decision de la Fase 2 (ver PENDIENTES.md): en vez de reimplementar el
esquema scrypt de werkzeug con los parametros nativos de Django
(ScryptPasswordHasher usa un formato de string distinto), este hasher
delega la verificacion directamente en werkzeug.security.check_password_hash
-- la MISMA funcion que genero el hash original. Es la forma mas segura de
garantizar compatibilidad exacta: cero riesgo de una sutil diferencia de
parametros (dklen, orden de campos, etc.) entre dos implementaciones
distintas de scrypt.

Como se importa: el valor guardado en Usuario.password NO es el hash
werkzeug tal cual, sino con el prefijo "werkzeugscrypt$" antepuesto (p. ej.
"werkzeugscrypt$scrypt:32768:8:1$salt$hex...") -- asi Django
(identify_hasher, que parte el string por el PRIMER "$") lo enruta a este
hasher por su `algorithm`, sin ambiguedad con el formato nativo "scrypt$..."
de Django (ScryptPasswordHasher), que es distinto.

Ciclo de vida: este hasher NUNCA se usa para crear contrasenas nuevas (no es
el primero en PASSWORD_HASHERS). Tras el primer login exitoso de un usuario
importado, Django reemplaza automaticamente su hash por uno del formato
preferido (mecanismo estandar de Django: verify_password() marca
must_update=True apenas el algorithm no coincide con el preferido). Con el
tiempo, ningun usuario activo depende ya de este hasher -- se puede retirar
cuando se confirme que ya no hay hashes con el prefijo "werkzeugscrypt$" en
la base (util para cuando el "modo cuidadoso" quiera cerrar este capitulo).
"""
from django.contrib.auth.hashers import BasePasswordHasher, mask_hash
from werkzeug.security import check_password_hash, generate_password_hash

PREFIJO = "werkzeugscrypt$"


class WerkzeugScryptPasswordHasher(BasePasswordHasher):
    algorithm = "werkzeugscrypt"

    def encode(self, password, salt=None):
        # No se usa en el flujo normal (este hasher nunca es el preferido),
        # pero se implementa de forma funcional -- no un stub que reviente --
        # por si algun dia se llama explicitamente (p. ej. en un shell).
        return PREFIJO + generate_password_hash(password, method="scrypt")

    def decode(self, encoded):
        assert encoded.startswith(PREFIJO)
        hash_werkzeug = encoded[len(PREFIJO):]
        metodo, salt, hashval = hash_werkzeug.split("$", 2)
        return {
            "algorithm": self.algorithm,
            "hash": hashval,
            "salt": salt,
            "metodo": metodo,
        }

    def verify(self, password, encoded):
        hash_werkzeug = encoded[len(PREFIJO):]
        return check_password_hash(hash_werkzeug, password)

    def safe_summary(self, encoded):
        decoded = self.decode(encoded)
        return {
            "algorithm": decoded["algorithm"],
            "metodo werkzeug": decoded["metodo"],
            "salt": mask_hash(decoded["salt"]),
            "hash": mask_hash(decoded["hash"]),
        }

    def must_update(self, encoded):
        # Irrelevante en la practica: verify_password() ya fuerza
        # must_update=True porque el algorithm no coincide con el preferido
        # (ver docstring del modulo). Se deja explicito en False (no es este
        # hasher el que decide subir de "version", es Django comparando
        # contra el hasher preferido).
        return False

    def harden_runtime(self, password, encoded):
        # No aplica: verify() ya delega en una funcion de tiempo constante
        # (hmac.compare_digest, dentro de werkzeug.check_password_hash).
        pass
