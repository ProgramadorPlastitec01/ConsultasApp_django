"""
Acceso de SOLO LECTURA a Factory y Tagslogic, fuera del ORM de Django (mismo
patron pyodbc que ya usa la app Flask en app.py: build_connection_string() /
get_connection()) -- ver PLAN_MIGRACION_DJANGO.md seccion 2 y CLAUDE.md
reglas 1 y 2.

NUNCA usar el ORM de Django contra estas bases: Factory y Tagslogic son del
ERP, ajenas a esta app, y CLAUDE.md prohibe cualquier INSERT/UPDATE/DELETE
sobre Factory. Todo query aqui debe ser parametrizado (marcadores '?', nunca
concatenar valores) -- exactamente igual que en app.py.

Factory y Tagslogic comparten host/usuario/contrasena (mismo servidor SQL
Server, confirmado en PLAN_MIGRACION_DJANGO.md seccion 2) -- solo cambia el
nombre de la base (`DATABASE=`). Si en la practica NO comparten credenciales,
ajustar TAGSLOGIC_* aparte (ver PENDIENTES.md, bloqueo B2).

EMP001_PROD (maestros MASTER/MASTER1, consumo teorico por lote -- modulo
"Consumo de ordenes", ver PENDIENTES.md) vive en el MISMO servidor/usuario/
contrasena que Factory (confirmado: 172.16.2.116), solo cambia el nombre de
la base -- mismo patron que Tagslogic.
"""
import environ
import pyodbc

from config.settings import REPO_ROOT

env = environ.Env()
environ.Env.read_env(REPO_ROOT / ".env")

DB_HOST = env("DB_HOST", default="localhost")
DB_PORT = env("DB_PORT", default="1433")
DB_USER = env("DB_USER", default="")
DB_PASSWORD = env("DB_PASSWORD", default="")

FACTORY_DB_NAME = env("DB_NAME", default="")
TAGSLOGIC_DB_NAME = env("TAGSLOGIC_DB_NAME", default="")
EMP001_PROD_DB_NAME = env("EMP001_PROD_DB_NAME", default="EMP001_PROD")

# Igual que app.py: ODBC Driver 17, TrustServerCertificate=yes (necesario
# para que OpenSSL 3 acepte conectar a SQL Server 2012 en el servidor de
# produccion -- ver CLAUDE.md, seccion "Despliegue").
DB_DRIVER = "ODBC Driver 17 for SQL Server"


def _connection_string(database):
    return (
        f"DRIVER={{{DB_DRIVER}}};"
        f"SERVER={DB_HOST},{DB_PORT};"
        f"DATABASE={database};"
        f"UID={DB_USER};"
        f"PWD={DB_PASSWORD};"
        f"Encrypt=no;"
        f"TrustServerCertificate=yes;"
    )


def get_factory_connection():
    """Conexion de solo lectura a Factory (ERP de produccion)."""
    return pyodbc.connect(_connection_string(FACTORY_DB_NAME))


def get_tagslogic_connection():
    """Conexion de solo lectura a Tagslogic (fuente del futuro modulo de
    produccion en tiempo real -- fuera del alcance del calculo de
    desperdicio, ver PLAN_MIGRACION_DJANGO.md seccion 3)."""
    return pyodbc.connect(_connection_string(TAGSLOGIC_DB_NAME))


def get_emp001_prod_connection():
    """Conexion de solo lectura a EMP001_PROD (tablas MASTER/MASTER1 --
    consumo teorico por lote, modulo "Consumo de ordenes", ver
    PENDIENTES.md)."""
    return pyodbc.connect(_connection_string(EMP001_PROD_DB_NAME))
