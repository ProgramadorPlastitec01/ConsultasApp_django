"""
URL configuration for config project.

Los `name=` de cada ruta del flujo principal coinciden a propósito con el
nombre de la función/endpoint de Flask (app.py) -- así el shim `url_for()`
(core/jinja2_env.py) que usan las plantillas compartidas funciona con
`django.urls.reverse()` sin ninguna tabla de traducción.

ORDEN IMPORTANTE (Fase 5): las rutas propias `/admin/usuarios`,
`/admin/clientes`, `/admin/usos` deben registrarse ANTES que
`path('admin/', admin.site.urls)` -- Django resuelve URLs en el orden en
que aparecen en `urlpatterns` y, si el catch-all de Django Admin fuera
primero, capturaría cualquier `/admin/...` (incluidas nuestras rutas) y las
resolvería (o las 404-earía) DENTRO de su propio urlconf, sin darle nunca
el turno a los patrones de abajo.
"""
from django.contrib import admin
from django.urls import path

from core.views import health, index, salud
from cuentas.views import (
    admin_usuarios,
    admin_usuarios_crear,
    admin_usuarios_eliminar,
    cambiar_password_view,
    login_view,
    logout_view,
)
from ordenes.views import (
    consultar_debug,
    ordenes_consumo,
    ordenes_consumo_consultar,
    ordenes_consumo_exportar,
    ordenes_consumo_ver,
    ordenes_produccion,
    ordenes_produccion_consultar,
    ordenes_produccion_exportar,
    ordenes_produccion_reporte_pdf,
)
from productos_clientes.views import (
    admin_clientes,
    admin_clientes_eliminar,
    admin_clientes_guardar,
)
from productos_uso.views import admin_usos, admin_usos_eliminar, admin_usos_guardar

urlpatterns = [
    path('', index, name='index'),
    path('salud/', salud, name='salud'),
    path('health', health, name='health'),
    path('ordenes/debug/', consultar_debug, name='ordenes-debug-consultar'),

    # Autenticación (Fase 5).
    path('login', login_view, name='login'),
    path('logout', logout_view, name='logout'),
    path('cambiar-password', cambiar_password_view, name='cambiar_password'),

    # Administración (Fase 5, rol admin) -- ANTES del catch-all de Django Admin.
    path('admin/usuarios', admin_usuarios, name='admin_usuarios'),
    path('admin/usuarios/crear', admin_usuarios_crear, name='admin_usuarios_crear'),
    path('admin/usuarios/eliminar', admin_usuarios_eliminar, name='admin_usuarios_eliminar'),
    path('admin/clientes', admin_clientes, name='admin_clientes'),
    path('admin/clientes/guardar', admin_clientes_guardar, name='admin_clientes_guardar'),
    path('admin/clientes/eliminar', admin_clientes_eliminar, name='admin_clientes_eliminar'),
    path('admin/usos', admin_usos, name='admin_usos'),
    path('admin/usos/guardar', admin_usos_guardar, name='admin_usos_guardar'),
    path('admin/usos/eliminar', admin_usos_eliminar, name='admin_usos_eliminar'),

    # Django Admin propio (herramienta de desarrollo, ver cuentas/admin.py) --
    # captura cualquier /admin/... que no haya matcheado arriba.
    path('admin/', admin.site.urls),

    # Flujo principal (Fase 4/5).
    path('ordenes-produccion', ordenes_produccion, name='ordenes_produccion'),
    path('ordenes-produccion/consultar', ordenes_produccion_consultar,
         name='ordenes_produccion_consultar'),
    path('ordenes-produccion/exportar', ordenes_produccion_exportar,
         name='ordenes_produccion_exportar'),
    path('ordenes-produccion/reporte-pdf', ordenes_produccion_reporte_pdf,
         name='ordenes_produccion_reporte_pdf'),

    # Consumo de órdenes (sin filtro de producto, sin cálculo -- ver PENDIENTES.md).
    path('ordenes-consumo', ordenes_consumo, name='ordenes_consumo'),
    path('ordenes-consumo/consultar', ordenes_consumo_consultar,
         name='ordenes_consumo_consultar'),
    path('ordenes-consumo/ver/<int:op>', ordenes_consumo_ver,
         name='ordenes_consumo_ver'),
    path('ordenes-consumo/exportar', ordenes_consumo_exportar,
         name='ordenes_consumo_exportar'),
]
