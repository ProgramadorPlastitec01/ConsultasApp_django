"""Registro basico en Django Admin, solo para inspeccion durante el
desarrollo (ver nota en cuentas/admin.py)."""
from django.contrib import admin

from .models import UsoProducto

admin.site.register(UsoProducto)
