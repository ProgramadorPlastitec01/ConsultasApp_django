"""
Comando de diagnostico de la FASE 1 (esqueleto Django + PostgreSQL): valida,
uno por uno, cada punto del "Gate de validacion" de la Fase 1 en
PLAN_MIGRACION_DJANGO.md -- misma logica que la vista HTTP /salud/ (ver
core/checks.py, fuente unica de estos chequeos).

Uso: python manage.py smoke_test
"""
from django.core.management.base import BaseCommand

from core.checks import CHEQUEOS


class Command(BaseCommand):
    help = "Valida el esqueleto de la Fase 1: calculo_desperdicio, Factory, Tagslogic y PostgreSQL."

    def handle(self, *args, **options):
        todo_ok = True
        for nombre, chequeo, obligatorio in CHEQUEOS:
            ok, mensaje = chequeo()
            if obligatorio:
                todo_ok &= ok
            estilo = self.style.SUCCESS if ok else self.style.ERROR
            etiqueta = "OK" if ok else "FALLO"
            self.stdout.write(f"[{nombre}] " + estilo(f"{etiqueta} -- {mensaje}"))

        if todo_ok:
            self.stdout.write(self.style.SUCCESS("\nTodo OK: Fase 1 lista para cerrarse."))
        else:
            self.stdout.write(self.style.WARNING(
                "\nHay puntos pendientes arriba -- ver PENDIENTES.md antes de cerrar la Fase 1."))
