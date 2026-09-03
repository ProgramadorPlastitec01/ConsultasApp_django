"""
Reglas de calculo del % de desperdicio por producto (general/nota,
2A02/diferencia, farmaceutico/Kardex), helpers de clasificacion de nota
(ANULA, dimension, token de desperdicio), exclusion PP FILM y
clasificacion Automatico/Semi-automatico (familia 2C).
"""
import re

from .parser import _parse_desperdicio_nota
from .kardex import _es_fila_desperdicio


_TOKEN_DESPERDICIO_PATRON = re.compile(r"\b(?:DES|DS)\s*X?\s*\d", re.IGNORECASE)


def _nota_tiene_token_desperdicio(nota):
    """True si `nota` contiene una construcción "DES/DS [X] <dígito>"."""
    if not nota:
        return False
    return bool(_TOKEN_DESPERDICIO_PATRON.search(str(nota)))


# Detecta si el valor PEGADO a DES/DS es una DIMENSIÓN tipo "150*16.5" (error
# de captura de planta: alguien anotó unas medidas donde iba el desperdicio,
# no un desperdicio real). El ancla es al token DES/DS mismo (como el resto
# de estos patrones) — por diseño NO es una búsqueda libre de "num*num" en
# toda la nota, así "DES X 325 KG X ... 150*16.5" (con el "150*16.5" suelto,
# no pegado a ningún DES/DS) sigue parseando 325 normalmente.
_DIMENSION_PEGADA_PATRON = re.compile(r"\b(?:DES|DS)\s*(?:X\s*)?\d+\s*\*\s*\d", re.IGNORECASE)


def _nota_valor_es_dimension(nota):
    """True si el valor pegado a DES/DS en `nota` es una dimensión "num*num"."""
    if not nota:
        return False
    return bool(_DIMENSION_PEGADA_PATRON.search(str(nota)))


# Detecta si la nota marca la orden como ANULADA (cancelada/no producida).
# Patrón COMPARTIDO entre la regla GENERAL (ver _calcular_desperdicio) y el
# compuesto 2A02 (ver _calcular_desperdicio_2a02) — un solo lugar, verificado
# con datos reales (diagnóstico read-only, 229 órdenes ene-jul 2026: 0
# conflictos con un patrón de desperdicio parseable en la misma nota). "\b"
# es OBLIGATORIO: sin borde de palabra, "ANULA" suelto matchea dentro de
# palabras como "GRANULADOR" (falso positivo detectado y descartado en ese
# mismo diagnóstico).
_ANULACION_PATRON = re.compile(r"\bANULA", re.IGNORECASE)


def _nota_es_anulacion(nota):
    """True si `nota` marca la orden como anulada (ver _ANULACION_PATRON)."""
    return bool(_ANULACION_PATRON.search(str(nota or "")))


