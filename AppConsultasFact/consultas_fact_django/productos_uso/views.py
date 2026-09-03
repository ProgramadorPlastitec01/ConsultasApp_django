"""
Gestion del mapeo codigo (2A10) -> uso/detalle -- FASE 5. Puerto de app.py
(Flask): admin_usos(_guardar/_eliminar). MISMA plantilla (admin_usos.html).
Todas las rutas exigen rol admin en el backend.

A partir de esta fase, Django escribe directamente en Postgres
(UsoProducto) -- YA NO en usos.json (ver PENDIENTES.md, "Fase 5: Django
pasa a ser su propio sistema de verdad").
"""
import re

from django.shortcuts import render

from cuentas.decorators import admin_required

from .models import UsoProducto


def _render_admin_usos(request, error=None, mensaje=None, status=200):
    lista = [
        {"codigo": o.codigo, "uso": o.uso, "detalle": o.detalle}
        for o in UsoProducto.objects.order_by("codigo")
    ]
    return render(request, "admin_usos.html",
                  {"usos": lista, "error": error, "mensaje": mensaje}, status=status)


@admin_required
def admin_usos(request):
    """Lista el mapeo código->uso y ofrece agregar/quitar."""
    return _render_admin_usos(request)


@admin_required
def admin_usos_guardar(request):
    """Crea o edita (upsert por sufijo de 4 dígitos) una entrada de uso."""
    codigo = (request.POST.get("codigo") or "").strip()
    uso = (request.POST.get("uso") or "").strip()
    detalle = (request.POST.get("detalle") or "").strip()

    error = None
    if not re.fullmatch(r"\d{4}", codigo):
        error = "El código debe ser exactamente 4 dígitos (ej. 8047)."
    elif not uso:
        error = "El texto de uso es obligatorio."
    if error:
        return _render_admin_usos(request, error=error, status=400)

    UsoProducto.objects.update_or_create(codigo=codigo, defaults={"uso": uso, "detalle": detalle})
    return _render_admin_usos(request, mensaje=f"Uso de '{codigo}' guardado.")


@admin_required
def admin_usos_eliminar(request):
    """Quita una entrada de uso."""
    codigo = (request.POST.get("codigo") or "").strip()

    try:
        obj = UsoProducto.objects.get(codigo=codigo)
    except UsoProducto.DoesNotExist:
        return _render_admin_usos(request, error=f"El código '{codigo}' no tiene uso registrado.", status=400)

    obj.delete()
    return _render_admin_usos(request, mensaje=f"Uso de '{codigo}' eliminado.")
