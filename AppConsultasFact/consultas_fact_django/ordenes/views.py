"""
Vistas de la FASE 4 (frontend): puerto de las rutas Flask
`/ordenes-produccion`, `/ordenes-produccion/consultar`,
`/ordenes-produccion/exportar`, `/ordenes-produccion/reporte-pdf` -- MISMAS
plantillas (templates/, backend Jinja2, ver core/jinja2_env.py), MISMO
contexto que arma cada vista.

@login_required en las 4 vistas del flujo principal (FASE 5, ver
PENDIENTES.md) -- igual que app.py, que las protege todas con
@login_required (no requieren admin, cualquier rol logueado puede
consultar). `consultar_debug` (Fase 3) queda SIN proteger a propósito: es
una vista de diagnostico interno, no forma parte del flujo de usuario final.

Los POST YA NO llevan @csrf_exempt (sesion de correccion del CSRF, ver
PENDIENTES.md D12, RESUELTO): las plantillas (ordenes_produccion.html,
ordenes_resultado.html) ahora incluyen `{{ csrf_input }}` en cada form --
ver core/jinja2_env.py. Quitar el exempt sin agregar el token hubiera roto
estos POST tal como rompia el login antes de la correccion.

`ordenes_consumo(_consultar/_ver)`: modulo "Consumo de ordenes" (sesion
aparte, ver PENDIENTES.md) -- mismo Factory, MISMAS credenciales
(`factory_db.conexion`), pero SIN filtro de producto (cualquier OP en el
rango de fechas) y SIN calculo de desperdicio ni filtrado de detalle. El
listado inicial trae solo cabeceras (una consulta, sin N+1); el detalle
crudo (op1 o Kardex, decidido con el mismo criterio que el calculo mediante
`_regla_desperdicio`, pero mostrando TODO sin condiciones) se trae bajo
demanda por AJAX al expandir cada orden (`ordenes_consumo_ver`, JSON).

`ordenes_consumo_consultar`: comparativo "consumo real vs teorico" de todas
las ordenes del rango (max. `MAX_DIAS_COMPARATIVO` dias). Trae el detalle
completo de una vez (misma consulta en lotes del Excel, ya con teorico y %
de exceso), lo agrupa por orden y componente (`_comparativo_por_orden`) y lo
embebe como JSON (`ordenes_data`); los KPIs, el filtro, la vista "Por
orden"/"Por producto" y la paginacion los arma JS en el cliente
(`ordenes_consumo_resultado.html`). `ordenes_consumo_ver` (detalle crudo de
UNA orden, JSON) ya no la usa esa pantalla; se conserva como endpoint.
"""
import traceback
from datetime import datetime
from decimal import Decimal

from django.db import DatabaseError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render

from cuentas.decorators import login_required
from productos_uso.models import UsoProducto

from .consultas import (
    _comparativo_por_orden,
    _consultar_consumo_completo,
    _consultar_ordenes,
    _detalle_crudo_orden,
    _extraer_filtro,
    _validar_dias_maximos,
)
from .exportacion import _generar_excel, _generar_excel_consumo, _generar_pdf
from .presentacion import (
    MIN_ORDENES_KPI,
    _analizar_ordenes,
    _ordenes_data_json,
    _resumen_ordenes,
)


def _json_default(valor):
    if isinstance(valor, Decimal):
        return float(valor)
    if hasattr(valor, "isoformat"):
        return valor.isoformat()
    return str(valor)


def _respuesta_texto(texto, status=200):
    return HttpResponse(texto, content_type="text/plain; charset=utf-8", status=status)


def consultar_debug(request):
    """Vista de depuracion de la Fase 3 (JSON crudo) -- se mantiene tal cual,
    util para diagnostico sin pasar por plantillas."""
    try:
        ordenes = _consultar_ordenes(request.GET)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except Exception as exc:
        return JsonResponse({"error": f"Error consultando Factory: {exc}"}, status=502)

    payload = [
        {
            "op": o["op"],
            "cod": (o["cabecera"] or {}).get("COD"),
            "nom": (o["cabecera"] or {}).get("NOM"),
            "porcentaje": o["desperdicio"]["porcentaje"],
            "num_ponderado": o["desperdicio"]["num_ponderado"],
            "den_ponderado": o["desperdicio"]["den_ponderado"],
            "metodo": o["desperdicio"].get("metodo"),
            "motivo": o["desperdicio"].get("motivo"),
            "alerta": o["desperdicio"].get("alerta"),
            "proceso_2c": o.get("proceso_2c"),
        }
        for o in ordenes
    ]
    return JsonResponse(
        {"total": len(payload), "ordenes": payload},
        json_dumps_params={"default": _json_default},
    )


@login_required
def ordenes_produccion(request):
    """Formulario de filtro (código de producto + rango de fechas, u OP)."""
    return render(request, "ordenes_produccion.html")