def _calcular_desperdicio(nota, suma_cant1, n_filas_2a):
    """
    Regla GENERAL de cálculo del porcentaje de desperdicio:
        porcentaje = valor_nota / suma_consumo * 100

    - valor_nota (KG): se extrae de la NOTA.
    - suma_cant1: suma de CANT1 del detalle op1 con COD LIKE '2A0%' o '2A62%'
      (base=100%).

    UNIDADES: valor_nota (kg) y suma_cant1 (kg) están en la MISMA unidad
    (kilogramos), confirmado con negocio; por eso el cociente da un % válido.

    suma_cant1 llega como decimal.Decimal desde pyodbc; se convierte a float
    antes de dividir. Devuelve un dict con los datos para la vista, incluyendo
    una alerta cuando no es posible calcular.

    CLASIFICACIÓN (confirmada con negocio; revierte parcialmente M2), en este
    ORDEN EXACTO:
      - Sin consumo real (suma_cant1 <= 0): SIN CÁLCULO — hueco de dato, no
        importa la nota (ni vacía ni con texto cambia esto). Este gate sigue
        siendo el PRIMERO, antes que cualquier lectura de la nota.
      - Con consumo > 0:
        (anulada) la nota marca la orden como ANULADA (_nota_es_anulacion,
            patrón _ANULACION_PATRON COMPARTIDO con la regla 2A02) -> SIN
            CÁLCULO explícito (alerta="Orden anulada — excluida del
            cálculo"), motivo="anulada" (se conserva para el badge visual,
            aunque la orden quede sin cálculo). Se evalúa AQUÍ, ANTES que
            (a)/(c)/(d)/(e)/(b), para que la detección NO dependa de que la
            nota además tenga o no un token DES/DS: verificado con datos
            reales (diagnóstico read-only, 229 órdenes con "ANULA" ene-jul
            2026, 0 conflictos con un patrón de desperdicio parseable en la
            misma nota) — protección explícita para el caso futuro "DES X
            ### ... ANULADA", que de otro modo caería en (d) y calcularía un
            % sobre una orden anulada. Una orden anulada es AUSENCIA de
            producción real, no una observación de "0% desperdicio": se
            excluye del ponderado en vez de diluirlo (revierte la Fase 2, que
            la trataba como 0% real).
        (a) nota vacía/solo espacios -> 0% REAL: hubo producción, no se
            registró desperdicio.
        (c) el valor pegado a DES/DS es una DIMENSIÓN ("150*16.5") -> 0% REAL:
            es un error de captura de planta (midieron, no reportaron
            desperdicio), se evalúa ANTES de parsear para que tolerar el
            número no termine capturando el "150" de la dimensión.
        (d) la nota parsea a un valor -> desperdicio = valor/consumo (igual
            que siempre).
        (e) la nota SÍ tiene un token DES/DS + dígito pero no logramos
            leerlo (no es dimensión, no parseó) -> SIN CÁLCULO + alerta
            "revisar": RED DE SEGURIDAD anti-enmascaramiento — esa nota
            puede esconder desperdicio real en un formato que no soportamos
            todavía (p. ej. el histórico "DS X 613.69"), así que NUNCA se
            fuerza a 0%.
        (b) cualquier otro texto sin token DES/DS (notas operativas: "CONS F
            18101 150*16.5", nombre de cliente, etc.) -> 0% REAL: la nota no
            intenta registrar un desperdicio, se interpreta igual que vacía.

    Esta es la regla por defecto; el punto de entrada por orden es
    _calcular_desperdicio_producto, que selecciona la regla según el producto.
    """
    suma_f = float(suma_cant1) if suma_cant1 is not None else 0.0
    nota_vacia = nota is None or not str(nota).strip()

    resultado = {
        "valor_nota": None,
        "suma_cant1": suma_cant1,
        "porcentaje": None,
        "alerta": None,
        "num_ponderado": None,
        "den_ponderado": None,
        "motivo": None,
    }

    if n_filas_2a == 0 or suma_f <= 0:
        resultado["alerta"] = "Sin consumo (2A0/2A62) para calcular"
        return resultado

    if _nota_es_anulacion(nota):
        # (anulada) SIN CÁLCULO explícito, evaluado ANTES del resto de la
        # nota: una orden anulada representa AUSENCIA de producción real, no
        # una observación válida de "0% desperdicio" -- se excluye del
        # ponderado (den_ponderado=None) en vez de diluirlo con den=consumo y
        # num=0. `motivo` se conserva (no es None) para el badge informativo
        # "Anulada" en la UI, aunque la orden quede sin cálculo.
        resultado["alerta"] = "Orden anulada — excluida del cálculo"
        resultado["motivo"] = "anulada"
        return resultado

    if nota_vacia:
        # (a) 0% real.
        resultado["porcentaje"] = 0.0
        resultado["num_ponderado"] = 0.0
        resultado["den_ponderado"] = suma_f
        return resultado

    if _nota_valor_es_dimension(nota):
        # (c) 0% real: dimensión pegada a DES/DS, error de captura.
        resultado["porcentaje"] = 0.0
        resultado["num_ponderado"] = 0.0
        resultado["den_ponderado"] = suma_f
        return resultado

    valor_nota = _parse_desperdicio_nota(nota)
    resultado["valor_nota"] = valor_nota

    if valor_nota is not None:
        # (d) nota parseada normalmente.
        resultado["porcentaje"] = round((float(valor_nota) / suma_f) * 100, 2)
        resultado["num_ponderado"] = valor_nota
        resultado["den_ponderado"] = suma_cant1
        return resultado

    if _nota_tiene_token_desperdicio(nota):
        # (e) red de seguridad: NO forzar a 0%, queda sin cálculo.
        resultado["alerta"] = "Formato de nota no encontrado (revisar)"
        return resultado

    # (b) 0% real: texto sin token de desperdicio.
    resultado["porcentaje"] = 0.0
    resultado["num_ponderado"] = 0.0
    resultado["den_ponderado"] = suma_f
    return resultado


