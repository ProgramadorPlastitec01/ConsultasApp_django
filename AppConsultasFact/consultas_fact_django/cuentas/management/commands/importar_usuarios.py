"""
Importa usuarios.json (Flask, raiz del repo) a la tabla Usuario (Fase 2).

Reutiliza usuarios.cargar_usuarios() TAL CUAL (el mismo modulo que ya usa
app.py) -- no reimplementa el parseo de usuarios.json, para que lo que se
importa sea exactamente lo que Flask ya esta leyendo hoy.

El hash de contrasena (scrypt de werkzeug) se guarda con el prefijo
"werkzeugscrypt$" para que cuentas.hashers.WerkzeugScryptPasswordHasher lo
reconozca -- ver ese modulo para la justificacion completa. NO se resetea
ninguna contrasena.

Idempotente: se puede correr varias veces (update_or_create por username).
"""
from django.core.management.base import BaseCommand

from cuentas.hashers import PREFIJO as PREFIJO_WERKZEUG
from cuentas.models import Usuario
from legado.usuarios import cargar_usuarios


class Command(BaseCommand):
    help = "Importa usuarios.json a la tabla Usuario (Fase 2), sin resetear contraseñas."

    def handle(self, *args, **options):
        datos = cargar_usuarios()
        if not datos:
            self.stdout.write(self.style.WARNING("usuarios.json esta vacio o no se pudo leer."))
            return

        creados, actualizados = 0, 0
        for nombre, info in datos.items():
            hash_werkzeug = info.get("password_hash", "")
            defaults = {
                "password": PREFIJO_WERKZEUG + hash_werkzeug,
                "rol": info.get("rol", Usuario.ROL_CONSULTA),
                "debe_cambiar": bool(info.get("debe_cambiar", False)),
            }
            _obj, created = Usuario.objects.update_or_create(username=nombre, defaults=defaults)
            if created:
                creados += 1
            else:
                actualizados += 1

        self.stdout.write(self.style.SUCCESS(
            f"Usuarios: {len(datos)} en usuarios.json -> {creados} creados, "
            f"{actualizados} actualizados en PostgreSQL."))
