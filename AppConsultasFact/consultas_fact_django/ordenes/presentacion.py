"""
Agregacion en memoria sobre las ordenes ya consultadas (Analisis, Resumen,
dataset del motor JS) -- FASE 4 del plan de migracion. Puerto LITERAL de
app.py (Flask): _agrupar_ponderado, _clave_producto, _hacer_clave_cliente,
_clave_mes, _clave_dia, _fechas_validas, _tendencia_por_grupo, _sparkline,
_direccion_tendencia, _productos_resumen, _fecha_orden,
_kpis_producto_extremos, _resumen_ordenes, _analizar_ordenes,
_ordenes_data_json. NINGUNA de estas funciones toca SQL Server.

Fuente de "clientes" (DECISION, ver PENDIENTES.md D11/D13, RESUELTO): se lee
de Postgres (productos_clientes.ProductoCliente), no de `clientes.dat`.
Postgres es ahora la UNICA fuente de verdad -- el admin de clientes ya vive
en Django (Fase 5) y `clientes.dat` solo se conserva como respaldo/insumo
del comando de importacion (Fase 2), fuera del flujo normal de la app.
"""
from datetime import date, datetime

from calculo_desperdicio import _nivel_desperdicio, _porcentaje_ponderado

from productos_clientes.cifrado import CifradoClientesError
from productos_clientes.models import ProductoCliente

CABECERA_COLUMNAS = "OP, COD, CANTP, CANTE, CANTM, NOM, CMP, FECHA_I, FECHA_T, NOTA"
DETALLE_COLUMNAS = "OP, COD, CANT, CMP, DOC, LOTE, CANT1, VENCE"

# Nombres legibles para las columnas (filtro Jinja `label`, ver
# core/jinja2_env.py). Idéntico a COLUMN_LABELS en app.py.
COLUMN_LABELS = {
    "OP": "Orden",
    "COD": "Código",
    "CANTP": "Cant. Programada",
    "CANTE": "Cant. Entregada",
    "CANTM": "Cant. Merma",
    "NOM": "Nombre",
    "CMP": "Componente",
    "FECHA_I": "Fecha Inicio",
    "FECHA_T": "Fecha Término",
    "NOTA": "Nota",
    "CANT": "Cantidad",
    "DOC": "Documento",
    "LOTE": "Lote",
    "CANT1": "Cantidad 1",
    "VENCE": "Vencimiento",
    "OP_OC": "Orden",
}

# Umbral (en dias) para decidir la granularidad del grafico temporal.
UMBRAL_DIAS_AGRUPAR_MES = 60

# Colores de traza para las sparklines (coherentes con los tokens CSS).
_NIVEL_HEX = {"verde": "#0E9F6E", "amber": "#E8A317", "naranja": "#F07A1E"}
_GRIS_SPARK = "#C7CAD1"
_GRIS_SPARK_DOT = "#9296A1"

# Umbral de pendiente (|slope| en % por orden) para considerar la tendencia
# "estable" en vez de "sube"/"baja".
UMBRAL_PENDIENTE = 0.1

# Umbral de ordenes CON CALCULO que debe alcanzar un producto para poder
# ganar los KPIs "Desperdicio mas alto"/"mas bajo" (ver _kpis_producto_extremos).
MIN_ORDENES_KPI = 5


def _agrupar_ponderado(ordenes, clave):
    """
    Agrupa las ordenes ya consultadas segun `clave(orden) -> (id, etiqueta)`
    y calcula por grupo el desperdicio PONDERADO (Sigma num / Sigma den),
    NO el promedio de los % individuales.
    """
    grupos = {}
    for orden in ordenes:
        info = clave(orden)
        if info is None:
            continue
        gid, etiqueta = info
        g = grupos.get(gid)
        if g is None:
            g = grupos[gid] = {"id": gid, "etiqueta": etiqueta, "n_ordenes": 0, "num": 0.0, "den": 0.0}
        g["n_ordenes"] += 1

        desp = orden.get("desperdicio") or {}
        num = desp.get("num_ponderado")
        den = desp.get("den_ponderado")
        if num is not None and den is not None and float(den) > 0:
            g["num"] += float(num)
            g["den"] += float(den)

    filas = []
    for g in grupos.values():
        filas.append({
            "id": g["id"],
            "etiqueta": g["etiqueta"],
            "n_ordenes": g["n_ordenes"],
            "porcentaje": _porcentaje_ponderado(g["num"], g["den"]),
        })
    return filas