# --- Reglas de desperdicio por producto ------------------------------------
# La mayoría de productos usan la regla GENERAL (leen el desperdicio de la
# NOTA). Algunos lo calculan distinto y se registran por prefijo de COD
# (startswith). Todas las reglas comparten una MISMA firma basada en un
# contexto (ctx) para poder intercambiarse desde el punto único de cálculo:
#     regla(ctx) -> dict(valor_nota, suma_cant1, porcentaje, alerta, metodo,
#                        desperdicio_kg, unidad, num_ponderado, den_ponderado)
# ctx trae todo lo que cualquier regla pueda necesitar (nota, consumo
# 2A0%+2A62%, CANTE de la cabecera, consumo de mezcla 2A01% y movimientos
# Kardex para la regla farmacéutica).
#
# Campos canónicos que TODA regla puebla para el resto de la app:
#   - metodo: 'nota' (leído de la nota) | 'diferencia' (consumido-entregado,
#     compuesto 2A02) | 'kardex' (leído de movimientos Kardex, farmacéutico
#     2B/2C). Sirve para mostrar etiquetas correctas.
#   - desperdicio_kg: kg (o unidad equivalente, ver `unidad`) de desperdicio
#     de la orden (None si no calculable).
#   - unidad: unidad del desperdicio/consumo de la orden ('KG' para nota y
#     diferencia, confirmado con negocio; la unidad real del movimiento para
#     kardex — 'UN', 'KG', etc. — o None si no se pudo determinar). Los %
#     siempre son comparables entre unidades; los kg/unidades ABSOLUTOS NO
#     deben sumarse entre órdenes de distinta unidad.
#   - num_ponderado / den_ponderado: numerador y denominador con que la orden
#     entra al PONDERADO de su grupo (None si no debe entrar). Regla por nota:
#     num = kg de la nota, den = consumo. Regla 2A02: num = kg por diferencia
#     (>=0), den = entregado (CANTE). Regla farmacéutica: num = Σ DES
#     parseado, den = Σ CANT de esas filas. Así Σnum/Σden×100 es coherente
#     entre métodos aunque un grupo (p. ej. por mes) mezcle varios de ellos.


def _regla_nota(ctx):
    """
    Regla GENERAL (manga 2A03, ducto 2A04, película 2A10 y demás): el
    desperdicio se LEE de la nota. Adapta _calcular_desperdicio (que NO se
    toca en su firma, solo se le agregó el caso 0% real) al contrato de
    contexto y agrega los campos canónicos.

    num_ponderado/den_ponderado/porcentaje ya vienen resueltos por
    _calcular_desperdicio para sus 5 casos (a-e: nota vacía, dimensión
    pegada, parseada, sin token, o sin cálculo) — aquí NO se recalculan para
    no perder los casos 0% real (valor_nota es None en (a)/(b)/(c), pero
    num_ponderado sí está en 0.0).
    """
    res = _calcular_desperdicio(ctx.get("nota"), ctx.get("suma_cant1"),
                                ctx.get("n_filas_2a"))
    res["metodo"] = "nota"
    # desperdicio_kg: valor_nota si fue parseada; 0.0 en el caso 0% real
    # (porcentaje calculado pero sin valor_nota); None si sigue sin cálculo.
    res["desperdicio_kg"] = (res.get("valor_nota") if res.get("valor_nota") is not None
                             else (0.0 if res.get("porcentaje") is not None else None))
    res["unidad"] = "KG"
    return res


