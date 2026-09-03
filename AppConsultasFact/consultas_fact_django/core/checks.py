"""
Chequeos de salud de la Fase 1, compartidos entre el comando de gestion
`smoke_test` y la vista HTTP `/salud/` -- ambos deben decir lo mismo.

`obligatorio=False` marca un chequeo informativo que NO cuenta para el
resultado global (hoy solo Tagslogic: el usuario confirmo que el modulo de
produccion en tiempo real sobre Tagslogic es "solo una idea" del plan,
todavia no se construye -- ver PENDIENTES.md, seccion Tagslogic). El codigo
de conexion (factory_db/conexion.py) ya esta listo para cuando se retome.
"""
from django.db import connection as django_db_connection


def check_calculo_desperdicio():
    try:
        from calculo_desperdicio import _porcentaje_ponderado
        # Caso de referencia OP 436615 (PLAN_MIGRACION_DJANGO.md 1.9).
        resultado = _porcentaje_ponderado(102.40, 3570)
        if resultado != 2.87:
            return False, f"esperaba 2.87, obtuve {resultado}"
        return True, f"paquete de la Fase 0 importable, OP 436615 -> {resultado}%"
    except Exception as exc:
        return False, str(exc)


def check_factory():
    try:
        from factory_db.conexion import get_factory_connection
        cn = get_factory_connection()
        try:
            cur = cn.cursor()
            cur.execute("SELECT 1")
            cur.fetchone()
        finally:
            cn.close()
        return True, "SELECT 1 de solo lectura respondio"
    except Exception as exc:
        return False, str(exc)


def check_tagslogic():
    from factory_db.conexion import TAGSLOGIC_DB_NAME
    if not TAGSLOGIC_DB_NAME:
        return True, "diferido a proposito (fuera de alcance de esta migracion por ahora, ver PENDIENTES.md)"
    try:
        from factory_db.conexion import get_tagslogic_connection
        cn = get_tagslogic_connection()
        try:
            cur = cn.cursor()
            cur.execute("SELECT 1")
            cur.fetchone()
        finally:
            cn.close()
        return True, "SELECT 1 de solo lectura respondio"
    except Exception as exc:
        return False, str(exc)


def check_postgres():
    try:
        with django_db_connection.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        return True, "base propia de Django respondio"
    except Exception as exc:
        return False, str(exc)


# (nombre, funcion, obligatorio) -- solo los obligatorios cuentan para el
# resultado global de smoke_test / vista /salud/.
CHEQUEOS = (
    ("calculo_desperdicio", check_calculo_desperdicio, True),
    ("factory", check_factory, True),
    ("tagslogic", check_tagslogic, False),
    ("postgres", check_postgres, True),
)
