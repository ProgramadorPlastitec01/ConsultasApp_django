# Consultas Fact — Django

Proyecto Django del módulo de cálculo de desperdicio, **autocontenido**: todo
el código (motor de cálculo, tests, plantillas, estáticos, apps) vive dentro
de esta carpeta. La única dependencia fuera de aquí es `../.env` (nunca
versionado). Ver `../PLAN_MIGRACION_DJANGO.md` (plan por fases) y
`../PENDIENTES.md` (estado real, hallazgos y decisiones tomadas) para el
contexto completo de la migración desde Flask.

Este README cubre **solo** cómo levantar el proyecto **en local, desde
cero**. No hay nada de despliegue aquí — eso vive en `deploy/_futuro_despliegue/`
y no aplica todavía.

---

## Requisitos previos

- **Python 3.11+** (probado con 3.13).
- **PostgreSQL** corriendo en local (o accesible), con un rol y una base ya
  creados para este proyecto — ver la sección "Base de datos" abajo.
- **Driver ODBC 17 para SQL Server** instalado en el sistema operativo
  (`pyodbc` lo necesita para conectar a Factory) — no se instala con `pip`,
  es un paquete del sistema operativo aparte.
- Acceso de **solo lectura** a la base Factory (SQL Server) — sin esto, el
  módulo de órdenes de producción no puede consultar datos reales, pero el
  resto del proyecto (auth, admin, tests) funciona igual.

## 1. Entorno virtual e instalación

Desde esta carpeta (`consultas_fact_django/`):

```powershell
python -m venv env
env\Scripts\activate          # en Linux/Mac: source env/bin/activate
pip install -r ..\requirements-django.txt
```

## 2. Variables de entorno

Este proyecto lee el `.env` de la **raíz del repositorio** — el único
archivo que sigue viviendo fuera de esta carpeta a propósito (nunca se
versiona). Si todavía no existe:

```powershell
cd ..
copy .env.example .env
```

Completar en `../.env`:

| Variable | Para qué |
|---|---|
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Conexión de solo lectura a Factory |
| `TAGSLOGIC_DB_NAME` | Solo si se retoma el módulo de Tagslogic (hoy diferido, puede quedar vacío) |
| `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Base propia de Django — **crear antes** un rol y una base dedicados (no usar el superusuario `postgres`), ver más abajo |
| `DJANGO_SECRET_KEY` | Generar con `python -c "import secrets; print(secrets.token_hex(32))"` |
| `DJANGO_DEBUG` | `True` en local |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` para local |
| `CLIENTES_KEY` | Clave Fernet para descifrar la relación producto→cliente(s) en Postgres — sin ella, el análisis "Por cliente" y su gestión no están disponibles |

### Base de datos PostgreSQL (una sola vez)

Crear un rol de mínimo privilegio y su base, **no** usar el superusuario
`postgres` para la app:

```sql
CREATE ROLE consultas_fact WITH LOGIN PASSWORD 'elegir-una-contraseña';
CREATE DATABASE consultas_fact OWNER consultas_fact;
```

## 3. Migraciones y datos iniciales

```powershell
python manage.py migrate
```

Postgres es la **única** fuente de verdad para usuarios/clientes/usos — no
hace falta importar nada para levantar el proyecto de cero (las migraciones
crean las tablas vacías; usa `createsuperuser`, paso 4, para tu primer
usuario). Si alguna vez necesitas re-importar desde una copia externa de los
archivos originales de Flask (`usuarios.json`, `clientes.dat`, `usos.json`),
los comandos siguen disponibles (leen del paquete `legado/`, ver estructura
más abajo):

```powershell
python manage.py importar_usuarios
python manage.py importar_clientes
python manage.py importar_usos
```

## 4. Levantar el servidor local

```powershell
python manage.py runserver
```

Abre `http://127.0.0.1:8000/`. Necesitas iniciar sesión (`/login`) con un
usuario existente, o crear uno:

```powershell
python manage.py createsuperuser
```

(esto crea un usuario de Django estándar; para que tenga rol "admin" en el
sentido de esta app, edítalo desde `/admin/` — el Django Admin normal — o
desde `/admin/usuarios` con otra cuenta admin).

## 5. Verificar que todo está sano

```powershell
python manage.py check
python manage.py showmigrations      # no debería haber ninguna con "[ ]"
python manage.py smoke_test          # calculo_desperdicio + Factory + Postgres
```

## 6. Correr los tests

La suite de `calculo_desperdicio/` vive en `tests/`, dentro de esta misma
carpeta:

```powershell
python -m unittest discover -s tests
```

(Debe dar `Ran 46 tests ... OK`.)

---

## Estructura de este proyecto

```
consultas_fact_django/
├── manage.py
├── calculo_desperdicio/  motor de cálculo puro, framework-agnóstico (sin Django/Flask)
├── tests/                suite de 46 tests de calculo_desperdicio (unittest, stdlib)
├── legado/               clientes.py/usos.py/usuarios.py originales de Flask, TAL CUAL —
│                         usados solo por importar_clientes/importar_usos/importar_usuarios
│                         (re-importación manual desde una copia, si hiciera falta)
├── templates/, static/   plantillas Jinja2 y CSS/JS (backend Jinja2 de Django)
├── config/               settings, urls, wsgi/asgi
├── core/                 infraestructura común (/salud/, /health)
├── factory_db/           conexión de solo lectura a Factory/Tagslogic (pyodbc)
├── cuentas/              usuario propio, login/logout, hasher de compatibilidad
├── productos_clientes/   relación producto → cliente(s), cifrada por fila (Fernet)
├── productos_uso/        mapeo código (2A10) → uso final
├── ordenes/              consulta a Factory + cálculo + exportación (Excel/PDF)
└── deploy/               material de despliegue — ver deploy/_futuro_despliegue/, NO aplica en local
```