def _calcular_desperdicio_2a02(entregado, suma_2a01, n_filas_2a01, nota=None):
    """
    Regla del COMPUESTO de mezcla/peletizado (prefijo 2A02). El desperdicio se
    obtiene por DIFERENCIA entre consumo y producción (NO lee la nota para
    ese cálculo):

        entregado (producido) = CANTE de la cabecera OP (kg).
        consumido             = Σ CANT1 del detalle op1 con COD LIKE '2A01%'
                                (mezcla; NO el 2A0%+2A62% de la regla general).
        desperdicio (kg)      = consumido - entregado.
        % = desperdicio / entregado * 100      (denominador = ENTREGADO).

    Validación de referencia (OP 436615): entregado 3570, consumido 3672.40 ->
    desperdicio 102.40 -> 102.40/3570*100 = 2.87% (NO 2.79%, que sería sobre lo
    consumido; el denominador es lo ENTREGADO).

    ÚNICA excepción donde SÍ se mira la nota: dentro del caso CANTE=0 (ver
    abajo), como condición ADICIONAL — nunca reemplaza el gate CANTE=0, ni se
    usa en ningún otro caso (consumido<entregado, sin filas 2A01, CANTE>0).
    """
    consumido = float(suma_2a01) if suma_2a01 is not None else 0.0
    ent = float(entregado) if entregado is not None else 0.0

    resultado = {
        "valor_nota": None,          # esta regla NO usa la nota para el cálculo
        "suma_cant1": suma_2a01,     # consumo relevante = mezcla 2A01
        "porcentaje": None,
        "alerta": None,
        "metodo": "diferencia",
        "entregado": entregado,      # CANTE (kg producido)
        "desperdicio_kg": None,
        "unidad": "KG",
        "num_ponderado": None,
        "den_ponderado": None,
        "motivo": None,
    }
    # Orden 2A02 sin filas 2A01 (consumido = 0): no forzar un número.
    if n_filas_2a01 == 0 or consumido <= 0:
        resultado["alerta"] = "Sin consumo de mezcla (2A01) para calcular"
        return resultado
    # Entregado (CANTE) = 0: verificado con datos reales (diagnóstico read-only,
    # 1047 órdenes ene-jul 2026) que las 8 órdenes en esta condición son TODAS
    # anulaciones por error de captura ("ANULADA ERROR ..."), nunca casos sin
    # anotar. Por eso, DENTRO de este gate (no lo reemplaza), se distingue con
    # _nota_es_anulacion (patrón centralizado _ANULACION_PATRON, compartido
    # con la regla general — ver _calcular_desperdicio):
    #   - nota menciona anulación ("ANULA...") -> SIN CÁLCULO explícito: la
    #     orden se anuló, no hubo producción real que evaluar -- se EXCLUYE
    #     del ponderado (no se cuenta como calculada, revierte la Fase 2 que
    #     la trataba como 0% real). `motivo="anulada"` se conserva para el
    #     badge visual "Anulada" en la UI.
    #   - cualquier otro caso (nota vacía, sin "ANULA", u otro texto) -> SIGUE
    #     "sin cálculo" (comportamiento actual, sin cambios): decisión
    #     CONSERVADORA a propósito, para no forzar un 0% ante un caso de
    #     CANTE=0 no visto/no verificado todavía.
    if ent <= 0:
        if _nota_es_anulacion(nota):
            resultado["alerta"] = "Orden anulada — excluida del cálculo"
            resultado["motivo"] = "anulada"
            return resultado
        resultado["alerta"] = "Sin cantidad entregada (CANTE) para calcular"
        return resultado

    desperdicio = consumido - ent
    # Consumido < entregado -> desperdicio negativo, sin sentido físico: se
    # reporta 0% (no se muestran porcentajes negativos) y la orden queda
    # visible. Decisión de negocio confirmada.
    if desperdicio < 0:
        desperdicio = 0.0

    resultado["desperdicio_kg"] = round(desperdicio, 2)
    resultado["porcentaje"] = round((desperdicio / ent) * 100, 2)
    # Ponderado: num = kg de desperdicio (>=0), den = entregado (CANTE).
    resultado["num_ponderado"] = desperdicio
    resultado["den_ponderado"] = ent
    return resultado


