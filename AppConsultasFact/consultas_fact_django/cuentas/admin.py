"""
Registro basico en Django Admin -- por ahora solo para inspeccionar datos
durante el desarrollo. NO es la decision de "reemplazar /admin/usuarios por
Django Admin" (esa sigue pendiente y explicita, ver PENDIENTES.md) -- si se
toma esa decision, esto se reemplaza por un ModelAdmin disenado a proposito
(paridad visual o vistas propias, segun se decida).
"""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Usuario

admin.site.register(Usuario, UserAdmin)
