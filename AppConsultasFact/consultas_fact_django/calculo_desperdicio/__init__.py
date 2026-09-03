"""
Nucleo de calculo de desperdicio -- Consultas Fact.

Paquete Python PURO (sin Flask, sin Jinja2, sin acceso a base de datos):
recibe datos ya consultados (notas, sumas, filas) y devuelve resultados
(%, num/den ponderado, motivo/alerta). Extraido de app.py en la FASE 0 del
plan de migracion a Django (ver PLAN_MIGRACION_DJANGO.md) para que la app
Flask actual y la futura app Django reutilicen exactamente el mismo codigo
de reglas de negocio durante la transicion.

Ver CLAUDE.md, seccion "Logica de negocio del calculo", para el detalle y
la justificacion de negocio de cada regla -- este paquete es la
implementacion, no la duplica en comentarios.

NO modificar el comportamiento de estas funciones sin seguir el "modo
cuidadoso" de CLAUDE.md regla 7: implementar, validar contra un caso
conocido, reportar antes/despues, confirmar que lo demas no cambio.
"""
from .parser import (
    _NUM_PATRON,
    NOTA_DESPERDICIO_PATRONES,
    _parse_desperdicio_valor_unidad,
    _parse_desperdicio_nota,
)
from .kardex import (
    KARDEX_TABLAS,
    KARDEX_TABLAS_VALIDAS,
    _tabla_kardex_por_fecha,
    FILA_DESPERDICIO_PATRON,
    _es_fila_desperdicio,
)
from .reglas import (
    _TOKEN_DESPERDICIO_PATRON,
    _nota_tiene_token_desperdicio,
    _DIMENSION_PEGADA_PATRON,
    _nota_valor_es_dimension,
    _ANULACION_PATRON,
    _nota_es_anulacion,
    _calcular_desperdicio,
    _regla_nota,
    _calcular_desperdicio_2a02,
    _regla_compuesto_2a01,
    _calcular_desperdicio_farmaceutico,
    _regla_farmaceutica,
    REGLAS_DESPERDICIO_POR_PRODUCTO,
    _regla_desperdicio,
    _calcular_desperdicio_producto,
    _es_pp_film_2a10,
    _en_lista_blanca_detalle_kardex,
    REGLAS_CLASIFICACION_2C,
    SEMI_PATRONES_2C,
    _clasificar_proceso_2c,
)
from .ponderado import _porcentaje_ponderado, _nivel_desperdicio

__all__ = [
    "_NUM_PATRON", "NOTA_DESPERDICIO_PATRONES",
    "_parse_desperdicio_valor_unidad", "_parse_desperdicio_nota",
    "KARDEX_TABLAS", "KARDEX_TABLAS_VALIDAS", "_tabla_kardex_por_fecha",
    "FILA_DESPERDICIO_PATRON", "_es_fila_desperdicio",
    "_TOKEN_DESPERDICIO_PATRON", "_nota_tiene_token_desperdicio",
    "_DIMENSION_PEGADA_PATRON", "_nota_valor_es_dimension",
    "_ANULACION_PATRON", "_nota_es_anulacion",
    "_calcular_desperdicio", "_regla_nota",
    "_calcular_desperdicio_2a02", "_regla_compuesto_2a01",
    "_calcular_desperdicio_farmaceutico", "_regla_farmaceutica",
    "REGLAS_DESPERDICIO_POR_PRODUCTO", "_regla_desperdicio",
    "_calcular_desperdicio_producto",
    "_es_pp_film_2a10", "_en_lista_blanca_detalle_kardex",
    "REGLAS_CLASIFICACION_2C", "SEMI_PATRONES_2C", "_clasificar_proceso_2c",
    "_porcentaje_ponderado", "_nivel_desperdicio",
]