def _regla_compuesto_2a01(ctx):
    """
    Adapta la regla del compuesto (2A02) al contrato de contexto. `nota` ya
    viene en ctx (armado una sola vez para todas las reglas en
    _calcular_desperdicio_producto) — aquí se extrae SOLO para el caso
    CANTE=0 (ver _calcular_desperdicio_2a02), no cambia el resto de la regla.
    """
    return _calcular_desperdicio_2a02(ctx.get("cante"), ctx.get("suma_2a01"),
                                      ctx.get("n_filas_2a01"), ctx.get("nota"))


def _calcular_desperdicio_farmaceutico(num_kardex, den_kardex, n_filas_des,
                                       n_filas_usadas, unidad, tabla_kardex=None,
                                       cante=None):
    """
    Regla FARMACÉUTICA (prefijos 2B/2C). La NOTA de la OP está BLOQUEADA para
    estos productos; el desperdicio se lee de los movimientos Kardex (ver
    _sumar_kardex_farmaceutico, hoy UNA sola tabla resuelta por FECHA_T, ver
    _tabla_kardex_por_fecha), en las filas cuyo DES tiene el patrón
    "DES X <valor> <UND> ...":

        % = Σ(DES parseado) / Σ(CANT) × 100

    UNIDADES: DES y CANT de una misma fila están en la MISMA unidad
    (confirmado), por eso el % es válido; pero productos distintos pueden
    tener unidades distintas (UN, KG, ...) — el % es lo único agregable entre
    órdenes; el desperdicio absoluto NUNCA debe sumarse entre unidades.

    Validación de referencia (OP_OC 463021): DES "DES X 2488 UN X VARIOS
    50743" -> valor 2488, unidad UN.

    "0% REAL" cuando hay producción pero sin marcador de desperdicio —
    confirmado por negocio: la AUSENCIA del patrón "DES X" en Kardex
    significa que NO hubo desperdicio, no que falte el dato. Aplica a TODO
    el historial, sin distinción de fecha (antes/después del anuncio de
    jul-2026 sobre captura de nota) — el % de períodos anteriores al
    anuncio puede leerse artificialmente bajo por captura deficiente, mismo
    fenómeno para los 5 productos 2C, decisión de negocio aceptada, no un
    defecto del cálculo. Gate: CANTE (cabecera, cantidad entregada) > 0 —
    hubo producción real, así que la ausencia de DES X sí es información
    (0% confirmado), no un hueco de dato. Si CANTE <= 0 (o no hay dato de
    CANTE), NO se fuerza el 0%: sigue en "Sin cálculo" con la alerta de
    siempre (rama sin cambio).

    ORDEN DE EVALUACIÓN (ver PASO 0 de la conversación de soporte): esta
    función NO recibe ni evalúa la NOTA/ANULA — ese gate no existe aquí
    (a diferencia de la regla general/2A02) y esta rama tampoco lo agrega:
    verificado con datos reales (ene-ago 2026, 5 productos 2C) que TODA
    orden con NOTA "ANULA*" tiene CANTE<=0 (0 casos de solape con CANTE>0),
    así que las anuladas siguen cayendo en la rama "CANTE<=0 -> Sin
    cálculo" de abajo sin necesidad de un chequeo explícito. Si algún día
    apareciera una orden anulada con CANTE>0, esta función la marcaría
    "0% real" por error — riesgo aceptado por ahora, coherente con que la
    regla ANULA en farma sigue "pendiente de decisión aparte" (ver
    CLAUDE.md); no se agrega aquí sin que esa decisión se tome
    explícitamente.
    """
    resultado = {
        "valor_nota": None,          # esta regla NO usa la nota (bloqueada)
        "suma_cant1": den_kardex,    # denominador = Σ CANT de las filas DES
        "porcentaje": None,
        "alerta": None,
        "metodo": "kardex",
        "desperdicio_kg": None,      # canónico; aquí puede NO ser kg (ver unidad)
        "unidad": unidad,
        "n_filas_des": n_filas_des,
        "num_ponderado": None,
        "den_ponderado": None,
        "tabla_kardex": tabla_kardex,  # diagnóstico: tabla efectivamente usada
    }
    # Sin tabla resoluble (FECHA_T nula o fuera de las tres ventanas): no se
    # llegó a consultar Kardex, se distingue del caso "sin filas DES".
    if tabla_kardex is None:
        resultado["alerta"] = "Sin FECHA_T de la orden: no se pudo determinar la tabla Kardex"
        return resultado
    # Sin filas "DES X" en Kardex, o ninguna parseable.
    if n_filas_usadas == 0:
        cante_f = float(cante) if cante is not None else 0.0
        if cante_f > 0:
            # Hubo producción real (CANTE>0) y NINGÚN marcador de
            # desperdicio: por decisión de negocio, eso ES el dato (0%
            # real), no un hueco. num=0 (nada que reportar como
            # desperdicio), den=CANTE (la producción real de la orden).
            resultado["desperdicio_kg"] = 0.0
            resultado["porcentaje"] = 0.0
            resultado["num_ponderado"] = 0.0
            resultado["den_ponderado"] = cante_f
            resultado["suma_cant1"] = cante_f
            return resultado
        # CANTE<=0 (o sin dato): no hubo producción confirmada -> sigue
        # siendo un hueco de dato, no un 0% real. Sin cambio.
        resultado["alerta"] = "Sin filas de desperdicio (DES X) en Kardex para calcular"
        return resultado
    den_f = float(den_kardex) if den_kardex is not None else 0.0
    if den_f <= 0:
        resultado["alerta"] = "Sin consumo (Σ CANT) en Kardex para calcular"
        return resultado

    resultado["desperdicio_kg"] = round(float(num_kardex), 2)
    resultado["porcentaje"] = round((float(num_kardex) / den_f) * 100, 2)
    resultado["num_ponderado"] = float(num_kardex)
    resultado["den_ponderado"] = den_f
    return resultado


