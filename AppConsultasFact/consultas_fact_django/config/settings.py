"""
Django settings — Consultas Fact (config del proyecto Django, FASE 1 del
plan de migracion, ver PLAN_MIGRACION_DJANGO.md).

Convenciones seguidas (ver PENDIENTES.md, seccion "Decisiones tomadas por
defecto", para el razonamiento completo):
- Lee variables de entorno del `.env` en la RAIZ del repo via django-environ
  -- es el UNICO archivo que sigue viviendo fuera de este proyecto Django a
  proposito (nunca se versiona, ver .gitignore).
- `calculo_desperdicio` (paquete puro de la Fase 0) vive DENTRO de este
  proyecto (junto a manage.py) desde la sesion de consolidacion -- se
  reutiliza TAL CUAL, sin copiar ni modificar su contenido, solo se movio
  de carpeta.
"""

from pathlib import Path

import environ

# BASE_DIR = consultas_fact_django/ (este proyecto Django, autocontenido).
BASE_DIR = Path(__file__).resolve().parent.parent
# REPO_ROOT = AppConsultasFact/ (raiz del repo) -- solo se usa para ubicar
# .env, el UNICO archivo que sigue fuera de este proyecto (ver arriba).
REPO_ROOT = BASE_DIR.parent

env = environ.Env()
environ.Env.read_env(REPO_ROOT / ".env")

# --- Seguridad / debug ------------------------------------------------------
SECRET_KEY = env("DJANGO_SECRET_KEY", default="django-insecure-solo-para-desarrollo-local")
DEBUG = env.bool("DJANGO_DEBUG", default=True)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["127.0.0.1", "localhost"])

# Misma clave Fernet que ya usa Flask para clientes.dat (mismo .env
# compartido, ver D3 en PENDIENTES.md). Decision de la Fase 2: la relacion
# producto->cliente(s) SIGUE cifrada a nivel de aplicacion tambien en
# PostgreSQL (no se retira el cifrado solo porque el motor cambio) -- ver
# PENDIENTES.md, "Cifrado de clientes en Postgres" para la justificacion.
CLIENTES_KEY = env("CLIENTES_KEY", default=None)


# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'core',
    'factory_db',
    'cuentas',
    'productos_clientes',
    'productos_uso',
    'ordenes',
]

# Modelo de usuario propio (rol admin/consulta, debe_cambiar) -- ver
# cuentas/models.py. Nombrado "cuentas" y no "usuarios" porque ese nombre ya
# lo usa el modulo usuarios.py de Flask en la raiz del repo (PENDIENTES.md).
AUTH_USER_MODEL = 'cuentas.Usuario'

# Los hashes scrypt existentes (werkzeug, usuarios.json) deben poder seguir
# autenticando sin resetear contrasenas (decision de Fase 2, ver
# PENDIENTES.md). WerkzeugScryptPasswordHasher SOLO verifica hashes
# heredados -- las contrasenas nuevas siempre se crean con el primer hasher
# de la lista (el default de Django). Tras un login exitoso con un hash
# heredado, Django lo re-hashea automaticamente con el hasher preferido
# (mecanismo estandar de Django, no codigo nuestro) -- ver
# AbstractBaseUser.check_password / django.contrib.auth.hashers.check_password.
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher',
    'django.contrib.auth.hashers.Argon2PasswordHasher',
    'django.contrib.auth.hashers.BCryptSHA256PasswordHasher',
    'django.contrib.auth.hashers.ScryptPasswordHasher',
    'cuentas.hashers.WerkzeugScryptPasswordHasher',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
    {
        # Plantillas HEREDADAS de Flask (Fase 4, movidas dentro del proyecto
        # Django en la sesion de consolidacion) -- ver core/jinja2_env.py
        # para la justificacion completa y los shims (url_for, session,
        # filtro `label`, uso_de_producto). Backend Jinja2 oficialmente
        # soportado por Django.
        'BACKEND': 'django.template.backends.jinja2.Jinja2',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': False,
        'OPTIONS': {
            'environment': 'core.jinja2_env.environment',
            'context_processors': [
                'django.template.context_processors.request',
                'core.jinja2_env.session_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'


# --- Base de datos propia de Django: PostgreSQL -----------------------------
# Esta es la UNICA base sobre la que Django tiene ORM/migraciones (usuarios,
# clientes, usos y config futura -- Fase 2 en adelante). Factory y Tagslogic
# se acceden aparte, fuera del ORM, por SQL crudo de solo lectura (ver
# factory_db/conexion.py) -- nunca se registran aqui como un "database" mas
# de Django (CLAUDE.md regla 1: solo lectura sobre Factory).
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'HOST': env('POSTGRES_HOST', default='localhost'),
        'PORT': env('POSTGRES_PORT', default='5432'),
        'NAME': env('POSTGRES_DB', default='consultas_fact'),
        'USER': env('POSTGRES_USER', default='consultas_fact'),
        'PASSWORD': env('POSTGRES_PASSWORD', default=''),
    }
}


# Password validation
# https://docs.djangoproject.com/en/5.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internacionalizacion. TIME_ZONE es un supuesto razonable (Colombia, por la
# ubicacion de PLASTITEC) sin confirmar explicitamente -- ver PENDIENTES.md.
LANGUAGE_CODE = 'es'
TIME_ZONE = 'America/Bogota'
USE_I18N = True
USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.2/howto/static-files/

STATIC_URL = 'static/'
# static/ vive dentro de este proyecto (movido en la sesion de
# consolidacion, igual criterio que templates/ arriba).
STATICFILES_DIRS = [BASE_DIR / 'static']

# Default primary key field type
# https://docs.djangoproject.com/en/5.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
