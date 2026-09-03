"""
Gestion de la relacion producto -> cliente(s) -- FASE 5. Puerto de app.py
(Flask): admin_clientes(_guardar/_eliminar). MISMA plantilla
(admin_clientes.html). Todas las rutas exigen rol admin en el backend
(@admin_required, no solo ocultar el enlace).

A partir de esta fase, Django escribe directamente en Postgres
(ProductoCliente) -- YA NO en clientes.dat. Ver PENDIENTES.md, "Fase 5:
Django pasa a ser su propio sistema de verdad" para el riesgo de divergencia
con Flask (que sigue escribiendo clientes.dat) durante la Fase 6.
"""
from django.shortcuts import render

from cuentas.decorators import admin_required
from legado.clientes import normalizar_clientes

from .cifrado import CifradoClientesError
from .models import ProductoCliente


def _render_admin_clientes(request, error=None, mensaje=None, status=200):
    """
    Renderiza la gestión de clientes con la relación actualizada. Si el
    descifrado de alguna fila falla (CLIENTES_KEY ausente/incorrecta),
    muestra el error y una lista vacía sin romper la página -- mismo
    criterio de degradación que _render_admin_clientes en app.py.
    """
    lista = []
    error_carga = None
    try:
        lista = [
            {"cod": o.cod, "nombre": o.nombre, "clientes": o.clientes}
            for o in ProductoCliente.objects.order_by("cod")
        ]
    except CifradoClientesError as exc:
        error_carga = str(exc)
    return render(request, "admin_clientes.html",
                  {"clientes": lista, "error": error or error_carga, "mensaje": mensaje},
                  status=status)


@admin_required
def admin_clientes(request):
    """Lista la relación producto->cliente(s) y ofrece agregar/editar/quitar."""
    return _render_admin_clientes(request)


@admin_required
def admin_clientes_guardar(request):
    """Crea o edita (upsert por COD) una asignación producto->cliente(s)."""
    cod = (request.POST.get("cod") or "").strip().upper()
    nombre = (request.POST.get("nombre") or "").strip()
    clientes = normalizar_clientes(request.POST.get("clientes") or "")

    error = None
    if not cod:
        error = "El código de producto (COD) es obligatorio."
    elif not clientes:
        error = "Debe indicar al menos un cliente (separa varios con + o coma)."
    if error:
        return _render_admin_clientes(request, error=error, status=400)

    try:
        obj = ProductoCliente.objects.get(cod=cod)
    except ProductoCliente.DoesNotExist:
        obj = ProductoCliente(cod=cod, nombre="", tamano_bolsa=None)

    try:
        obj.nombre = nombre or obj.nombre or ""
        obj.clientes = clientes  # cifra al asignar (ver cifrado.py)
        obj.save()
    except CifradoClientesError as exc:
        return _render_admin_clientes(request, error=str(exc), status=500)

    return _render_admin_clientes(request, mensaje=f"Asignación de '{cod}' guardada.")


@admin_required
def admin_clientes_eliminar(request):
    """Quita una asignación producto->cliente(s)."""
    cod = (request.POST.get("cod") or "").strip().upper()

    try:
        obj = ProductoCliente.objects.get(cod=cod)
    except ProductoCliente.DoesNotExist:
        return _render_admin_clientes(request, error=f"La asignación '{cod}' no existe.", status=400)

    obj.delete()
    return _render_admin_clientes(request, mensaje=f"Asignación de '{cod}' eliminada.")