def _regla_farmaceutica(ctx):
    """Adapta la regla farmacéutica (Kardex, 2B/2C) al contrato de contexto."""
    return _calcular_desperdicio_farmaceutico(
        ctx.get("num_kardex"), ctx.get("den_kardex"),
        ctx.get("n_filas_des", 0), ctx.get("n_filas_kardex_usadas", 0),
        ctx.get("unidad_kardex"), ctx.get("tabla_kardex"), ctx.get("cante"))


# Registro de reglas por prefijo de producto (COD). Coincidencia por startswith
# (la primera que coincide gana). Prefijo sin regla -> regla general por nota.
REGLAS_DESPERDICIO_POR_PRODUCTO = {
    "2A02": _regla_compuesto_2a01,   # compuesto mezcla/peletizado: por diferencia
    "2B": _regla_farmaceutica,       # farmacéutico: por movimientos Kardex
    "2C": _regla_farmaceutica,       # farmacéutico: por movimientos Kardex
}


def _regla_desperdicio(cod):
    """
    Devuelve la regla (función que recibe ctx) aplicable a un producto según su
    COD. Si el prefijo está en REGLAS_DESPERDICIO_POR_PRODUCTO usa esa; si no,
    la regla general por nota (_regla_nota).
    """
    if cod:
        cod_txt = str(cod).strip().upper()
        for prefijo, regla in REGLAS_DESPERDICIO_POR_PRODUCTO.items():
            if cod_txt.startswith(prefijo):
                return regla
    return _regla_nota