def _clave_producto(orden):
    """Clave de agrupacion por producto: usa COD/NOM de la cabecera."""
    cab = orden.get("cabecera") or {}
    cod = cab.get("COD")
    nom = cab.get("NOM")
    cod_txt = str(cod).strip() if cod is not None else ""
    nom_txt = str(nom).strip() if nom is not None else ""
    etiqueta = " — ".join(p for p in (cod_txt, nom_txt) if p) or "Sin producto"
    return (cod_txt or "—", etiqueta)


def _cargar_mapa_clientes():
    """Mapa cod -> {"nombre", "clientes", "tamano_bolsa"} desde Postgres,
    misma forma que devolvia clientes.cargar_clientes() (Flask). Descifra
    la lista de clientes por fila (ver productos_clientes/cifrado.py)."""
    return {
        p.cod: {"nombre": p.nombre, "clientes": p.clientes, "tamano_bolsa": p.tamano_bolsa}
        for p in ProductoCliente.objects.all()
    }


def _hacer_clave_cliente(mapa_clientes):
    """
    Devuelve clave(orden) -> (id, etiqueta) para agrupar "Por cliente"
    (Opcion B: grupo conjunto, referencias compartidas = una fila unica).
    """
    def _clave_cliente(orden):
        cab = orden.get("cabecera") or {}
        cod = cab.get("COD")
        cod_txt = str(cod).strip() if cod is not None else ""
        registro = mapa_clientes.get(cod_txt) if cod_txt else None
        clientes = registro.get("clientes") if isinstance(registro, dict) else None
        if clientes:
            etiqueta = " + ".join(clientes)
            return (etiqueta, etiqueta)
        return ("Sin cliente asignado", "Sin cliente asignado")

    return _clave_cliente


def _clave_mes(orden):
    """Clave de agrupacion por año-mes de FECHA_I."""
    cab = orden.get("cabecera") or {}
    fecha = cab.get("FECHA_I")
    if isinstance(fecha, datetime):
        gid = f"{fecha.year:04d}-{fecha.month:02d}"
        return (gid, gid)
    if hasattr(fecha, "year") and hasattr(fecha, "month"):
        gid = f"{fecha.year:04d}-{fecha.month:02d}"
        return (gid, gid)
    return ("9999-99", "Sin fecha")


def _clave_dia(orden):
    """Clave de agrupacion por dia (YYYY-MM-DD) de FECHA_I."""
    cab = orden.get("cabecera") or {}
    fecha = cab.get("FECHA_I")
    if isinstance(fecha, datetime) or (
        hasattr(fecha, "year") and hasattr(fecha, "month") and hasattr(fecha, "day")
    ):
        gid = f"{fecha.year:04d}-{fecha.month:02d}-{fecha.day:02d}"
        return (gid, gid)
    return ("9999-99-99", "Sin fecha")


def _fechas_validas(ordenes):
    """FECHA_I utilizables como objetos date."""
    fechas = []
    for orden in ordenes:
        cab = orden.get("cabecera") or {}
        f = cab.get("FECHA_I")
        if isinstance(f, datetime):
            fechas.append(f.date())
        elif hasattr(f, "year") and hasattr(f, "month") and hasattr(f, "day"):
            fechas.append(f)
    return fechas


def _tendencia_por_grupo(ordenes, orden_productos, agrupacion):
    """Serie temporal por producto (grafico de lineas del tab Resumen)."""
    clave_periodo = _clave_dia if agrupacion == "día" else _clave_mes

    def _clave(orden):
        pid, plabel = _clave_producto(orden)
        perid, perlabel = clave_periodo(orden)
        return ((pid, perid), (plabel, perlabel))

    celdas = _agrupar_ponderado(ordenes, _clave)

    periodos = {}
    valores = {}
    for c in celdas:
        _, perid = c["id"]
        plabel, perlabel = c["etiqueta"]
        periodos.setdefault(perid, perlabel)
        valores[(plabel, perid)] = c["porcentaje"]

    periodos_orden = sorted(periodos)
    labels = [periodos[p] for p in periodos_orden]

    series = []
    for plabel in orden_productos:
        data = [valores.get((plabel, perid)) for perid in periodos_orden]
        if any(v is not None for v in data):
            series.append({"producto": plabel, "data": data})

    return {
        "labels": labels,
        "series": series,
        "agrupacion": agrupacion,
        "suficiente": len(labels) >= 2 and len(series) >= 1,
    }


