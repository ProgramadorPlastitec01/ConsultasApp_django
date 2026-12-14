"""
Consulta a Factory (cabecera OP + detalle op1 + Kardex) y calculo del
desperdicio por orden -- FASE 3 del plan de migracion (ver
PLAN_MIGRACION_DJANGO.md).

Puerto LITERAL de `_consultar_ordenes` y sus dependencias (app.py, Flask):
mismo SQL, mismos parametros, mismo troceo por lotes (limite ~2100
parametros del driver ODBC), misma regla de calculo -- reutilizando el
paquete de la Fase 0 (`calculo_desperdicio`) TAL CUAL, sin modificarlo. Lo
UNICO que cambia:
- La conexion viene de `factory_db.conexion.get_factory_connection()`
  (Fase 1) en vez de `app.get_connection()`.
- `form` es un QueryDict de Django (`request.GET`/`request.POST`) en vez de
  un ImmutableMultiDict de Flask -- ambos exponen la MISMA interfaz
  `.get()`/`.getlist()`, asi que `_construir_filtro` no cambia de
  comportamiento con el cambio de framework.

No incluye: exportacion (Excel/PDF), plantillas, ni el resto del pipeline de
presentacion (_agrupar_ponderado, _resumen_ordenes, etc.) -- eso es Fase 4.
"""
import re
from datetime import datetime

from calculo_desperdicio import (
    KARDEX_TABLAS_VALIDAS,
    REGLAS_CLASIFICACION_2C,
    SEMI_PATRONES_2C,
    _calcular_desperdicio_producto,
    _clasificar_proceso_2c,
    _en_lista_blanca_detalle_kardex,
    _es_fila_desperdicio,
    _es_pp_film_2a10,
    _parse_desperdicio_valor_unidad,
    _regla_compuesto_2a01,
    _regla_desperdicio,
    _regla_farmaceutica,
    _tabla_kardex_por_fecha,
)

from factory_db.conexion import get_emp001_prod_connection, get_factory_connection

CABECERA_COLUMNAS = "OP, COD, CANTP, CANTE, CANTM, NOM, CMP, FECHA_I, FECHA_T, NOTA"
# CEN (centro de costos, CHAR(4) en OP -- confirmado real con INFORMATION_
# SCHEMA y datos reales, ej. 'F2  '/'I3  '/'EM  ', requiere .strip()) --
# SOLO para "Consumo de ordenes" (listado en pantalla + Excel, pedido
# explicito de negocio, ver PENDIENTES.md). Constante SEPARADA de
# CABECERA_COLUMNAS a proposito: esa la sigue usando TAL CUAL
# `_consultar_ordenes` (Cálculo de desperdicio, modulo protegido) -- no se
# le agrega CEN sin que lo hayan pedido ahi.
CABECERA_COLUMNAS_CONSUMO = CABECERA_COLUMNAS + ", CEN"
# Cabecera + costos (CMP=Materiales, CMO=Mano de obra, CCF=CF) -- solo para
# el export a Excel de "Consumo de ordenes" (ver PENDIENTES.md). Columnas
# confirmadas reales/numericas en OP (INFORMATION_SCHEMA) antes de usarlas.
# CMP ya viene incluido en CABECERA_COLUMNAS (arriba, columna "Componente");
# se reutiliza el mismo valor para "Materiales" -- confirmado con 5 ordenes
# reales que CMP/CMO/CCF son EXACTAMENTE iguales a LMP/LMO/LCF (columnas
# gemelas en OP), asi que no hace falta pedir LMP/LMO/LCF por separado.
CABECERA_COLUMNAS_EXPORT = CABECERA_COLUMNAS_CONSUMO + ", CMO, CCF"
DETALLE_COLUMNAS = "OP, COD, CANT, CMP, DOC, LOTE, CANT1, VENCE"
KARDEX_COLUMNAS = "OP_OC, COD, CANT, VMP, DOC, LOTE, DES"
# Mismas columnas de arriba + el nombre del componente, vía JOIN con
# MAESTRO (tabla de catálogo de productos, MISMA base que op1/Kardex --
# Factory/EMP001_INV, ver PENDIENTES.md) -- SOLO para "Consumo de órdenes"
# (`_detalle_crudo_orden`/`_consultar_consumo_completo`). Constantes
# NUEVAS y separadas de `DETALLE_COLUMNAS`/`KARDEX_COLUMNAS` a propósito:
# esas dos siguen usándose TAL CUAL en `_consultar_ordenes` (Cálculo de
# desperdicio) -- no se tocan, para no arriesgar ese módulo. Alias de
# tabla obligatorios porque MAESTRO también tiene una columna `COD`
# (ambigüedad en el JOIN si no se califican).
DETALLE_COLUMNAS_CON_NOMBRE = (
    "o.OP, o.COD, o.CANT, o.CMP, o.DOC, o.LOTE, o.CANT1, o.VENCE, o.UD, "
    "MAESTRO.NOM AS NOMBRE_COMPONENTE"
)
# Fuente del detalle de "Consumo de ordenes" para las ordenes farmaceuticas
# (2B/2C). El detalle sale de op1 (igual que el ERP) y NO de Kardex -- Kardex
# trae un renglon por MOVIMIENTO de bodega (salida, devolucion "ENT...",
# salida nueva), y sumarlos daba consumos x2/x3 frente al ERP (casos reales:
# OP 473625 `6A040109_E` 64+64; OP 474992 `2A04008592` 7.041 vs 2.347).
# Se distingue de "op1" a proposito: en farma `CANT1` NO es confiable (nov-
# 2026: 935 filas con CANT1 distinto de CANT y 3.223 con CANT1=0 y CANT>0),
# el ERP muestra `CANT` -- ver `_consumo_real_fila`. Para la UI/Excel es
# simplemente "op1".
FUENTE_OP1_FARMA = "op1_farma"

MASTER_COLUMNAS = "COD, MODELO, NOM, LMIN"
MASTER1_COLUMNAS = "CODP, COD, CANT"

# Prefijos de producto aceptados en el filtro de texto libre (modo producto).
PREFIJOS_PRODUCTO_VALIDOS = ("2A02", "2A03", "2A04", "2A05", "2A06", "2A10", "2B", "2C")

# Limite real del driver ODBC (~2100 parametros por consulta) -- ver
# _fetch_por_ops_en_lotes. Identico al de app.py, no es arbitrario.
CHUNK_SIZE_IN = 500

# "Tamaño" del Excel de "Consumo de ordenes" (ver PENDIENTES.md): extrae de
# NOM el numero pegado a "ml" -- verificado con nombres reales de Factory,
# el formato NO es uniforme: "100mL", "250 mL" (con espacio), "2000ML"
# (mayuscula), "100ML" -- de ahi re.IGNORECASE y el \s* opcional. A
# proposito NO matchea "mm" (milimetros, aparece en nombres de manga/lay
# flat, ej. "270 X 0.35 mm") -- "ml" y "mm" son literales distintos, sin
# riesgo de falso positivo. Si el nombre no trae ningun tamaño (ej.
# "CLAMP NO OPEN"), devuelve None -- no es un error, la mayoria de
# productos no tiene esta info en el nombre.
_PATRON_TAMANO_ML = re.compile(r"(\d+)\s*ml", re.IGNORECASE)


def _extraer_tamano_ml(nombre):
    """'PVC BOLSA 100mL IMPRESA S.SALINA' -> '100ml'. None si no matchea."""
    if not nombre:
        return None
    m = _PATRON_TAMANO_ML.search(nombre)
    return f"{m.group(1)}ml" if m else None