def _calcular_desperdicio_producto(cod, nota, suma_cant1, n_filas_2a,
                                   cante=None, suma_2a01=None, n_filas_2a01=0,
                                   num_kardex=None, den_kardex=None,
                                   n_filas_des=0, n_filas_kardex_usadas=0,
                                   unidad_kardex=None, tabla_kardex=None):
    """
    Punto ÚNICO de cálculo del desperdicio por orden. Arma el contexto con todo
    lo que cualquier regla pueda necesitar y delega en la regla del producto
    (selección por prefijo). El compuesto (2A02) calcula por diferencia
    (CANTE vs. consumo de mezcla 2A01); el farmacéutico (2B/2C) por movimientos
    Kardex; el resto lee la nota.
    """
    ctx = {
        "cod": cod,
        "nota": nota,
        "suma_cant1": suma_cant1,
        "n_filas_2a": n_filas_2a,
        "cante": cante,
        "suma_2a01": suma_2a01,
        "n_filas_2a01": n_filas_2a01,
        "num_kardex": num_kardex,
        "den_kardex": den_kardex,
        "n_filas_des": n_filas_des,
        "n_filas_kardex_usadas": n_filas_kardex_usadas,
        "unidad_kardex": unidad_kardex,
        "tabla_kardex": tabla_kardex,
    }
    regla = _regla_desperdicio(cod)
    return regla(ctx)


# Producto EXCLUIDO por decisión de negocio (Rodrigo, Administración de
# Producción): "PP FILM" (prefijo 2A10) nunca consume kg medibles en este
# proceso — el consumo es siempre 0, por lo que la orden no aporta ninguna
# señal real de desperdicio. Se oculta POR COMPLETO de toda vista/export
# (Resultado, Análisis, Resumen, 4 contadores, Excel, PDF); la ÚNICA
# excepción es /diagnostico (ver `excluir_productos` en _consultar_ordenes),
# que debe seguir mostrándolas para trazabilidad de qué se excluye y por qué.
# El filtro es SOLO por nombre "FILM" (case-insensitive) Y prefijo 2A10 a la
# vez — otros prefijos que compartan la palabra "FILM" en el nombre NO se
# ven afectados.
def _es_pp_film_2a10(cod, nom):
    """True si la orden es "PP FILM" (2A10) — excluida por decisión de negocio."""
    cod_txt = str(cod or "").strip().upper()
    if not cod_txt.startswith("2A10"):
        return False
    return "FILM" in str(nom or "").upper()


# Lista blanca del detalle Kardex mostrado en la vista (farmacéutico 2B/2C):
# solo material relevante de negocio. 2A/2B siempre (consumo real de
# extrusión/empaque); 2C solo si la fila tiene el patrón "DES X"
# (_es_fila_desperdicio) — la que participa del cálculo. Se ocultan códigos
# auxiliares (6A/6B, etc.) y filas 2C sin desperdicio: no aportan información
# de negocio al usuario. Filtro puramente visual — no toca num/den (eso sigue
# en _sumar_kardex_farmaceutico, sin cambios).
def _en_lista_blanca_detalle_kardex(fila):
    cod = str(fila.get("COD") or "").strip().upper()
    if cod.startswith("2A") or cod.startswith("2B"):
        return True
    if cod.startswith("2C"):
        return _es_fila_desperdicio(fila.get("DES"))
    return False


