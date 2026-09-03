"""
Relacion producto -> cliente(s) -- reemplaza clientes.dat (Fase 2). Ver
cifrado.py para la decision de mantener el cifrado a nivel de aplicacion.

Agrupacion "Opcion B" (referencias compartidas = una fila conjunta "A + B",
sin doble conteo) es logica de AGREGACION al consultar ordenes, no de
almacenamiento -- este modelo solo guarda, por producto, la lista de
clientes tal cual (igual que clientes.dat hoy); la agrupacion para mostrar
se porta en la Fase 3 junto con el resto de _consultar_ordenes/_agrupar_ponderado.
"""
from django.db import models

from .cifrado import cifrar_clientes, descifrar_clientes


class ProductoCliente(models.Model):
    cod = models.CharField(max_length=20, primary_key=True)
    nombre = models.CharField(max_length=255, blank=True, default="")
    clientes_cifrado = models.BinaryField()
    # Reservado a futuro (hoy siempre null, sin UI) -- mismo campo sin usar
    # que ya existia en clientes.dat.
    tamano_bolsa = models.CharField(max_length=50, null=True, blank=True)

    class Meta:
        ordering = ["cod"]

    def __str__(self):
        return f"{self.cod} ({self.nombre})"

    @property
    def clientes(self):
        return descifrar_clientes(self.clientes_cifrado)

    @clientes.setter
    def clientes(self, lista_clientes):
        self.clientes_cifrado = cifrar_clientes(lista_clientes)
