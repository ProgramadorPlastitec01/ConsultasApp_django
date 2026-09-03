"""
Importa clientes.dat (Flask, raiz del repo, cifrado con Fernet) a la tabla
ProductoCliente (Fase 2).

Reutiliza clientes.cargar_clientes() TAL CUAL -- descifra clientes.dat con
la MISMA CLIENTES_KEY (viene del .env compartido), y vuelve a cifrar cada
lista de clientes por fila con esa misma clave (ver
productos_clientes/cifrado.py) -- no se cambia la clave ni el algoritmo.

Idempotente: se puede correr varias veces (update_or_create por cod).
"""
from django.core.management.base import BaseCommand, CommandError

from legado.clientes import ClientesError, cargar_clientes
from productos_clientes.models import ProductoCliente


class Command(BaseCommand):
    help = "Importa clientes.dat a la tabla ProductoCliente (Fase 2)."

    def handle(self, *args, **options):
        try:
            datos = cargar_clientes()
        except ClientesError as exc:
            raise CommandError(f"No se pudo leer clientes.dat: {exc}")

        if not datos:
            self.stdout.write(self.style.WARNING("clientes.dat esta vacio o no se pudo leer."))
            return

        creados, actualizados = 0, 0
        for cod, info in datos.items():
            obj, created = ProductoCliente.objects.update_or_create(
                cod=cod,
                defaults={
                    "nombre": info.get("nombre") or "",
                    "tamano_bolsa": info.get("tamano_bolsa"),
                },
            )
            obj.clientes = info.get("clientes") or []
            obj.save(update_fields=["clientes_cifrado"])
            if created:
                creados += 1
            else:
                actualizados += 1

        self.stdout.write(self.style.SUCCESS(
            f"Clientes: {len(datos)} productos en clientes.dat -> {creados} creados, "
            f"{actualizados} actualizados en PostgreSQL."))
