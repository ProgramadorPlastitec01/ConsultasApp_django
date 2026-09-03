"""Registro basico en Django Admin, solo para inspeccion durante el
desarrollo (ver nota en cuentas/admin.py). NO expone clientes_cifrado
directamente -- se muestra la propiedad `clientes` (ya descifrada) como
solo lectura."""
from django.contrib import admin

from .models import ProductoCliente


@admin.register(ProductoCliente)
class ProductoClienteAdmin(admin.ModelAdmin):
    list_display = ("cod", "nombre", "clientes")
    search_fields = ("cod", "nombre")
    readonly_fields = ("clientes",)
    exclude = ("clientes_cifrado",)
