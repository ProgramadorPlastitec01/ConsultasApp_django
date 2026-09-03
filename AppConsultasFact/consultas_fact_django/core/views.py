"""Vistas de infraestructura comun.

`salud` (Fase 1, `/salud/`): chequeo de arranque sin login (calculo_desperdicio,
Factory, Tagslogic, Postgres) -- diagnostico de desarrollo, no expuesto en
ninguna plantilla.

`index` (Fase 4/5, `/`) y `health` (Fase 5, `/health`): MISMAS rutas/plantillas
que app.py (Flask). `health` -- HALLAZGO H4 (ver PENDIENTES.md, RESUELTO):
CLAUDE.md documenta que /health esta protegida por rol admin; el `/health`
de Flask no tenia decorador (hueco de seguridad real, detectado en
auditoria) y ya se corrigio en app.py (@admin_required agregado). Aqui
siempre implemento la misma politica.
"""
import traceback

from django.http import JsonResponse
from django.shortcuts import render

from core.checks import CHEQUEOS
from cuentas.decorators import admin_required, login_required


@login_required
def index(request):
    """Panel de inicio -- misma plantilla index.html que Flask."""
    return render(request, "index.html")


def salud(request):
    resultados = {}
    todo_ok = True
    for nombre, chequeo, obligatorio in CHEQUEOS:
        ok, mensaje = chequeo()
        if obligatorio:
            todo_ok &= ok
        resultados[nombre] = {"ok": ok, "obligatorio": obligatorio, "detalle": mensaje}

    return JsonResponse({"ok": todo_ok, "chequeos": resultados}, status=200 if todo_ok else 503)


@admin_required
def health(request):
    """Verifica la conexión a Factory. Mismo shape de respuesta que /health
    en Flask (status/database/server/driver/sql_server_version, o
    status/error/traceback)."""
    from factory_db.conexion import DB_HOST, DB_PORT, FACTORY_DB_NAME, get_factory_connection

    driver = "ODBC Driver 17 for SQL Server"
    conn = None
    try:
        conn = get_factory_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT @@VERSION;")
        version = cursor.fetchone()[0]
        cursor.close()
        return JsonResponse({
            "status": "ok",
            "database": FACTORY_DB_NAME,
            "server": f"{DB_HOST},{DB_PORT}",
            "driver": driver,
            "sql_server_version": version,
        })
    except Exception as exc:
        return JsonResponse({
            "status": "error",
            "database": FACTORY_DB_NAME,
            "server": f"{DB_HOST},{DB_PORT}",
            "driver": driver,
            "error": str(exc),
            "traceback": traceback.format_exc(),
        }, status=500)
    finally:
        if conn is not None:
            conn.close()
