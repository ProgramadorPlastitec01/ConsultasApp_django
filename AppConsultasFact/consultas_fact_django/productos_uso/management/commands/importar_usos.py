"""
Importa usos.json (Flask, raiz del repo, sin cifrar) a la tabla UsoProducto
(Fase 2). Reutiliza usos.cargar_usos() TAL CUAL.

Idempotente: se puede correr varias veces (update_or_create por codigo).
"""
from django.core.management.base import BaseCommand, CommandError

from legado.usos import UsosError, cargar_usos
from productos_uso.models import UsoProducto


class Command(BaseCommand):
    help = "Importa usos.json a la tabla UsoProducto (Fase 2)."

    def handle(self, *args, **options):
        try:
            datos = cargar_usos()
        except UsosError as exc:
            raise CommandError(f"No se pudo leer usos.json: {exc}")

        if not datos:
            self.stdout.write(self.style.WARNING("usos.json esta vacio o no se pudo leer."))
            return

        creados, actualizados = 0, 0
        for codigo, info in datos.items():
            _obj, created = UsoProducto.objects.update_or_create(
                codigo=codigo,
                defaults={
                    "uso": info.get("uso") or "",
                    "detalle": info.get("detalle") or "",
                },
            )
            if created:
                creados += 1
            else:
                actualizados += 1

        self.stdout.write(self.style.SUCCESS(
            f"Usos: {len(datos)} en usos.json -> {creados} creados, "
            f"{actualizados} actualizados en PostgreSQL."))