def _construir_filtro(form):
    """
    Lee y valida el filtro del formulario segun el modo elegido y construye
    la condicion WHERE parametrizada para la consulta de cabecera.

    Modos:
    - "producto" (por defecto): COD + rango de fechas obligatorio.
      WHERE "COD LIKE ? AND FECHA_I BETWEEN ? AND ?".
    - "orden": uno o varios numeros de OP. WHERE "OP IN (?, ...)".

    Devuelve (condicion_sql, params, filtro_dict), donde condicion_sql usa
    marcadores '?' (nunca valores) y filtro_dict guarda los valores
    originales para reenviarlos y mostrarlos.

    Lanza ValueError con un mensaje apto para el usuario si la data es
    invalida.
    """
    modo = (form.get("modo") or "producto").strip()

    if modo == "orden":
        ordenes = []
        for v in form.getlist("ordenes[]"):
            v = (v or "").strip()
            if not v:
                continue
            try:
                ordenes.append(int(v))
            except ValueError:
                raise ValueError("Los números de orden (OP) deben ser numéricos.")
        if not ordenes:
            raise ValueError("Debe indicar al menos un número de orden (OP).")

        marcadores = ", ".join(["?"] * len(ordenes))
        condicion = f"OP IN ({marcadores})"
        filtro = {"modo": "orden", "ordenes": ordenes}
        return condicion, list(ordenes), filtro

    # --- Modo producto (por defecto) ---
    cod = (form.get("cod") or "").strip().upper()
    fecha_desde = (form.get("fecha_desde") or "").strip()
    fecha_hasta = (form.get("fecha_hasta") or "").strip()

    if not cod:
        raise ValueError("Debe indicar el código de producto (COD).")
    if not any(cod.startswith(p) for p in PREFIJOS_PRODUCTO_VALIDOS):
        raise ValueError("Prefijo no válido. Use 2A02, 2A03, 2A04, 2A05, 2A06, 2A10, 2B o 2C")
    if not fecha_desde or not fecha_hasta:
        raise ValueError("El rango de fechas (desde y hasta) es obligatorio.")

    try:
        d_desde = datetime.strptime(fecha_desde, "%Y-%m-%d").date()
        d_hasta = datetime.strptime(fecha_hasta, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Formato de fecha inválido")

    if d_desde > d_hasta:
        raise ValueError("La fecha 'desde' no puede ser posterior a la fecha 'hasta'.")

    condicion = "COD LIKE ? AND FECHA_I BETWEEN ? AND ?"
    params = [cod + "%", d_desde, d_hasta]
    filtro = {
        "modo": "producto",
        "cod": cod,
        "fecha_desde": fecha_desde,
        "fecha_hasta": fecha_hasta,
    }
    return condicion, params, filtro


def _extraer_filtro(form):
    """Extrae el filtro en un dict simple (para reenviarlo a exportacion en
    la Fase 4)."""
    _, _, filtro = _construir_filtro(form)
    return filtro


def _construir_filtro_fechas(form):
    """
    Filtro de SOLO fechas para el modulo "Consumo de ordenes" -- sin codigo
    de producto: trae CUALQUIER orden del rango. WHERE "FECHA_I BETWEEN ?
    AND ?". Mismas validaciones de fecha que `_construir_filtro`, sin el
    prefijo de producto.
    """
    fecha_desde = (form.get("fecha_desde") or "").strip()
    fecha_hasta = (form.get("fecha_hasta") or "").strip()

    if not fecha_desde or not fecha_hasta:
        raise ValueError("El rango de fechas (desde y hasta) es obligatorio.")

    try:
        d_desde = datetime.strptime(fecha_desde, "%Y-%m-%d").date()
        d_hasta = datetime.strptime(fecha_hasta, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Formato de fecha inválido")

    if d_desde > d_hasta:
        raise ValueError("La fecha 'desde' no puede ser posterior a la fecha 'hasta'.")

    condicion = "FECHA_I BETWEEN ? AND ?"
    params = [d_desde, d_hasta]
    filtro = {"fecha_desde": fecha_desde, "fecha_hasta": fecha_hasta}
    return condicion, params, filtro


def _fetch_dicts(cursor, sql, params):
    """Ejecuta una consulta parametrizada y devuelve filas como lista de dicts."""
    cursor.execute(sql, params)
    columnas = [col[0] for col in cursor.description]
    return [dict(zip(columnas, fila)) for fila in cursor.fetchall()]


def _fetch_por_ops_en_lotes(cursor, ops, sql_para_lote, params_extra=None):
    """
    Ejecuta una consulta "WHERE OP IN (?, ?, ...)" en lotes de CHUNK_SIZE_IN
    OPs (limite del driver ODBC, ~2100 parametros) y combina los resultados
    en memoria, en vez de un unico IN con un marcador por orden.

    `sql_para_lote`: funcion que recibe la cadena de marcadores "?, ?, ..."
    de ESE lote y devuelve el SQL completo.
    `params_extra`: parametros adicionales (aparte de los OP del lote) que
    van AL FINAL de cada ejecucion y se repiten igual en todos los lotes.
    """
    if not ops:
        return []
    params_extra = list(params_extra) if params_extra else []
    filas = []
    for i in range(0, len(ops), CHUNK_SIZE_IN):
        lote = ops[i:i + CHUNK_SIZE_IN]
        marcadores = ", ".join(["?"] * len(lote))
        sql = sql_para_lote(marcadores)
        filas.extend(_fetch_dicts(cursor, sql, lote + params_extra))
    return filas


def _sumar_cant1_2a(cursor, op):
    """
    Suma el consumo del detalle (op1) para una OP, filtrando los codigos que
    empiezan por '2A0' mas los '2A62'. Devuelve (suma, n_filas).

    Fallback por fila CANT1 -> CANT (ver app.py para la evidencia completa):
    si CANT1 es 0/NULL en una fila, se usa CANT como respaldo -- NUNCA se
    suman ambos.
    """
    sql = (
        "SELECT OP, COD, CANT, CMP, DOC, LOTE, CANT1 FROM op1 "
        "WHERE OP = ? AND (COD LIKE '2A0%' OR COD LIKE '2A62%')"
    )
    filas = _fetch_dicts(cursor, sql, [op])
    suma = 0
    for f in filas:
        cant1 = f.get("CANT1")
        if cant1 is not None and cant1 > 0:
            suma += cant1
            continue
        cant = f.get("CANT")
        if cant is not None:
            suma += cant
    return suma, len(filas)


def _sumar_cant1_patron(cursor, op, patron):
    """
    Suma el consumo del detalle (op1) de una OP para un UNICO patron LIKE de
    COD (hoy solo el compuesto 2A02 con la mezcla 2A01%). Devuelve
    (suma, n_filas). Mismo fallback CANT1 -> CANT que _sumar_cant1_2a.
    """
    sql = "SELECT CANT, CANT1 FROM op1 WHERE OP = ? AND COD LIKE ?"
    filas = _fetch_dicts(cursor, sql, [op, patron])
    suma = 0
    for f in filas:
        cant1 = f.get("CANT1")
        if cant1 is not None and cant1 > 0:
            suma += cant1
            continue
        cant = f.get("CANT")
        if cant is not None:
            suma += cant
    return suma, len(filas)


def _consultar_kardex_op(cursor, op, tabla):
    """
    Trae los movimientos Kardex de una orden por OP_OC, de UNA sola tabla
    (la resuelta por `_tabla_kardex_por_fecha` segun la FECHA_T de la OP).

    `tabla` DEBE venir del resultado de `_tabla_kardex_por_fecha` (nunca de
    entrada de usuario) -- se valida contra KARDEX_TABLAS_VALIDAS (un set
    fijo, importado del paquete de la Fase 0) antes de interpolarse en el
    SQL, porque el nombre de tabla no puede ir parametrizado con '?' en
    T-SQL. La OP_OC si va parametrizada. Solo lectura.
    """
    if tabla not in KARDEX_TABLAS_VALIDAS:
        raise ValueError(f"Tabla Kardex no válida: {tabla!r}")
    sql = f"SELECT {KARDEX_COLUMNAS} FROM {tabla} WHERE OP_OC = ?"
    return _fetch_dicts(cursor, sql, [op])


def _sumar_kardex_farmaceutico(cursor, op, fecha_t):
    """
    Numerador/denominador de la regla farmaceutica para una orden, a partir
    de sus movimientos Kardex de UNA sola tabla (ver `_tabla_kardex_por_fecha`).
    Solo cuentan para el % las filas cuyo DES empieza con "DES X"
    (`_es_fila_desperdicio`); de esas, se parsea el valor y la unidad con
    `_parse_desperdicio_valor_unidad`. Una fila DES que no parsea se IGNORA
    por completo.

    Devuelve (num, den, n_filas_des, n_filas_usadas, unidad, filas, tabla) --
    ver app.py para el detalle completo de cada campo.
    """
    tabla = _tabla_kardex_por_fecha(fecha_t)
    if tabla is None:
        return 0.0, 0.0, 0, 0, None, [], None

    filas = _consultar_kardex_op(cursor, op, tabla)

    num = 0.0
    den = 0.0
    n_filas_des = 0
    n_usadas = 0
    unidades = set()
    for f in filas:
        f["_usada"] = False
        if not _es_fila_desperdicio(f.get("DES")):
            continue
        n_filas_des += 1
        valor, unidad = _parse_desperdicio_valor_unidad(f.get("DES"))
        if valor is not None:
            cant = f.get("CANT")
            num += valor
            den += float(cant) if cant is not None else 0.0
            n_usadas += 1
            f["_usada"] = True
            if unidad:
                unidades.add(unidad)

    unidad_comun = unidades.pop() if len(unidades) == 1 else None
    return num, den, n_filas_des, n_usadas, unidad_comun, filas, tabla


def _consultar_ordenes(form, excluir_productos=True):
    """
    Ejecuta las consultas de cabecera (segun el modo del filtro) y detalle,
    y devuelve los resultados agrupados por numero de orden (OP), con el
    desperdicio ya calculado (paquete de la Fase 0) y la clasificacion
    Automatico/Semi-automatico (familia 2C) resuelta.

    Usa siempre consultas parametrizadas. Lanza ValueError si el filtro es
    invalido y pyodbc.Error si falla la base de datos.

    `excluir_productos`: si es True (default), quita "PP FILM" (2A10, ver
    `_es_pp_film_2a10`) de `cabecera_filas` ANTES de traer detalle/calcular.
    """
    condicion, params_cabecera, _ = _construir_filtro(form)

    sql_cabecera = f"SELECT {CABECERA_COLUMNAS} FROM OP WHERE {condicion}"

    conn = None
    try:
        conn = get_factory_connection()
        cursor = conn.cursor()
        cabecera_filas = _fetch_dicts(cursor, sql_cabecera, params_cabecera)

        if excluir_productos:
            cabecera_filas = [
                fila for fila in cabecera_filas
                if not _es_pp_film_2a10(fila.get("COD"), fila.get("NOM"))
            ]

        ops = [fila["OP"] for fila in cabecera_filas]
        detalle_filas = _fetch_por_ops_en_lotes(
            cursor, ops,
            lambda marcadores: (
                f"SELECT {DETALLE_COLUMNAS} FROM op1 "
                f"WHERE OP IN ({marcadores}) AND (COD LIKE '2A0%' OR COD LIKE '2A62%')"
            ),
        )

        sumas_2a = {op: _sumar_cant1_2a(cursor, op) for op in ops}

        cod_por_op = {fila["OP"]: fila.get("COD") for fila in cabecera_filas}
        sumas_2a01 = {
            op: _sumar_cant1_patron(cursor, op, "2A01%")
            for op in ops
            if _regla_desperdicio(cod_por_op.get(op)) is _regla_compuesto_2a01
        }

        fecha_t_por_op = {fila["OP"]: fila.get("FECHA_T") for fila in cabecera_filas}
        sumas_kardex = {
            op: _sumar_kardex_farmaceutico(cursor, op, fecha_t_por_op.get(op))
            for op in ops
            if _regla_desperdicio(cod_por_op.get(op)) is _regla_farmaceutica
        }

        ops_automatico_2c = set()
        for prefijo, regla in REGLAS_CLASIFICACION_2C.items():
            patron_auto = regla.get("automatico")
            if not patron_auto:
                continue
            ops_prefijo = [
                op for op in ops
                if str(cod_por_op.get(op) or "").upper().startswith(prefijo)
            ]
            if not ops_prefijo:
                continue
            filas_auto = _fetch_por_ops_en_lotes(
                cursor, ops_prefijo,
                lambda marcadores: f"SELECT DISTINCT OP FROM op1 WHERE OP IN ({marcadores}) AND COD LIKE ?",
                params_extra=[patron_auto],
            )
            for fila in filas_auto:
                ops_automatico_2c.add(fila["OP"])
        cursor.close()
    finally:
        if conn is not None:
            conn.close()

    agrupado = {}

    def _bucket(op):
        return agrupado.setdefault(
            op, {"op": op, "cabecera": None, "detalle": [], "detalle_kardex": []})

    for fila in cabecera_filas:
        _bucket(fila["OP"])["cabecera"] = fila
    for fila in detalle_filas:
        _bucket(fila["OP"])["detalle"].append(fila)
    for op, tupla_kardex in sumas_kardex.items():
        filas_kardex = tupla_kardex[5]
        _bucket(op)["detalle_kardex"] = [
            f for f in filas_kardex if _en_lista_blanca_detalle_kardex(f)
        ]

    for op, orden in agrupado.items():
        suma, n_filas = sumas_2a.get(op, (0, 0))
        suma01, n01 = sumas_2a01.get(op, (0, 0))
        num_k, den_k, n_des, n_usadas, unidad_k, _filas_k, tabla_k = sumas_kardex.get(
            op, (0.0, 0.0, 0, 0, None, [], None))
        cab = orden["cabecera"]
        nota = cab.get("NOTA") if cab else None
        cod = cab.get("COD") if cab else None
        cante = cab.get("CANTE") if cab else None
        orden["desperdicio"] = _calcular_desperdicio_producto(
            cod, nota, suma, n_filas,
            cante=cante, suma_2a01=suma01, n_filas_2a01=n01,
            num_kardex=num_k, den_kardex=den_k, n_filas_des=n_des,
            n_filas_kardex_usadas=n_usadas, unidad_kardex=unidad_k,
            tabla_kardex=tabla_k)

        prefijo_cod = str(cod or "").upper()[:4]
        if prefijo_cod in REGLAS_CLASIFICACION_2C:
            tiene_automatico = op in ops_automatico_2c
            tiene_semi = any(
                str(f.get("COD") or "").upper().startswith(SEMI_PATRONES_2C)
                for f in orden["detalle_kardex"]
            )
            orden["proceso_2c"] = _clasificar_proceso_2c(tiene_automatico, tiene_semi)
        else:
            orden["proceso_2c"] = None

    return [agrupado[k] for k in sorted(agrupado)]


def _consultar_cabeceras_rango(form):
    """
    Cabeceras (sin detalle, sin calculo de desperdicio) de CUALQUIER orden
    en un rango de fechas -- modulo "Consumo de ordenes" (ver
    PENDIENTES.md). A proposito NO filtra por producto ni excluye "PP FILM"
    (esa exclusion es una regla de NEGOCIO del calculo de desperdicio, aqui
    se lista lo que existe en Factory tal cual). Una sola consulta (sin
    N+1): el detalle de cada orden se trae aparte, bajo demanda, al
    expandirla (ver `_detalle_crudo_orden`).
    """
    condicion, params, filtro = _construir_filtro_fechas(form)
    sql = f"SELECT {CABECERA_COLUMNAS_CONSUMO} FROM OP WHERE {condicion} ORDER BY FECHA_I DESC, OP DESC"

    conn = None
    try:
        conn = get_factory_connection()
        cursor = conn.cursor()
        filas = _fetch_dicts(cursor, sql, params)
        cursor.close()
    finally:
        if conn is not None:
            conn.close()
    return filas, filtro


def _consultar_consumo_completo(form):
    """
    Cabeceras (con CMP/Materiales, CMO/Mano de obra, CCF/CF) + TODO el
    detalle real (op1 o Kardex, sin condiciones -- mismo criterio de fuente
    que `_detalle_crudo_orden`) de CUALQUIER orden en un rango de fechas --
    para el boton "Excel" del modulo "Consumo de ordenes" (ver
    PENDIENTES.md).

    A diferencia de `_consultar_cabeceras_rango` (cabeceras nada mas, para
    el listado en pantalla, detalle bajo demanda por orden), esta funcion
    trae el detalle de TODAS las ordenes del rango de una sola vez -- pero
    SIEMPRE en lotes (`_fetch_por_ops_en_lotes`), nunca una consulta por
    orden: op1 en un solo lote de consultas "OP IN (...)"; Kardex agrupado
    por la tabla resuelta segun FECHA_T (Kardex/KardexA/Kardexhi) y
    consultado en lotes de "OP_OC IN (...)" POR TABLA. Sin esto, un rango
    con miles de ordenes (recordar: este modulo no filtra por producto)
    haria una consulta a Factory por cada orden.

    El detalle (op1/Kardex) ya viene con "NOMBRE_COMPONENTE" -- JOIN contra
    MAESTRO (catálogo de productos, MISMA base Factory/EMP001_INV, ver
    `DETALLE_COLUMNAS_CON_NOMBRE`) por el
    código del ítem. Se decidió por JOIN y no por MASTER1.DESCRIP
    (EMP001_PROD, comparación teórica) porque ese campo viene vacío para la
    mayoría de códigos reales -- confirmado con evidencia real (ver
    PENDIENTES.md); MAESTRO sí tiene el nombre consistentemente.

    Devuelve (filas_export, filtro). `filas_export` es una lista PLANA: una
    fila por (orden, item de detalle) -- el dict de cabecera (ya con
    "TOTAL_COSTO" = CMP+CMO+CCF agregado y, tras `_anexar_consumo_teorico_lote`,
    "LOTES_TEORICOS") y "fuente" ("op1"/"kardex") se repiten en cada item de
    esa orden; cada item gana ademas "CONSUMO_TEORICO"/"PCT_EXCEDENTE"
    (comparacion contra MASTER/MASTER1, EMP001_PROD, en UN solo lote de
    consultas -- ver `_anexar_consumo_teorico_lote`). Las ordenes SIN
    NINGUN item de detalle real se OMITEN por completo (decision de
    negocio confirmada: el Excel solo lista lo que tiene informacion real
    que mostrar).
    """
    condicion, params, filtro = _construir_filtro_fechas(form)
    sql_cabecera = f"SELECT {CABECERA_COLUMNAS_EXPORT} FROM OP WHERE {condicion} ORDER BY FECHA_I DESC, OP DESC"

    conn = None
    try:
        conn = get_factory_connection()
        cursor = conn.cursor()
        cabecera_filas = _fetch_dicts(cursor, sql_cabecera, params)

        ops = [f["OP"] for f in cabecera_filas]
        cod_por_op = {f["OP"]: f.get("COD") for f in cabecera_filas}
        fecha_t_por_op = {f["OP"]: f.get("FECHA_T") for f in cabecera_filas}

        # Las ordenes farmaceuticas (2B/2C) ya NO leen su detalle de Kardex
        # (ver `_detalle_crudo_orden`): el detalle sale de op1 para TODAS.
        # Kardex solo se sigue consultando para "DES (Nota)" (abajo).
        ops_farma = {op for op in ops if _regla_desperdicio(cod_por_op.get(op)) is _regla_farmaceutica}

        detalle_por_op = {}

        filas_op1 = _fetch_por_ops_en_lotes(
            cursor, ops,
            lambda marcadores: (
                f"SELECT {DETALLE_COLUMNAS_CON_NOMBRE} FROM op1 o "
                f"LEFT JOIN MAESTRO ON MAESTRO.COD = o.COD WHERE o.OP IN ({marcadores}) "
                f"ORDER BY o.Id"
            ),
        )
        for f in filas_op1:
            detalle_por_op.setdefault(f["OP"], []).append(f)

        # "DES (Nota)" (cabecera del Excel) sigue saliendo del campo DES de
        # Kardex -- op1 no tiene DES --, asi que para las ordenes farma se
        # consulta Kardex SOLO por (OP_OC, DES), una tabla por FECHA_T como
        # siempre (Kardex/KardexA/Kardexhi, ver `_tabla_kardex_por_fecha`).
        # Ya NO alimenta el detalle ni ninguna cantidad.
        ops_por_tabla = {}
        for op in ops_farma:
            tabla = _tabla_kardex_por_fecha(fecha_t_por_op.get(op))
            if tabla is None:
                continue
            ops_por_tabla.setdefault(tabla, []).append(op)

        des_por_op = {}
        for tabla, ops_tabla in ops_por_tabla.items():
            if tabla not in KARDEX_TABLAS_VALIDAS:
                raise ValueError(f"Tabla Kardex no válida: {tabla!r}")
            filas_tabla = _fetch_por_ops_en_lotes(
                cursor, ops_tabla,
                lambda marcadores, _tabla=tabla: (
                    f"SELECT k.OP_OC, k.DES FROM {_tabla} k WHERE k.OP_OC IN ({marcadores})"
                ),
            )
            for f in filas_tabla:
                des_por_op.setdefault(f["OP_OC"], []).append(f.get("DES"))

        cursor.close()
    finally:
        if conn is not None:
            conn.close()

    filas_export = []
    for cab in cabecera_filas:
        op = cab["OP"]
        items = detalle_por_op.get(op) or []
        if not items:
            continue
        cmp_ = cab.get("CMP") or 0
        cmo = cab.get("CMO") or 0
        ccf = cab.get("CCF") or 0
        cab_export = dict(cab)
        cab_export["TOTAL_COSTO"] = cmp_ + cmo + ccf
        # Clase OP / Tamaño / CEN -- columnas nuevas del Excel (pedido
        # explícito de negocio, ver PENDIENTES.md). CEN es CHAR(4) en OP,
        # requiere .strip(); "Clase OP" son los 4 primeros caracteres del
        # código de producto de la OP (mismo criterio de prefijo que ya usa
        # el resto de la app, ej. PREFIJOS_PRODUCTO_VALIDOS).
        cab_export["CLASE_OP"] = (str(cab.get("COD") or "")).strip()[:4] or None
        cab_export["TAMANO"] = _extraer_tamano_ml(cab.get("NOM"))
        cab_export["CEN"] = (str(cab.get("CEN") or "")).strip() or None
        # "DES (Nota)" -- pedido explícito de negocio (ver PENDIENTES.md,
        # caso real OP 466602): cuando algún ítem de detalle trae en su
        # campo DES (Kardex; op1 no tiene DES, queda None) una nota REAL de
        # desperdicio (patrón "DES X ...", MISMO criterio que
        # `_es_fila_desperdicio` del módulo protegido -- no se duplica el
        # regex), se sube esa nota a nivel de cabecera para el Excel. Los
        # DES que son solo un número de referencia (ej. "50909") NO
        # cuentan. Si hay más de una nota DISTINTA en la misma orden, se
        # listan todas separadas por " | " (no se descarta información
        # silenciosamente); si es la misma nota repetida (caso normal, un
        # componente repartido en varias filas), sale una sola vez.
        notas_des = []
        for des in des_por_op.get(op, []):
            if _es_fila_desperdicio(des):
                des_limpio = str(des).strip()
                if des_limpio not in notas_des:
                    notas_des.append(des_limpio)
        cab_export["DES_NOTA"] = " | ".join(notas_des) if notas_des else None
        fuente = FUENTE_OP1_FARMA if op in ops_farma else "op1"
        for item in items:
            # "Clase Prod" -- los 4 primeros caracteres del código del ítem
            # de detalle (el producto que se CONSUME, no el de la OP).
            item = dict(item)
            item["CLASE_PROD"] = (str(item.get("COD") or "")).strip()[:4] or None
            filas_export.append({"cabecera": cab_export, "fuente": fuente, "detalle": item})

    _anexar_consumo_teorico_lote(filas_export)
    _completar_suma_producto_unicos(filas_export)

    # NO se consolidan filas: op1 ya trae UNA fila por (OP, codigo, lote) --
    # verificado con datos reales (nov-2026, 9.664 filas de op1: 0 grupos
    # repetidos) --, exactamente lo que muestra el ERP. Colapsar por codigo
    # fusionaria lotes que el ERP muestra separados.
    return filas_export, filtro


def _completar_suma_producto_unicos(filas_export):
    """
    Columna "Suma producto" del Excel de "Consumo de ordenes" -- pedido
    explicito de negocio (13-dic-2026, "por temas de analisis"): los
    componentes que NO se repiten dentro de su OP (un solo codigo, un solo
    lote) tambien muestran su cantidad en "Suma producto".

    La regla de los que SI se repiten NO cambia (`_marcar_suma_producto`):
    el total va en la fila de MAYOR consumo y las demas del grupo quedan
    vacias. Aqui solo se llenan los grupos de EXACTAMENTE 1 fila, con el
    mismo "consumo real" que usa todo el modulo (`_consumo_real_fila`).

    Mismas exclusiones que el calculo del consumo teorico: se omite el
    codigo vacio y la fila cuyo codigo es el del producto de la propia OP
    (no es un componente consumido). Solo afecta al Excel: esta funcion se
    llama unicamente desde `_consultar_consumo_completo`; la pantalla
    (`_detalle_crudo_orden`) no cambia.
    """
    grupos = {}
    for registro in filas_export:
        cod_op = str(registro["cabecera"].get("COD") or "").strip()
        cod = str(registro["detalle"].get("COD") or "").strip()
        if not cod or cod == cod_op:
            continue
        grupos.setdefault((registro["cabecera"]["OP"], cod), []).append(registro)

    for registros in grupos.values():
        if len(registros) == 1:
            unico = registros[0]
            unico["SUMA_PRODUCTO_TOTAL"] = _consumo_real_fila(
                unico["detalle"], unico["fuente"])


# Rango maximo (dias) del comparativo en PANTALLA. Un mes completo tarda ~9 s
# (nov-2026: 2.363 ordenes, 14.098 filas) y el tiempo crece lineal; el
# servidor (gunicorn) corta peticiones largas, asi que se acota. No aplica al
# Excel, que conserva su comportamiento.
MAX_DIAS_COMPARATIVO = 62


def _validar_dias_maximos(form, max_dias=MAX_DIAS_COMPARATIVO):
    """Lanza ValueError si el rango de fechas supera `max_dias` dias.
    Reutiliza las validaciones de `_construir_filtro_fechas` (obligatorias,
    formato, desde <= hasta)."""
    _, _, filtro = _construir_filtro_fechas(form)
    desde = datetime.strptime(filtro["fecha_desde"], "%Y-%m-%d").date()
    hasta = datetime.strptime(filtro["fecha_hasta"], "%Y-%m-%d").date()
    dias = (hasta - desde).days + 1
    if dias > max_dias:
        raise ValueError(
            f"El rango es de {dias} días y el máximo en pantalla es {max_dias}. "
            "Acórtalo (el Excel sí admite rangos más largos).")


def _comparativo_por_orden(filas_export):
    """
    Dataset del comparativo "consumo real vs teorico" (modulo "Consumo de
    ordenes", ver PENDIENTES.md): una entrada por OP con sus componentes ya
    agrupados por CODIGO. Parte de `_consultar_consumo_completo` (una fila por
    OP + codigo + lote, ya con CONSUMO_TEORICO/PCT_EXCEDENTE) y NO recalcula
    el teorico ni el %: usa los de esa funcion, asi pantalla y Excel nunca
    discrepan.

    Por componente: `consumo` = suma del consumo real de sus lotes (mismo
    `_consumo_real_fila` del resto del modulo), `lotes` = [{lote, cant}],
    `teorico`/`pct` tal cual los calculo `_anexar_consumo_teorico_lote` (None
    si no hay teorico: sin fila en MASTER1, consumo <= 0 o sin lotes
    teoricos), `dif` = consumo - teorico (None sin teorico) y `ud` = unidad
    (op1.UD, vacia si Factory no la trae).

    Se omite el codigo vacio y la fila del propio producto de la OP (no es un
    componente consumido), mismo criterio que el consumo teorico. No se
    calcula NINGUN total entre componentes: unidades distintas (kg, m, UN...)
    no se pueden sumar. Los JSON-safe: todo float/str/None (pyodbc devuelve
    Decimal y `|tojson` de Jinja no lo serializa).
    """
    def _num(v):
        return float(v) if v is not None else None

    def _fecha(v):
        return v.strftime("%Y-%m-%d") if v is not None else None

    ordenes = {}
    for r in filas_export:
        cab, det = r["cabecera"], r["detalle"]
        op = cab["OP"]
        cod_op = str(cab.get("COD") or "").strip()
        cod = str(det.get("COD") or "").strip()
        if op not in ordenes:
            ordenes[op] = {
                "OP": op,
                "COD": cod_op,
                "NOM": (str(cab.get("NOM") or "")).strip(),
                "CEN": cab.get("CEN"),
                "CANTP": _num(cab.get("CANTP")),
                "CANTE": _num(cab.get("CANTE")),
                "FECHA_I": _fecha(cab.get("FECHA_I")),
                "FECHA_T": _fecha(cab.get("FECHA_T")),
                "LOTES_TEORICOS": _num(cab.get("LOTES_TEORICOS")),
                "comps": {},
            }
        if not cod or cod == cod_op:
            continue
        comps = ordenes[op]["comps"]
        if cod not in comps:
            comps[cod] = {
                "cod": cod,
                "nombre": (str(det.get("NOMBRE_COMPONENTE") or "")).strip(),
                "ud": (str(det.get("UD") or "")).strip(),
                "lotes": [],
                "consumo": 0.0,
                "teorico": _num(r.get("CONSUMO_TEORICO")),
                "pct": _num(r.get("PCT_EXCEDENTE")),
            }
        valor = _consumo_real_fila(det, r["fuente"])
        comp = comps[cod]
        comp["lotes"].append({"lote": (str(det.get("LOTE") or "")).strip(), "cant": valor})
        comp["consumo"] += valor

    resultado = []
    for o in ordenes.values():
        lista = list(o["comps"].values())
        if not lista:
            continue
        for c in lista:
            c["consumo"] = round(c["consumo"], 4)
            c["dif"] = round(c["consumo"] - c["teorico"], 4) if c["teorico"] is not None else None
        o["comps"] = lista
        resultado.append(o)
    return resultado


def _consultar_master(cursor, cod):
    """
    Consulta el maestro de producto (base EMP001_PROD, tabla MASTER) por
    codigo EXACTO -- de aca sale `LMIN`, el tamaño de lote teorico usado para
    "Lotes teoricos" y el consumo teorico (ver `_calcular_consumo_teorico`).
    Devuelve el dict de la fila o None si el codigo no existe en MASTER.
    """
    sql = f"SELECT {MASTER_COLUMNAS} FROM MASTER WHERE COD = ?"
    filas = _fetch_dicts(cursor, sql, [cod])
    return filas[0] if filas else None


def _consultar_master1(cursor, codp, cod):
    """
    Consulta el detalle (BOM) del maestro de producto (base EMP001_PROD,
    tabla MASTER1) para UN componente especifico de UN producto padre --
    `CANT` es la cantidad teorica de ese componente por cada LMIN unidades
    (un "lote") del producto padre. Devuelve el dict de la fila o None si no
    hay dato teorico para ese componente.
    """
    sql = f"SELECT {MASTER1_COLUMNAS} FROM MASTER1 WHERE CODP = ? AND COD = ?"
    filas = _fetch_dicts(cursor, sql, [codp, cod])
    return filas[0] if filas else None


def _consumo_real_fila(fila, fuente):
    """
    Cantidad real consumida de una fila de detalle, segun la fuente -- MISMO
    criterio de "consumo real" que ya usa el calculo de desperdicio en cada
    tabla: op1 usa CANT1 con fallback a CANT por fila (ver
    `_sumar_cant1_2a`); Kardex no tiene CANT1, usa CANT directo (ver
    glosario en CLAUDE.md). `FUENTE_OP1_FARMA` (op1 de una orden 2B/2C) tambien
    usa CANT directo -- es lo que muestra el ERP; CANT1 no es confiable en
    farma (ver esa constante). Cae en la rama final, igual que Kardex.
    """
    if fuente == "op1":
        cant1 = fila.get("CANT1")
        if cant1 is not None and cant1 > 0:
            return float(cant1)
        cant = fila.get("CANT")
        return float(cant) if cant is not None else 0.0
    cant = fila.get("CANT")
    return float(cant) if cant is not None else 0.0


def _consumo_teorico_y_pct(lotes_teoricos, cant_master1, consumo_real):
    """
    Formula compartida del consumo teorico (ver `_calcular_consumo_teorico`
    para el detalle de negocio): consumo_teorico = lotes_teoricos ×
    cant_master1; % excedente = (consumo_real − consumo_teorico) /
    consumo_teorico × 100 -- None si consumo_teorico da 0 (division no
    definida). Extraida aparte para que el calculo de UNA orden
    (`_calcular_consumo_teorico`, AJAX del acordeon) y el calculo en LOTE
    de MUCHAS ordenes (`_anexar_consumo_teorico_lote`, export Excel) usen
    EXACTAMENTE la misma formula -- no duplicarla.
    """
    consumo_teorico = lotes_teoricos * float(cant_master1)
    pct = None
    if consumo_teorico != 0:
        pct = round((consumo_real - consumo_teorico) / consumo_teorico * 100, 2)
    return round(consumo_teorico, 2), pct


def _marcar_suma_producto(grupos):
    """
    Anotación visual (pedido explícito de negocio, ver PENDIENTES.md, caso
    real OP 466602 / componente "2B02006350" repartido en 2 ítems: 11200 +
    246 = 11446): un componente repetido dentro de la MISMA orden ya suma
    su consumo real antes de comparar contra el teórico (ver
    `_calcular_consumo_teorico`/`_anexar_consumo_teorico_lote`) -- correcto,
    pero invisible: el % Excedente no se veía relacionado con ninguna suma
    concreta en pantalla.

    `grupos`: dict clave -> lista de (fila, valor_consumo_real) de las
    filas de ESE componente (ya excluidas autorreferencia/código vacío,
    mismas claves que ya arma cada llamador para `consumo_real_por_*`).
    Para cada grupo de 2+ filas cuyo % Excedente SÍ se pudo calcular
    (condición ya resuelta por el llamador: si se calculó, todas las filas
    del grupo comparten el mismo valor no-None), marca la fila de MAYOR
    consumo real con "SUMA_PRODUCTO_TOTAL" (suma de TODAS las filas del
    grupo -- generalizado a N repeticiones, no solo 2) y
    "SUMA_PRODUCTO_DESGLOSE" (lista de los valores individuales, de mayor a
    menor, para el "(11200 + 246)" que se muestra en pantalla/Excel). Las
    demás filas del grupo (y los grupos de 1 sola fila, o donde el cálculo
    no se pudo hacer) quedan como estaban -- el llamador debe inicializar
    ambas claves en None antes de llamar a esta función.
    """
    for pares in grupos.values():
        if len(pares) < 2:
            continue
        if not any(f.get("PCT_EXCEDENTE") is not None for f, _ in pares):
            continue
        pares_ordenados = sorted(pares, key=lambda p: p[1], reverse=True)
        fila_principal = pares_ordenados[0][0]
        fila_principal["SUMA_PRODUCTO_TOTAL"] = sum(v for _, v in pares)
        fila_principal["SUMA_PRODUCTO_DESGLOSE"] = [v for _, v in pares_ordenados]


def _consultar_master_lote(cursor, cods):
    """
    MASTER para un CONJUNTO de códigos de producto, en lotes
    (`_fetch_por_ops_en_lotes`) -- evita una consulta por producto cuando
    hace falta el teórico de MUCHAS órdenes a la vez (export Excel de
    "Consumo de órdenes"). Devuelve dict `cod -> fila de MASTER` (claves
    recortadas con `.strip()`: MASTER suele traer `COD`/`CODP` con relleno
    de espacios por ser columnas de ancho fijo).
    """
    filas = _fetch_por_ops_en_lotes(
        cursor, list(cods),
        lambda marcadores: f"SELECT {MASTER_COLUMNAS} FROM MASTER WHERE COD IN ({marcadores})",
    )
    resultado = {}
    for f in filas:
        resultado.setdefault(str(f["COD"]).strip(), f)
    return resultado


def _consultar_master1_lote(cursor, codps):
    """
    MASTER1 para un CONJUNTO de códigos de producto PADRE, en lotes --
    trae TODO el BOM de esos productos de una sola vez (nunca fila por
    fila). Devuelve dict `(CODP, COD) -> fila de MASTER1` (claves
    recortadas con `.strip()`, mismo motivo que `_consultar_master_lote`).
    Si hay filas duplicadas para el mismo (CODP, COD), se queda con la
    PRIMERA -- mismo criterio que `_consultar_master1` (`filas[0]`).
    """
    filas = _fetch_por_ops_en_lotes(
        cursor, list(codps),
        lambda marcadores: f"SELECT {MASTER1_COLUMNAS} FROM MASTER1 WHERE CODP IN ({marcadores})",
    )
    resultado = {}
    for f in filas:
        clave = (str(f["CODP"]).strip(), str(f["COD"]).strip())
        resultado.setdefault(clave, f)
    return resultado


def _anexar_consumo_teorico_lote(filas_export):
    """
    Version en LOTE de `_calcular_consumo_teorico` -- agrega "Lotes
    teóricos" (cabecera, una vez por OP) y "Consumo teórico"/"%
    Excedente" (por cada fila) a TODO `filas_export` de una sola vez, para
    el botón "Excel" de "Consumo de órdenes" (que puede cubrir miles de
    órdenes/ítems -- a diferencia del detalle de una sola orden que pide
    el acordeón por AJAX). Un solo lote de consultas a MASTER (códigos de
    producto únicos del export) y otro a MASTER1 (BOM completo de esos
    mismos productos) -- NUNCA una consulta por orden ni por componente
    (ver PENDIENTES.md).

    El NOMBRE del componente ("NOMBRE_COMPONENTE") NO sale de aquí -- ya
    viene en cada "detalle" desde `_consultar_consumo_completo` (JOIN
    contra MAESTRO al traer op1/Kardex), completamente independiente de
    esta función y sus exclusiones.

    Misma fórmula exacta que `_calcular_consumo_teorico`
    (`_consumo_teorico_y_pct`). "CONSUMO_TEORICO"/"PCT_EXCEDENTE" exigen
    todas las condiciones (código distinto al de la propia OP, consumo
    real > 0, lotes_teoricos disponible, fila en MASTER1 con CANT).

    Un mismo componente puede repartirse en VARIOS ítems de una misma OP
    (mismo código, distinto LOTE/movimiento -- ej. OP 466634:
    "2C01003733" en 3 ítems). El consumo real usado para "% Excedente" es
    la SUMA de esos ítems DENTRO DE LA MISMA OP (nunca entre órdenes
    distintas), no el valor de cada ítem por separado -- mismo criterio
    que `_calcular_consumo_teorico`, ver esa función para el detalle.

    Modifica `filas_export` IN-PLACE. Si EMP001_PROD no responde, degrada
    sola (todo en None) sin romper el resto del Excel -- mismo criterio de
    `_detalle_crudo_orden` con el detalle de una sola orden.
    """
    if not filas_export:
        return

    cods_producto = {
        str(r["cabecera"].get("COD") or "").strip()
        for r in filas_export if r["cabecera"].get("COD")
    }

    master_por_cod, master1_por_par = {}, {}
    conn = None
    try:
        conn = get_emp001_prod_connection()
        cursor = conn.cursor()
        master_por_cod = _consultar_master_lote(cursor, cods_producto)
        master1_por_par = _consultar_master1_lote(cursor, cods_producto)
        cursor.close()
    except Exception:
        pass
    finally:
        if conn is not None:
            conn.close()

    consumo_real_por_op_componente = {}
    filas_por_op_componente = {}
    for registro in filas_export:
        cab = registro["cabecera"]
        op = cab["OP"]
        cod_op = str(cab.get("COD") or "").strip()
        det = registro["detalle"]
        cod_componente = str(det.get("COD") or "").strip()
        if not cod_componente or cod_componente == cod_op:
            continue
        clave = (op, cod_componente)
        valor = _consumo_real_fila(det, registro["fuente"])
        consumo_real_por_op_componente[clave] = (
            consumo_real_por_op_componente.get(clave, 0.0) + valor
        )
        filas_por_op_componente.setdefault(clave, []).append((registro, valor))

    lotes_teoricos_por_op = {}
    for registro in filas_export:
        cab = registro["cabecera"]
        op = cab["OP"]
        cod_op = str(cab.get("COD") or "").strip()

        if op not in lotes_teoricos_por_op:
            cante = cab.get("CANTE")
            master = master_por_cod.get(cod_op)
            lt = None
            if master and master.get("LMIN") and cante is not None and float(cante) > 0:
                lt = round(float(cante) / float(master["LMIN"]), 4)
            lotes_teoricos_por_op[op] = lt
            cab["LOTES_TEORICOS"] = lt

        registro["CONSUMO_TEORICO"] = None
        registro["PCT_EXCEDENTE"] = None
        registro["SUMA_PRODUCTO_TOTAL"] = None
        registro["SUMA_PRODUCTO_DESGLOSE"] = None

        lotes_teoricos = lotes_teoricos_por_op[op]
        det = registro["detalle"]
        cod_componente = str(det.get("COD") or "").strip()
        if not cod_componente or cod_componente == cod_op:
            continue

        m1 = master1_por_par.get((cod_op, cod_componente))
        if lotes_teoricos is None:
            continue
        consumo_real_total = consumo_real_por_op_componente.get((op, cod_componente), 0.0)
        if consumo_real_total <= 0:
            continue
        if m1 is None or m1.get("CANT") is None:
            continue

        registro["CONSUMO_TEORICO"], registro["PCT_EXCEDENTE"] = _consumo_teorico_y_pct(
            lotes_teoricos, m1["CANT"], consumo_real_total)

    _marcar_suma_producto(filas_por_op_componente)


def _calcular_consumo_teorico(cursor_emp001, cabecera, fuente, filas):
    """
    Calcula "Lotes teoricos" (cabecera) y, por cada fila de componente del
    detalle real, el consumo teorico y el % de excedente contra MASTER/
    MASTER1 (base EMP001_PROD) -- ver PENDIENTES.md para el detalle de
    negocio y la validacion con la OP 466142 / producto 2C01007609.

    Formula: lotes_teoricos = CANTE / LMIN (MASTER, por el codigo de
    producto de la propia OP); por cada componente, consumo_teorico =
    lotes_teoricos * CANT (MASTER1, CODP=codigo de la OP, COD=codigo del
    componente); % excedente = (consumo_real - consumo_teorico) /
    consumo_teorico * 100 -- puede salir NEGATIVO (consumo real por debajo
    del teorico) y se deja tal cual, sin forzar a 0.

    Modifica `filas` in-place, agregando a CADA fila (incluida la excluida)
    las claves CONSUMO_TEORICO/PCT_EXCEDENTE (None cuando no aplica), para
    que TODAS las filas expongan las mismas claves y la tabla de detalle en
    el cliente (que arma las columnas a partir de la PRIMERA fila) no
    pierda la columna en las demas.

    El NOMBRE del componente ya NO sale de aquí -- viene directo en `filas`
    como "NOMBRE_COMPONENTE" (JOIN contra MAESTRO al consultar el detalle,
    ver `DETALLE_COLUMNAS_CON_NOMBRE`), así que
    no depende para nada de esta función ni de sus exclusiones -- se
    descartó MASTER1.DESCRIP como fuente del nombre porque viene vacío
    para la mayoría de códigos reales (confirmado con evidencia real, ver
    PENDIENTES.md).

    "CONSUMO_TEORICO"/"PCT_EXCEDENTE" SI exigen todas las condiciones: se
    EXCLUYE del calculo la fila cuyo COD es igual al codigo de producto de
    la propia OP (esa fila no es un componente consumido -- ver
    PENDIENTES.md, confirmado con el ejemplo real) y las filas con consumo
    real <= 0. Un componente sin fila en MASTER1 queda excluido
    individualmente (sin dato teorico), sin bloquear los demas.

    IMPORTANTE -- un mismo componente puede aparecer en VARIAS filas del
    detalle real (un mismo código repartido en varios lotes/movimientos,
    ej. OP 466634: "2C01003733" en 3 filas con distinto LOTE). El consumo
    real usado para "% Excedente" es la SUMA de esas filas, NO el valor de
    cada fila por separado -- comparar una fracción del consumo contra el
    consumo TOTAL teórico da un % completamente distorsionado (confirmado
    con esa misma OP: -58,26 %/-58,26 %/-83,48 % por fila vs 0 % real al
    sumar las 3, ver PENDIENTES.md). "Consumo teórico" no se ve afectado
    (ya era el mismo, constante, para las 3 filas de un mismo código,
    porque depende solo de lotes_teoricos y MASTER1 -- nunca de cuántas
    filas tenga el componente).

    Además, cuando un componente SÍ se pudo calcular y aparece en 2+ filas,
    la fila de mayor consumo real gana "SUMA_PRODUCTO_TOTAL"/
    "SUMA_PRODUCTO_DESGLOSE" (ver `_marcar_suma_producto`) -- puramente
    visual, para que la suma detrás del % Excedente se entienda de un
    vistazo en pantalla (pedido explícito de negocio, caso real OP 466602 /
    "2B02006350", ver PENDIENTES.md). No afecta el cálculo.

    Devuelve (lotes_teoricos, motivo) -- motivo solo se llena cuando
    lotes_teoricos es None (explica por que no se pudo calcular).
    """
    cod_op = str((cabecera or {}).get("COD") or "").strip()
    cante = (cabecera or {}).get("CANTE")

    lotes_teoricos = None
    motivo = None
    if not cod_op:
        motivo = "La orden no tiene código de producto."
    elif cante is None or float(cante) <= 0:
        motivo = "Cantidad entregada (CANTE) es 0 o no está definida."
    else:
        master = _consultar_master(cursor_emp001, cod_op)
        if master is None:
            motivo = "Producto no encontrado en MASTER (EMP001_PROD)."
        elif not master.get("LMIN"):
            motivo = "LMIN no está definido para este producto en MASTER."
        else:
            lotes_teoricos = round(float(cante) / float(master["LMIN"]), 4)

    consumo_real_por_componente = {}
    filas_por_componente = {}
    for fila in filas:
        cod_componente = str(fila.get("COD") or "").strip()
        if not cod_componente or cod_componente == cod_op:
            continue
        valor = _consumo_real_fila(fila, fuente)
        consumo_real_por_componente[cod_componente] = (
            consumo_real_por_componente.get(cod_componente, 0.0) + valor
        )
        filas_por_componente.setdefault(cod_componente, []).append((fila, valor))

    for fila in filas:
        fila["CONSUMO_TEORICO"] = None
        fila["PCT_EXCEDENTE"] = None
        fila["SUMA_PRODUCTO_TOTAL"] = None
        fila["SUMA_PRODUCTO_DESGLOSE"] = None

        cod_componente = str(fila.get("COD") or "").strip()
        if not cod_componente or cod_componente == cod_op:
            continue

        m1 = _consultar_master1(cursor_emp001, cod_op, cod_componente)
        if lotes_teoricos is None:
            continue
        consumo_real_total = consumo_real_por_componente.get(cod_componente, 0.0)
        if consumo_real_total <= 0:
            continue
        if m1 is None or m1.get("CANT") is None:
            continue

        fila["CONSUMO_TEORICO"], fila["PCT_EXCEDENTE"] = _consumo_teorico_y_pct(
            lotes_teoricos, m1["CANT"], consumo_real_total)

    _marcar_suma_producto(filas_por_componente)

    return lotes_teoricos, motivo


def _detalle_crudo_orden(op):
    """
    Detalle SIN filtrar y SIN calcular de una unica OP -- modulo "Consumo de
    ordenes". Reutiliza `_regla_desperdicio` (paquete de la Fase 0) SOLO
    para decidir la FUENTE del detalle (op1 vs Kardex, mismo criterio que el
    calculo de desperdicio -- 2B/2C va a Kardex, todo lo demas a op1), pero
    sin aplicar ninguna de las condiciones que ese calculo si usa: sin
    filtro de COD en op1 (alla se limita a '2A0%'/'2A62%' para el consumo),
    sin lista blanca en Kardex (`_en_lista_blanca_detalle_kardex`), sin
    fallback CANT1->CANT, sin parsear la columna DES. Se muestra TODO lo que
    trae la tabla para esa OP.

    Ademas calcula "Lotes teoricos" y, por componente, el consumo teorico y
    el % de excedente contra MASTER/MASTER1 (base EMP001_PROD, ver
    `_calcular_consumo_teorico`). Esta parte es un EXTRA sobre el detalle
    crudo: si EMP001_PROD no responde, se degrada sola (lotes_teoricos=None
    con un motivo, filas sin las claves de consumo teorico) sin afectar el
    detalle real de op1/Kardex, que es el valor principal de esta vista.

    Devuelve {"op", "cabecera": dict|None, "fuente": "op1"|"kardex",
    "tabla_kardex": str|None, "filas": [...], "lotes_teoricos": float|None,
    "motivo_lotes": str|None}. Si la OP no existe, devuelve listas/campos
    vacios (no lanza error) -- degradacion segura para la vista JSON que
    consume esto.
    """
    conn = None
    try:
        conn = get_factory_connection()
        cursor = conn.cursor()
        cabecera_filas = _fetch_dicts(
            cursor, f"SELECT {CABECERA_COLUMNAS_CONSUMO} FROM OP WHERE OP = ?", [op])
        cabecera = cabecera_filas[0] if cabecera_filas else None
        cod = cabecera.get("COD") if cabecera else None

        # TODAS las ordenes (incluidas 2B/2C) leen op1, igual que el ERP.
        # Solo cambia la regla de "consumo real" en farma (ver
        # `FUENTE_OP1_FARMA`).
        filas = _fetch_dicts(
            cursor,
            f"SELECT {DETALLE_COLUMNAS_CON_NOMBRE} FROM op1 o "
            f"LEFT JOIN MAESTRO ON MAESTRO.COD = o.COD WHERE o.OP = ? ORDER BY o.Id",
            [op])
        es_farma = _regla_desperdicio(cod) is _regla_farmaceutica
        resultado = {
            "op": op, "cabecera": cabecera,
            "fuente": FUENTE_OP1_FARMA if es_farma else "op1",
            "tabla_kardex": None, "filas": filas,
        }
        cursor.close()
    finally:
        if conn is not None:
            conn.close()

    lotes_teoricos, motivo_lotes = None, None
    if cabecera is not None:
        conn_emp001 = None
        try:
            conn_emp001 = get_emp001_prod_connection()
            cursor_emp001 = conn_emp001.cursor()
            lotes_teoricos, motivo_lotes = _calcular_consumo_teorico(
                cursor_emp001, cabecera, resultado["fuente"], resultado["filas"])
            cursor_emp001.close()
        except Exception as exc:
            motivo_lotes = f"No se pudo consultar EMP001_PROD: {exc}"
        finally:
            if conn_emp001 is not None:
                conn_emp001.close()

    resultado["lotes_teoricos"] = lotes_teoricos
    resultado["motivo_lotes"] = motivo_lotes
    return resultado