def _sparkline(puntos, nivel):
    """Mini-linea SVG (viewBox 120x30) a partir de la serie de % por orden."""
    n = len(puntos)
    x0, x1, y_top, y_bot = 4.0, 116.0, 4.0, 26.0

    if n == 0:
        return {"n": 0, "puntos": "", "dot": None, "estilo": "solo",
                "stroke": _GRIS_SPARK, "dot_fill": _GRIS_SPARK}
    if n == 1:
        return {"n": 1, "puntos": "", "dot": [60.0, 15.0], "estilo": "solo",
                "stroke": _GRIS_SPARK, "dot_fill": _GRIS_SPARK}

    mn, mx = min(puntos), max(puntos)
    coords = []
    for i, p in enumerate(puntos):
        x = x0 + i * (x1 - x0) / (n - 1)
        if mx > mn:
            y = y_bot - (p - mn) / (mx - mn) * (y_bot - y_top)
        else:
            y = 15.0
        coords.append([round(x, 1), round(y, 1)])

    if n == 2:
        estilo, stroke, dot_fill = "punteado", _GRIS_SPARK, _GRIS_SPARK_DOT
    else:
        estilo = "linea"
        stroke = dot_fill = _NIVEL_HEX.get(nivel, _GRIS_SPARK)

    return {
        "n": n,
        "puntos": " ".join(f"{x},{y}" for x, y in coords),
        "dot": coords[-1],
        "estilo": estilo,
        "stroke": stroke,
        "dot_fill": dot_fill,
    }


def _direccion_tendencia(puntos):
    """Direccion de la tendencia (regresion lineal simple)."""
    n = len(puntos)
    if n <= 1:
        return {"tipo": "na", "texto": "— dato único", "slope": None}
    if n == 2:
        return {"tipo": "na", "texto": "indicio (2 datos)", "slope": None}

    media_x = (n - 1) / 2.0
    media_y = sum(puntos) / n
    num = sum((i - media_x) * (p - media_y) for i, p in enumerate(puntos))
    den = sum((i - media_x) ** 2 for i in range(n))
    slope = (num / den) if den else 0.0

    if slope < -UMBRAL_PENDIENTE:
        return {"tipo": "baja", "texto": "Baja", "slope": round(slope, 4)}
    if slope > UMBRAL_PENDIENTE:
        return {"tipo": "sube", "texto": "Sube", "slope": round(slope, 4)}
    return {"tipo": "estable", "texto": "Estable", "slope": round(slope, 4)}


def _fecha_orden(cab):
    """Fecha de la orden como date ordenable; sentinela alto si no hay fecha."""
    f = cab.get("FECHA_I")
    if isinstance(f, datetime):
        return f.date()
    if hasattr(f, "year") and hasattr(f, "month") and hasattr(f, "day"):
        return f
    return date.max


def _productos_resumen(ordenes):
    """Lista de productos para el tab Resumen (barras + sparklines)."""
    grupos = {}
    for orden in ordenes:
        cab = orden.get("cabecera") or {}
        cod = (str(cab.get("COD")).strip() if cab.get("COD") is not None else "") or "—"
        nom = str(cab.get("NOM")).strip() if cab.get("NOM") is not None else ""
        desp = orden.get("desperdicio") or {}
        g = grupos.get(cod)
        if g is None:
            g = grupos[cod] = {"cod": cod, "nom": nom, "n_ordenes": 0,
                               "num": 0.0, "den": 0.0, "puntos": []}
        if not g["nom"] and nom:
            g["nom"] = nom
        g["n_ordenes"] += 1
        num, den = desp.get("num_ponderado"), desp.get("den_ponderado")
        if num is not None and den is not None and float(den) > 0:
            g["num"] += float(num)
            g["den"] += float(den)
        pct = desp.get("porcentaje")
        if pct is not None:
            g["puntos"].append((_fecha_orden(cab), pct))

    productos = []
    for g in grupos.values():
        porcentaje = _porcentaje_ponderado(g["num"], g["den"])
        if porcentaje is None:
            continue
        serie = [p for _, p in sorted(g["puntos"], key=lambda t: t[0])]
        nivel = _nivel_desperdicio(porcentaje)
        productos.append({
            "cod": g["cod"],
            "nom": g["nom"] or "Sin nombre",
            "n_ordenes": g["n_ordenes"],
            "porcentaje": porcentaje,
            "nivel": nivel,
            "spark": _sparkline(serie, nivel),
            "direccion": _direccion_tendencia(serie),
        })

    productos.sort(key=lambda p: p["porcentaje"], reverse=True)
    maximo = productos[0]["porcentaje"] if productos else 0.0
    for p in productos:
        p["width"] = round(p["porcentaje"] / maximo * 100) if maximo > 0 else 0
    return productos


