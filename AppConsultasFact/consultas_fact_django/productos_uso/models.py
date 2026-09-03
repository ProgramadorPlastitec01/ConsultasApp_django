"""Mapeo codigo (sufijo 4 digitos, familia 2A10) -> uso final en bolsa --
reemplaza usos.json (Fase 2). Sin cifrar: el "uso" de un codigo de producto
no es informacion sensible (mismo criterio que usos.py hoy, ver ese
docstring)."""
from django.db import models


class UsoProducto(models.Model):
    # Sufijo numerico de 4 digitos (ver usos.py:sufijo_codigo), no el codigo
    # completo de producto.
    codigo = models.CharField(max_length=4, primary_key=True)
    uso = models.CharField(max_length=255, blank=True, default="")
    detalle = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["codigo"]

    def __str__(self):
        return f"{self.codigo}: {self.uso}"