# Clasificación Automático/Semi-automático para productos 2C — filtro de
# CLASIFICACIÓN/PRESENTACIÓN (como Producto/Cliente): NO participa del
# cálculo del %. Fuente: correo de Rodrigo (tabla de reglas de proceso por
# producto), confirmada con diagnóstico read-only sobre op1/Kardex (ene-jul
# 2026, 5 productos, 0 casos mixtos y 0 contradicciones con la tabla — 2C01
# automático dio 435 con esta función; un diagnóstico previo, con una
# metodología distinta que exigía ADEMÁS ausencia total en Kardex, había
# reportado 425 — ver _clasificar_proceso_2c para el detalle de por qué
# fuentes distintas no tienen que coincidir, y por qué op1 es la correcta
# aquí).
#
# "automatico": patrón LIKE del material que consume la orden cuando el
# proceso es automático, buscado en op1 (detalle de la propia orden). El
# proceso "Semi" es el MISMO para los 5 productos: consumo Kardex de
# 2B01%/2B02% (ver SEMI_PATRONES_2C) — no se declara por producto porque no
# varía.
REGLAS_CLASIFICACION_2C = {
    "2C01": {"automatico": "2A03%"},
    "2C02": {},
    "2C03": {},
    "2C07": {"automatico": "2A10%"},
    "2C34": {},
}
SEMI_PATRONES_2C = ("2B01", "2B02")


def _clasificar_proceso_2c(tiene_automatico, tiene_semi):
    """
    Etiqueta de proceso ("automatico" / "semi" / "sin_clasificar") para una
    orden de producto 2C, según REGLAS_CLASIFICACION_2C. Filtro de
    PRESENTACIÓN: no toca num_ponderado/den_ponderado/porcentaje.

    FUENTES DE DATOS DISTINTAS A PROPÓSITO (no es un descuido): la señal
    "automatico" (`tiene_automatico`, ver REGLAS_CLASIFICACION_2C) se busca
    en op1 — el detalle de consumo de la PROPIA orden, la misma fuente que
    usa la regla general (CLAUDE.md: "el detalle de cada orden ya contiene
    solo lo que esa orden realmente consumió"). La señal "semi"
    (`tiene_semi`) se busca en Kardex (detalle_kardex, ya filtrado por
    _en_lista_blanca_detalle_kardex), porque el consumo 2B01/2B02 de las
    órdenes 2C nunca aparece en op1 — Kardex es la ÚNICA fuente que lo
    registra. No existe una fuente común a ambas señales; usar la misma
    fuente para las dos no es una opción.

    Que sean fuentes distintas es una MEJORA, no una inconsistencia: op1
    captura casos donde el consumo 2A03/2A10 de la orden NUNCA llegó a
    replicarse en Kardex. Diagnóstico read-only confirmado sobre 2C01
    (ene-jul 2026): de las 435 órdenes con 2A03 en op1 (el número que
    reproduce esta función), 10 no tienen NINGUNA fila en Kardex (las 3
    tablas) con patrón 2A03%/2B01%/2B02% — una clasificación que dependiera
    SOLO de Kardex las habría dejado "sin_clasificar" por error, pese a que
    su propio detalle de producción (op1) sí registra el consumo automático.
    Ese resultado (10) es la reconstrucción más fiel que se pudo hacer de la
    metodología de un diagnóstico anterior a esta implementación, que había
    reportado 425 para "automático" en 2C01 con un criterio no
    documentado con precisión (el script de ese diagnóstico ya no existe) —
    la diferencia entre 10 y 425 no se pudo reconciliar en detalle, y no es
    necesario para lo que importa aquí: bajo cualquier variante que se probó
    (con o sin exigir ausencia en Kardex), las 435 órdenes de esta función
    SIEMPRE incluyen el superconjunto correcto — la pregunta de negocio es
    "¿la orden consumió 2A03/2A10?", no "¿ese consumo está ausente de
    Kardex?"; Kardex registrando el mismo consumo no invalida que la orden
    lo haya consumido.

    Caso mixto (ambas señales presentes): no observado en el diagnóstico (0
    casos en los 5 productos, ene-jul 2026); se prioriza "automatico" por
    diseño para no perder la señal más fuerte si algún día aparece uno real.
    """
    if tiene_automatico:
        return "automatico"
    if tiene_semi:
        return "semi"
    return "sin_clasificar"
