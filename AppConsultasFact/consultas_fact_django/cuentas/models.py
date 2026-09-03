"""
Modelo de usuario propio -- reemplaza usuarios.json (Fase 2, ver
PLAN_MIGRACION_DJANGO.md y PENDIENTES.md).

Roles: "admin" (gestiona usuarios/clientes/usos, ve /health) y "consulta"
(usa el modulo) -- exactamente los mismos dos roles y el mismo significado
que hoy en Flask (CLAUDE.md, seccion "Roles y seguridad"). La proteccion por
rol en el backend (equivalente a @admin_required) se porta en la Fase 5; por
ahora `rol` es solo el dato, no hay vistas que lo apliquen todavia.

Deliberadamente NO se tocan is_staff/is_superuser (quedan en False por
defecto de AbstractUser): son conceptos de Django Admin, y si se van a usar
para el ingreso a Django Admin es una decision aparte (ver PENDIENTES.md,
"Django Admin para /admin/usuarios etc." -- pendiente, no asumida aqui).
"""
from django.contrib.auth.models import AbstractUser
from django.db import models


class Usuario(AbstractUser):
    ROL_ADMIN = "admin"
    ROL_CONSULTA = "consulta"
    ROLES = (
        (ROL_ADMIN, "Administrador"),
        (ROL_CONSULTA, "Consulta"),
    )

    rol = models.CharField(max_length=20, choices=ROLES, default=ROL_CONSULTA)
    # Fuerza cambio de contrasena en el proximo login (igual semantica que
    # "debe_cambiar" en usuarios.json hoy).
    debe_cambiar = models.BooleanField(default=False)

    # AbstractUser.password es CharField(max_length=128) -- no alcanza para
    # un hash werkzeug importado con el prefijo "werkzeugscrypt$" (~180
    # caracteres, ver cuentas/hashers.py). Se amplia aqui; los hashers
    # nativos de Django (PBKDF2, Argon2, scrypt) caben de sobra en 255.
    password = models.CharField(max_length=255)

    def __str__(self):
        return self.username