@login_required
def ordenes_produccion_consultar(request):
    """Ejecuta la consulta y renderiza los resultados agrupados por orden."""
    try:
        ordenes = _consultar_ordenes(request.POST)
    except ValueError as exc:
        return render(request, "ordenes_resultado.html",
                      {"error": str(exc), "ordenes": []}, status=400)
    except Exception as exc:
        return render(request, "ordenes_resultado.html", {
            "error": str(exc),
            "traceback": traceback.format_exc(),
            "ordenes": [],
        }, status=500)

    analisis = _analizar_ordenes(ordenes)
    filtro = _extraer_filtro(request.POST)
    # Columna "Uso" en Análisis "Por producto": solo 2A10, modo=producto (ver
    # app.py para el razonamiento completo).
    mostrar_uso = (
        filtro.get("modo") == "producto"
        and str(filtro.get("cod") or "").strip().upper().startswith("2A10")
    )
    try:
        usos_map = (
            {u.codigo: {"uso": u.uso, "detalle": u.detalle} for u in UsoProducto.objects.all()}
            if mostrar_uso else {}
        )
    except DatabaseError:
        usos_map = {}
    mostrar_proceso_2c = any(o.get("proceso_2c") is not None for o in ordenes)

    return render(request, "ordenes_resultado.html", {
        "error": None,
        "ordenes": ordenes,
        "analisis": analisis,
        "resumen": _resumen_ordenes(ordenes, analisis),
        "filtro": filtro,
        "ordenes_data": _ordenes_data_json(ordenes),
        "min_ordenes_kpi": MIN_ORDENES_KPI,
        "mostrar_uso": mostrar_uso,
        "usos_map": usos_map,
        "mostrar_proceso_2c": mostrar_proceso_2c,
    })


@login_required
def ordenes_produccion_exportar(request):
    """Reejecuta la consulta con el mismo filtro y devuelve un .xlsx."""
    try:
        ordenes = _consultar_ordenes(request.POST)
    except ValueError as exc:
        return _respuesta_texto(f"Filtro inválido: {exc}", status=400)
    except Exception as exc:
        return _respuesta_texto(f"Error al consultar la base de datos: {exc}", status=500)

    excel = _generar_excel(ordenes)
    nombre = f"ordenes_produccion_{datetime.now():%Y%m%d_%H%M}.xlsx"
    resp = HttpResponse(
        excel.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    resp["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return resp


@login_required
def ordenes_produccion_reporte_pdf(request):
    """Regenera los datos con el mismo filtro y devuelve el reporte en PDF."""
    try:
        ordenes = _consultar_ordenes(request.POST)
    except ValueError as exc:
        return _respuesta_texto(f"Filtro inválido: {exc}", status=400)
    except Exception as exc:
        return _respuesta_texto(f"Error al consultar la base de datos: {exc}", status=500)

    analisis = _analizar_ordenes(ordenes)
    resumen = _resumen_ordenes(ordenes, analisis)
    filtro = _extraer_filtro(request.POST)

    try:
        pdf = _generar_pdf(ordenes, analisis, resumen, filtro)
    except ImportError:
        return _respuesta_texto(
            "La generación de PDF requiere la librería 'reportlab'. "
            "Instálala con: pip install reportlab==5.0.0", status=500)

    nombre = f"reporte_desperdicio_{datetime.now():%Y%m%d_%H%M}.pdf"
    resp = HttpResponse(pdf.getvalue(), content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return resp


@login_required
def ordenes_consumo(request):
    """Formulario de filtro del módulo "Consumo de órdenes" (solo fechas)."""
    return render(request, "ordenes_consumo.html")


@login_required
def ordenes_consumo_consultar(request):
    """Comparativo "consumo real vs teórico" de TODAS las órdenes del rango
    (ver `_comparativo_por_orden`). Una sola consulta en lotes (la misma del
    Excel): el dataset completo viaja como JSON y el filtrado, la vista "Por
    orden"/"Por producto" y la paginación las arma JS en el cliente. Rango
    acotado a `MAX_DIAS_COMPARATIVO` días."""
    try:
        _validar_dias_maximos(request.POST)
        filas_export, filtro = _consultar_consumo_completo(request.POST)
    except ValueError as exc:
        return render(request, "ordenes_consumo_resultado.html",
                       {"error": str(exc), "ordenes": []}, status=400)
    except Exception as exc:
        return render(request, "ordenes_consumo_resultado.html", {
            "error": str(exc),
            "traceback": traceback.format_exc(),
            "ordenes": [],
        }, status=500)

    ordenes = _comparativo_por_orden(filas_export)
    return render(request, "ordenes_consumo_resultado.html", {
        "error": None,
        "ordenes": ordenes,
        "ordenes_data": ordenes,
        "filtro": filtro,
    })


@login_required
def ordenes_consumo_exportar(request):
    """Reejecuta la consulta con el mismo filtro (fechas) y devuelve un
    .xlsx -- una fila por CADA ítem de detalle real (op1/Kardex), con la
    cabecera de la OP repetida (formato pedido explícitamente, ver
    `_generar_excel_consumo`/PENDIENTES.md)."""
    try:
        filas_export, _ = _consultar_consumo_completo(request.POST)
    except ValueError as exc:
        return _respuesta_texto(f"Filtro inválido: {exc}", status=400)
    except Exception as exc:
        return _respuesta_texto(f"Error al consultar la base de datos: {exc}", status=500)

    excel = _generar_excel_consumo(filas_export)
    nombre = f"consumo_ordenes_{datetime.now():%Y%m%d_%H%M}.xlsx"
    resp = HttpResponse(
        excel.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    resp["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return resp


@login_required
def ordenes_consumo_ver(request, op):
    """JSON con el detalle crudo (op1 o Kardex, sin filtrar ni calcular) de
    una única OP -- llamada por JS al expandir una fila (carga bajo
    demanda)."""
    try:
        detalle = _detalle_crudo_orden(op)
    except Exception as exc:
        return JsonResponse({"error": f"Error consultando Factory: {exc}"}, status=502)
    return JsonResponse(detalle, json_dumps_params={"default": _json_default})