def _kpis_producto_extremos(ordenes, min_ordenes=MIN_ORDENES_KPI):
    """KPIs "Desperdicio mas alto"/"mas bajo" POR PRODUCTO."""
    grupos = {}
    for orden in ordenes:
        cab = orden.get("cabecera") or {}
        cod = (str(cab.get("COD")).strip() if cab.get("COD") is not None else "") or "—"
        nom = str(cab.get("NOM")).strip() if cab.get("NOM") is not None else ""
        desp = orden.get("desperdicio") or {}
        g = grupos.get(cod)
        if g is None:
            g = grupos[cod] = {"cod": cod, "nom": nom, "n_con_calculo": 0, "num": 0.0, "den": 0.0}
        if not g["nom"] and nom:
            g["nom"] = nom
        num, den = desp.get("num_ponderado"), desp.get("den_ponderado")
        if num is not None and den is not None and float(den) > 0:
            g["n_con_calculo"] += 1
            g["num"] += float(num)
            g["den"] += float(den)

    elegibles = []
    for g in grupos.values():
        if g["n_con_calculo"] < min_ordenes:
            continue
        porcentaje = _porcentaje_ponderado(g["num"], g["den"])
        if porcentaje is None:
            continue
        elegibles.append({"cod": g["cod"], "nom": g["nom"] or "Sin nombre",
                           "n_ordenes": g["n_con_calculo"], "porcentaje": porcentaje})

    if not elegibles:
        return None, None

    kpi_max = max(elegibles, key=lambda p: p["porcentaje"])
    kpi_min = min(elegibles, key=lambda p: p["porcentaje"])
    return kpi_max, kpi_min


def _resumen_ordenes(ordenes, analisis):
    """KPIs y datos de graficos para el tab "Resumen"."""
    total = len(ordenes)

    num_total = 0.0
    den_total = 0.0
    for orden in ordenes:
        desp = orden.get("desperdicio") or {}
        num = desp.get("num_ponderado")
        den = desp.get("den_ponderado")
        if num is not None and den is not None and float(den) > 0:
            num_total += float(num)
            den_total += float(den)

    promedio = _porcentaje_ponderado(num_total, den_total)
    max_kpi, min_kpi = _kpis_producto_extremos(ordenes)

    prod = [f for f in analisis["por_producto"] if f["porcentaje"] is not None]
    grafico_producto = {
        "labels": [f["etiqueta"] for f in prod],
        "data": [f["porcentaje"] for f in prod],
    }

    fechas = _fechas_validas(ordenes)
    agrupacion = "mes"
    if fechas and (max(fechas) - min(fechas)).days <= UMBRAL_DIAS_AGRUPAR_MES:
        agrupacion = "día"
    clave = _clave_mes if agrupacion == "mes" else _clave_dia
    temporal = _agrupar_ponderado(ordenes, clave)
    temporal.sort(key=lambda f: f["id"])
    temporal = [f for f in temporal if f["porcentaje"] is not None]
    grafico_tiempo = {
        "labels": [f["etiqueta"] for f in temporal],
        "data": [f["porcentaje"] for f in temporal],
        "agrupacion": agrupacion,
    }

    tendencia = _tendencia_por_grupo(ordenes, grafico_producto["labels"], agrupacion)
    productos = _productos_resumen(ordenes)

    return {
        "total": total,
        "max": max_kpi,
        "min": min_kpi,
        "promedio_ponderado": promedio,
        "grafico_producto": grafico_producto,
        "grafico_tiempo": grafico_tiempo,
        "tendencia": tendencia,
        "productos": productos,
    }


def _analizar_ordenes(ordenes):
    """Analisis agregado: por_producto, por_mes, por_cliente."""
    por_producto = _agrupar_ponderado(ordenes, _clave_producto)
    por_producto.sort(key=lambda f: (f["porcentaje"] is None, -(f["porcentaje"] or 0.0)))

    por_mes = _agrupar_ponderado(ordenes, _clave_mes)
    por_mes.sort(key=lambda f: f["id"])

    try:
        mapa_clientes = _cargar_mapa_clientes()
        clave_cliente = _hacer_clave_cliente(mapa_clientes)
        for orden in ordenes:
            orden["grupo_cliente"] = clave_cliente(orden)[0]
        filas_cliente = _agrupar_ponderado(ordenes, clave_cliente)
        filas_cliente.sort(
            key=lambda f: (
                f["id"] == "Sin cliente asignado",
                f["porcentaje"] is None,
                -(f["porcentaje"] or 0.0),
            )
        )
        por_cliente = {"disponible": True, "mensaje": None, "filas": filas_cliente}
    except CifradoClientesError as exc:
        por_cliente = {
            "disponible": False,
            "mensaje": f"Análisis por cliente no disponible: {exc}",
            "filas": [],
        }

    return {
        "por_producto": por_producto,
        "por_mes": por_mes,
        "por_cliente": por_cliente,
    }


def _ordenes_data_json(ordenes):
    """Dataset por orden para el motor de agregacion en cliente (JS)."""
    def _num(v):
        return float(v) if v is not None else None

    datos = []
    for orden in ordenes:
        cab = orden.get("cabecera") or {}
        desp = orden.get("desperdicio") or {}
        fecha_i = cab.get("FECHA_I")
        if isinstance(fecha_i, datetime) or (
            hasattr(fecha_i, "year") and hasattr(fecha_i, "month") and hasattr(fecha_i, "day")
        ):
            mes = f"{fecha_i.year:04d}-{fecha_i.month:02d}"
            fecha_iso = f"{fecha_i.year:04d}-{fecha_i.month:02d}-{fecha_i.day:02d}"
        else:
            mes = "9999-99"
            fecha_iso = None
        datos.append({
            "op": orden.get("op"),
            "cod": cab.get("COD"),
            "nombre": cab.get("NOM"),
            "mes": mes,
            "fecha": fecha_iso,
            "grupo_cliente": orden.get("grupo_cliente") or "Sin cliente asignado",
            "num_ponderado": _num(desp.get("num_ponderado")),
            "den_ponderado": _num(desp.get("den_ponderado")),
            "tiene_calculo": desp.get("porcentaje") is not None,
            "pct": desp.get("porcentaje"),
            "suma_cant1": _num(desp.get("suma_cant1")),
            "desperdicio_kg": _num(desp.get("desperdicio_kg")),
            "unidad": desp.get("unidad"),
            "motivo": desp.get("motivo"),
            "proceso_2c": orden.get("proceso_2c"),
        })
    return datos


def _consumo_data_json(cabeceras):
    """
    Dataset JSON-seguro de cabeceras para el filtro en vivo, el contador de
    producto mas frecuente y la paginacion en cliente (JS) del modulo
    "Consumo de ordenes" (ver PENDIENTES.md). Mismo criterio que
    `_ordenes_data_json`: fechas a texto ISO, numericos a float -- pyodbc
    puede devolver Decimal, que `|tojson` (filtro NATIVO de Jinja2, usa
    json.dumps estandar, no el encoder de Django) no sabe serializar.
    """
    def _num(v):
        return float(v) if v is not None else None

    def _fecha_iso(v):
        return v.strftime("%Y-%m-%d") if v is not None else None

    return [
        {
            "OP": fila.get("OP"),
            "COD": fila.get("COD"),
            "CANTP": _num(fila.get("CANTP")),
            "CANTE": _num(fila.get("CANTE")),
            "CANTM": _num(fila.get("CANTM")),
            "NOM": fila.get("NOM"),
            "CMP": _num(fila.get("CMP")),
            "FECHA_I": _fecha_iso(fila.get("FECHA_I")),
            "FECHA_T": _fecha_iso(fila.get("FECHA_T")),
            "NOTA": fila.get("NOTA"),
            # CEN (centro de costos, CHAR(4) en OP) -- pedido explícito de
            # negocio, ver PENDIENTES.md. .strip() por el relleno fijo del
            # CHAR; None si queda vacío tras el strip.
            "CEN": (str(fila.get("CEN") or "")).strip() or None,
        }
        for fila in cabeceras
    ]
