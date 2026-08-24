import os
import re
import traceback
from datetime import date, datetime
from functools import wraps
from io import BytesIO

import pyodbc
from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from werkzeug.security import check_password_hash, generate_password_hash

from usuarios import cargar_usuarios, modificar_usuarios
from clientes import (
    ClientesError,
    cargar_clientes,
    modificar_clientes,
    normalizar_clientes,
)
from usos import (
    UsosError,
    cargar_usos,
    modificar_usos,
    obtener_uso,
    sufijo_codigo,
)

# Cargar variables de entorno desde .env
load_dotenv()

app = Flask(__name__)

# Clave para firmar las sesiones de Flask (leída desde .env).
app.secret_key = os.getenv("SECRET_KEY", "cambia-esta-clave-en-produccion")

LONGITUD_MIN_PASSWORD = 6
ROLES_VALIDOS = ("admin", "consulta")


# --- Autenticación y autorización ---

def login_required(view):
    """
    Protege una ruta: exige sesión activa. Si el usuario debe cambiar su
    contraseña, lo fuerza a /cambiar-password antes de acceder al módulo.
    """
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("usuario"):
            return redirect(url_for("login"))
        if session.get("debe_cambiar"):
            return redirect(url_for("cambiar_password"))
        return view(*args, **kwargs)

    return wrapper


def admin_required(view):
    """Como login_required, pero además exige rol admin (403 si no lo es)."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("usuario"):
            return redirect(url_for("login"))
        if session.get("debe_cambiar"):
            return redirect(url_for("cambiar_password"))
        if session.get("rol") != "admin":
            return render_template("403.html"), 403
        return view(*args, **kwargs)

    return wrapper


@app.route("/login", methods=["GET", "POST"])
def login():
    """Formulario de acceso. Valida contra usuarios.json."""
    if request.method == "POST":
        usuario = (request.form.get("usuario") or "").strip()
        password = request.form.get("password") or ""
        usuarios = cargar_usuarios()
        datos = usuarios.get(usuario)

        if datos and check_password_hash(datos.get("password_hash", ""), password):
            session["usuario"] = usuario
            session["rol"] = datos.get("rol", "consulta")
            session["debe_cambiar"] = bool(datos.get("debe_cambiar", False))
            if session["debe_cambiar"]:
                return redirect(url_for("cambiar_password"))
            return redirect(url_for("index"))

        return render_template("login.html", error="Usuario o contraseña incorrectos."), 401

    # Si ya hay sesión, ir directo al inicio.
    if session.get("usuario"):
        return redirect(url_for("index"))
    return render_template("login.html", error=None)


@app.route("/logout")
def logout():
    """Cierra la sesión."""
    session.clear()
    return redirect(url_for("login"))


@app.route("/cambiar-password", methods=["GET", "POST"])
def cambiar_password():
    """
    Cambio de contraseña. Accesible para cualquier usuario logueado (no se
    bloquea por debe_cambiar, ya que es justamente donde se resuelve).
    """
    if not session.get("usuario"):
        return redirect(url_for("login"))

    if request.method == "POST":
        nueva = request.form.get("password") or ""
        confirmar = request.form.get("confirmar") or ""

        error = None
        if not nueva:
            error = "La contraseña no puede estar vacía."
        elif len(nueva) < LONGITUD_MIN_PASSWORD:
            error = f"La contraseña debe tener al menos {LONGITUD_MIN_PASSWORD} caracteres."
        elif nueva != confirmar:
            error = "Las contraseñas no coinciden."

        if error:
            return render_template("cambiar_password.html", error=error), 400

        usuario = session["usuario"]
        nuevo_hash = generate_password_hash(nueva)

        def _mutar(usuarios):
            if usuario not in usuarios:
                raise ValueError("El usuario ya no existe.")
            usuarios[usuario]["password_hash"] = nuevo_hash
            usuarios[usuario]["debe_cambiar"] = False

        try:
            modificar_usuarios(_mutar)
        except ValueError as exc:
            session.clear()
            return render_template("login.html", error=str(exc)), 400

        session["debe_cambiar"] = False
        return redirect(url_for("index"))

    return render_template("cambiar_password.html", error=None)


# --- Gestión de usuarios (solo admin) ---

@app.route("/admin/usuarios")
@admin_required
def admin_usuarios():
    """Lista usuarios (sin exponer hashes) y ofrece crear/eliminar."""
    return _render_admin()


@app.route("/admin/usuarios/crear", methods=["POST"])
@admin_required
def admin_usuarios_crear():
    """Crea un usuario nuevo con debe_cambiar=True."""
    nombre = (request.form.get("nombre") or "").strip()
    password = request.form.get("password") or ""
    rol = (request.form.get("rol") or "").strip().lower()

    error = None
    if not nombre:
        error = "El nombre de usuario es obligatorio."
    elif len(password) < LONGITUD_MIN_PASSWORD:
        error = f"La contraseña inicial debe tener al menos {LONGITUD_MIN_PASSWORD} caracteres."
    elif rol not in ROLES_VALIDOS:
        error = f"Rol inválido. Use: {', '.join(ROLES_VALIDOS)}."

    if error:
        return _render_admin(error=error), 400

    nuevo_hash = generate_password_hash(password)

    def _mutar(usuarios):
        if nombre in usuarios:
            raise ValueError(f"El usuario '{nombre}' ya existe.")
        usuarios[nombre] = {
            "password_hash": nuevo_hash,
            "rol": rol,
            "debe_cambiar": True,
        }

    try:
        modificar_usuarios(_mutar)
    except ValueError as exc:
        return _render_admin(error=str(exc)), 400

    return _render_admin(mensaje=f"Usuario '{nombre}' creado. Deberá cambiar su contraseña al ingresar.")


@app.route("/admin/usuarios/eliminar", methods=["POST"])
@admin_required
def admin_usuarios_eliminar():
    """Elimina un usuario. No permite que el admin se elimine a sí mismo."""
    nombre = (request.form.get("nombre") or "").strip()

    if nombre == session.get("usuario"):
        return _render_admin(error="No puedes eliminar tu propio usuario."), 400

    def _mutar(usuarios):
        if nombre not in usuarios:
            raise ValueError(f"El usuario '{nombre}' no existe.")
        del usuarios[nombre]

    try:
        modificar_usuarios(_mutar)
    except ValueError as exc:
        return _render_admin(error=str(exc)), 400

    return _render_admin(mensaje=f"Usuario '{nombre}' eliminado.")


def _render_admin(error=None, mensaje=None):
    """Renderiza la vista de gestión de usuarios con la lista actualizada."""
    usuarios = cargar_usuarios()
    lista = sorted(
        (
            {"nombre": nombre, "rol": datos.get("rol", "consulta")}
            for nombre, datos in usuarios.items()
        ),
        key=lambda u: u["nombre"],
    )
    return render_template("admin_usuarios.html", usuarios=lista, error=error, mensaje=mensaje)


# --- Gestión de la relación producto -> cliente(s) (solo admin) ---
# La relación se guarda CIFRADA (clientes.dat). Todas las rutas exigen rol
# admin en el BACKEND (no basta con ocultar el enlace del menú).

@app.route("/admin/clientes")
@admin_required
def admin_clientes():
    """Lista la relación producto->cliente(s) y ofrece agregar/editar/quitar."""
    return _render_admin_clientes()


@app.route("/admin/clientes/guardar", methods=["POST"])
@admin_required
def admin_clientes_guardar():
    """Crea o edita (upsert por COD) una asignación producto->cliente(s)."""
    cod = (request.form.get("cod") or "").strip().upper()
    nombre = (request.form.get("nombre") or "").strip()
    clientes = normalizar_clientes(request.form.get("clientes") or "")

    error = None
    if not cod:
        error = "El código de producto (COD) es obligatorio."
    elif not clientes:
        error = "Debe indicar al menos un cliente (separa varios con + o coma)."
    if error:
        return _render_admin_clientes(error=error), 400

    def _mutar(datos):
        previo = datos.get(cod) or {}
        datos[cod] = {
            "nombre": nombre or (previo.get("nombre") or ""),
            "clientes": clientes,
            # tamano_bolsa se conserva (hoy null); preparado para uso futuro.
            "tamano_bolsa": previo.get("tamano_bolsa"),
        }

    try:
        modificar_clientes(_mutar)
    except ClientesError as exc:
        return _render_admin_clientes(error=str(exc)), 500

    return _render_admin_clientes(mensaje=f"Asignación de '{cod}' guardada.")


@app.route("/admin/clientes/eliminar", methods=["POST"])
@admin_required
def admin_clientes_eliminar():
    """Quita una asignación producto->cliente(s)."""
    cod = (request.form.get("cod") or "").strip().upper()

    def _mutar(datos):
        if cod not in datos:
            raise ValueError(f"La asignación '{cod}' no existe.")
        del datos[cod]

    try:
        modificar_clientes(_mutar)
    except ValueError as exc:
        return _render_admin_clientes(error=str(exc)), 400
    except ClientesError as exc:
        return _render_admin_clientes(error=str(exc)), 500

    return _render_admin_clientes(mensaje=f"Asignación de '{cod}' eliminada.")


def _render_admin_clientes(error=None, mensaje=None):
    """
    Renderiza la gestión de clientes con la relación actualizada. Si la relación
    cifrada no está disponible (clave/archivo), muestra el error y una lista
    vacía sin romper la página.
    """
    lista = []
    error_carga = None
    try:
        datos = cargar_clientes()
        lista = sorted(
            (
                {
                    "cod": cod,
                    "nombre": (registro.get("nombre") or ""),
                    "clientes": (registro.get("clientes") or []),
                }
                for cod, registro in datos.items()
            ),
            key=lambda x: x["cod"],
        )
    except ClientesError as exc:
        error_carga = str(exc)
    return render_template(
        "admin_clientes.html",
        clientes=lista,
        error=error or error_carga,
        mensaje=mensaje,
    )


# --- Gestión del mapeo código (2A10) -> uso/detalle (solo admin) ---
# Espejo de la gestión de clientes, pero SIN cifrado (usos.json, no es dato
# sensible). Todas las rutas exigen rol admin en el BACKEND.

@app.route("/admin/usos")
@admin_required
def admin_usos():
    """Lista el mapeo código->uso y ofrece agregar/quitar."""
    return _render_admin_usos()


@app.route("/admin/usos/guardar", methods=["POST"])
@admin_required
def admin_usos_guardar():
    """Crea o edita (upsert por sufijo de 4 dígitos) una entrada de uso."""
    codigo = (request.form.get("codigo") or "").strip()
    uso = (request.form.get("uso") or "").strip()
    detalle = (request.form.get("detalle") or "").strip()

    error = None
    if not re.fullmatch(r"\d{4}", codigo):
        error = "El código debe ser exactamente 4 dígitos (ej. 8047)."
    elif not uso:
        error = "El texto de uso es obligatorio."
    if error:
        return _render_admin_usos(error=error), 400

    def _mutar(datos):
        datos[codigo] = {"uso": uso, "detalle": detalle or None}

    try:
        modificar_usos(_mutar)
    except UsosError as exc:
        return _render_admin_usos(error=str(exc)), 500

    return _render_admin_usos(mensaje=f"Uso de '{codigo}' guardado.")


@app.route("/admin/usos/eliminar", methods=["POST"])
@admin_required
def admin_usos_eliminar():
    """Quita una entrada de uso."""
    codigo = (request.form.get("codigo") or "").strip()

    def _mutar(datos):
        if codigo not in datos:
            raise ValueError(f"El código '{codigo}' no tiene uso registrado.")
        del datos[codigo]

    try:
        modificar_usos(_mutar)
    except ValueError as exc:
        return _render_admin_usos(error=str(exc)), 400
    except UsosError as exc:
        return _render_admin_usos(error=str(exc)), 500

    return _render_admin_usos(mensaje=f"Uso de '{codigo}' eliminado.")


def _render_admin_usos(error=None, mensaje=None):
    """
    Renderiza la gestión de usos con el mapeo actualizado. Si usos.json no es
    legible, muestra el error y una lista vacía sin romper la página.
    """
    lista = []
    error_carga = None
    try:
        datos = cargar_usos()
        lista = sorted(
            (
                {"codigo": codigo, "uso": registro.get("uso") or "",
                 "detalle": registro.get("detalle") or ""}
                for codigo, registro in datos.items()
            ),
            key=lambda x: x["codigo"],
        )
    except UsosError as exc:
        error_carga = str(exc)
    return render_template(
        "admin_usos.html",
        usos=lista,
        error=error or error_carga,
        mensaje=mensaje,
    )


# --- Configuración de la base de datos (leída desde .env) ---
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "1433")
DB_NAME = os.getenv("DB_NAME", "")
DB_USER = os.getenv("DB_USER", "")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")

# Driver recomendado para SQL Server 2012 (v11.0) usando ODBC Driver 17.
# TrustServerCertificate=yes evita errores de validación de certificado.
DB_DRIVER = "ODBC Driver 17 for SQL Server"


def build_connection_string():
    """Construye la cadena de conexión a SQL Server."""
    return (
        f"DRIVER={{{DB_DRIVER}}};"
        f"SERVER={DB_HOST},{DB_PORT};"
        f"DATABASE={DB_NAME};"
        f"UID={DB_USER};"
        f"PWD={DB_PASSWORD};"
        f"Encrypt=no;"
        f"TrustServerCertificate=yes;"
    )

    # --- ALTERNATIVA si "ODBC Driver 17 for SQL Server" no está instalado ---
    # SQL Server Native Client 11.0 es compatible con SQL Server 2012.
    # Nota: este driver antiguo no admite TrustServerCertificate; usar Encrypt=no.
    # return (
    #     f"DRIVER={{SQL Server Native Client 11.0}};"
    #     f"SERVER={DB_HOST},{DB_PORT};"
    #     f"DATABASE={DB_NAME};"
    #     f"UID={DB_USER};"
    #     f"PWD={DB_PASSWORD};"
    #     f"Encrypt=no;"
    # )


def get_connection():
    """
    Devuelve una conexión reutilizable a SQL Server.

    Lanza pyodbc.Error si la conexión falla (driver ausente, credenciales
    incorrectas, servidor inaccesible, etc.). El llamador es responsable
    de cerrar la conexión.
    """
    try:
        conn = pyodbc.connect(build_connection_string(), timeout=5)
        return conn
    except pyodbc.Error:
        # Re-lanzamos para que el endpoint pueda mostrar el detalle completo.
        raise


@app.route("/")
@login_required
def index():
    return render_template("index.html")


@app.route("/health")
def health():
    """
    Verifica la conexión a la base de datos.

    Devuelve 200 si la conexión funciona; 500 con el mensaje de error
    completo de pyodbc si falla (útil para diagnosticar driver o credenciales).
    """
    conn = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT @@VERSION;")
        version = cursor.fetchone()[0]
        cursor.close()
        return jsonify({
            "status": "ok",
            "database": DB_NAME,
            "server": f"{DB_HOST},{DB_PORT}",
            "driver": DB_DRIVER,
            "sql_server_version": version,
        }), 200
    except Exception as exc:
        return jsonify({
            "status": "error",
            "database": DB_NAME,
            "server": f"{DB_HOST},{DB_PORT}",
            "driver": DB_DRIVER,
            "error": str(exc),
            "traceback": traceback.format_exc(),
        }), 500
    finally:
        if conn is not None:
            conn.close()


# --- Módulo: Órdenes de Producción ---

@app.route("/ordenes-produccion")
@login_required
def ordenes_produccion():
    """Vista con el formulario de filtro (código de producto + rango de fechas)."""
    return render_template("ordenes_produccion.html")


CABECERA_COLUMNAS = "OP, COD, CANTP, CANTE, CANTM, NOM, CMP, FECHA_I, FECHA_T, NOTA"
DETALLE_COLUMNAS = "OP, COD, CANT, CMP, DOC, LOTE, CANT1, VENCE"

# Nombres legibles para las columnas. Se usan tanto en la vista como en el
# Excel para mantener consistencia. Si una columna no está aquí, se muestra
# su nombre original. Ajusta los alias según la nomenclatura del negocio.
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


@app.template_filter("label")
def _label_filter(col):
    """Filtro Jinja: devuelve el alias legible de una columna."""
    return COLUMN_LABELS.get(col, col)


def _uso_de_producto(codigo_completo):
    """
    Global Jinja: resuelve el uso de un código completo (vía obtener_uso,
    usos.py) con el mismo default "Sin uso definido" que usa el motor JS
    (usoDeProducto en ordenes_resultado.html) -- para que una fila 2A10 sin
    entrada en usos.json muestre el texto en vez de romper o quedar vacía.
    """
    return obtener_uso(codigo_completo) or {"uso": "Sin uso definido", "detalle": None}


app.jinja_env.globals["uso_de_producto"] = _uso_de_producto


# Prefijos de producto aceptados en el filtro de texto libre (modo producto).
# El usuario escribe uno de estos y la cabecera se consulta como '<prefijo>%'.
# Incluye la película (2A10) y el ducto (2A04) de extrusión PP (desperdicio y
# consumo igual que la manga) y los farmacéuticos 2B/2C (desperdicio por
# movimientos Kardex, ver REGLAS_DESPERDICIO_POR_PRODUCTO).
PREFIJOS_PRODUCTO_VALIDOS = ("2A02", "2A03", "2A04", "2A05", "2A06", "2A10", "2B", "2C")


def _construir_filtro(form):
    """
    Lee y valida el filtro del formulario según el modo elegido y construye la
    condición WHERE parametrizada para la consulta de cabecera.

    Modos:
    - "producto" (por defecto): COD + rango de fechas obligatorio.
      WHERE "COD LIKE ? AND FECHA_I BETWEEN ? AND ?".
    - "orden": uno o varios números de OP. WHERE "OP IN (?, ...)".

    Devuelve (condicion_sql, params, filtro_dict), donde condicion_sql usa
    marcadores '?' (nunca valores) y filtro_dict guarda los valores originales
    para reenviarlos y mostrarlos.

    Lanza ValueError con un mensaje apto para el usuario si la data es inválida.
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
    # Se acepta cualquier código que EMPIECE por uno de los prefijos permitidos
    # (no exige coincidencia exacta), para poder filtrar por un código completo
    # o una sub-familia (p. ej. "2C01") y no solo por el prefijo corto (COD LIKE
    # '<lo escrito>%' más abajo). Un prefijo no reconocido sigue rechazándose.
    if not any(cod.startswith(p) for p in PREFIJOS_PRODUCTO_VALIDOS):
        raise ValueError("Prefijo no válido. Use 2A02, 2A03, 2A04, 2A05, 2A06, 2A10, 2B o 2C")
    if not fecha_desde or not fecha_hasta:
        raise ValueError("El rango de fechas (desde y hasta) es obligatorio.")

    # El input HTML type=date entrega YYYY-MM-DD. Se convierte a objeto date
    # para pasarlo como parámetro a pyodbc (evita que SQL Server reinterprete
    # el texto y produzca el error 22007 de conversión de fecha).
    try:
        d_desde = datetime.strptime(fecha_desde, "%Y-%m-%d").date()
        d_hasta = datetime.strptime(fecha_hasta, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Formato de fecha inválido")

    if d_desde > d_hasta:
        raise ValueError("La fecha 'desde' no puede ser posterior a la fecha 'hasta'.")

    # LIKE por prefijo: se agrega '%' como parámetro, nunca concatenado al SQL.
    # Las fechas van como objetos date, no como string.
    condicion = "COD LIKE ? AND FECHA_I BETWEEN ? AND ?"
    params = [cod + "%", d_desde, d_hasta]
    filtro = {
        "modo": "producto",
        "cod": cod,
        "fecha_desde": fecha_desde,
        "fecha_hasta": fecha_hasta,
    }
    return condicion, params, filtro


def _fetch_dicts(cursor, sql, params):
    """Ejecuta una consulta parametrizada y devuelve filas como lista de dicts."""
    cursor.execute(sql, params)
    columnas = [col[0] for col in cursor.description]
    return [dict(zip(columnas, fila)) for fila in cursor.fetchall()]


# Límite real: el driver ODBC de SQL Server rechaza una consulta con más de
# ~2100 parámetros ("COUNT field incorrect or syntax error (0)"). Cualquier
# WHERE OP IN (?, ?, ...) con un marcador POR ORDEN revienta ese límite en
# cuanto el rango de fechas junta más de ~2100 órdenes (confirmado con datos
# reales: 2C01 ene-jul 2026, 2488 órdenes, sql_detalle de op1). 500 por lote
# deja margen amplio (permite subir el tamaño de lote más adelante sin
# acercarse al límite, p. ej. si se agregan más columnas/params por fila) sin
# perder de vista que el límite real vive en el driver, no es arbitrario.
CHUNK_SIZE_IN = 500


def _fetch_por_ops_en_lotes(cursor, ops, sql_para_lote, params_extra=None):
    """
    Ejecuta una consulta "WHERE OP IN (?, ?, ...)" en lotes de CHUNK_SIZE_IN
    OPs (ver límite ODBC arriba) y combina los resultados en memoria, en vez
    de un único IN con un marcador por orden. Transparente para el resto del
    pipeline (clasificación/cálculo): devuelve la MISMA lista de dicts que
    _fetch_dicts hubiera devuelto de haber podido ejecutar todo en un solo
    IN — ningún lote se solapa (cada OP aparece en exactamente un lote), así
    que no hay filas duplicadas ni perdidas en los bordes.

    `sql_para_lote`: función que recibe la cadena de marcadores "?, ?, ..."
    de ESE lote y devuelve el SQL completo (permite variar la tabla/WHERE
    por caso de uso, p. ej. op1 con distintos filtros de COD).
    `params_extra`: parámetros adicionales (aparte de los OP del lote) que
    van AL FINAL de cada ejecución y se repiten igual en todos los lotes
    (p. ej. el patrón LIKE de la clasificación 2C) — nunca son parte del IN.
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


# Patrones para extraer "valor + unidad" de un texto tipo "DES X <valor>
# <UND> ...". GENERALIZADO a CUALQUIER unidad (KG, UN, u otras de hasta 6
# letras), no solo KG: la unidad es un grupo opcional/capturado, no literal.
# El token de desperdicio acepta "DES" o "DS" (sin la E) — dato de planta:
# en algunas notas lo escriben abreviado, p. ej. "DS X 613.69 K" (confirmado
# con negocio; el valor sigue siendo el desperdicio real, solo cambia cómo lo
# tipean). "\b" antes del token evita matchear "DS"/"DES" como sufijo de otra
# palabra (p. ej. no debe dispararse dentro de una palabra que termine en esas
# letras). La unidad ya era genérica (1-6 letras) y por eso "K" (sin la G) ya
# entra sin cambios adicionales — solo importa para Kardex/farma, la nota
# siempre se trata como kg sin mirar la unidad (ver _parse_desperdicio_nota).
#
# La "X" inmediatamente después de DES/DS es OPCIONAL ("DES 58 KG X" -> 58,
# dato de planta: no siempre la tipean) y el número tolera espacio alrededor
# del separador decimal ("DES X 45 .5 KG X" -> 45.5, ver _NUM_PATRON). Ambos
# ajustes son PURAMENTE de tolerancia de formato: no cambian qué se considera
# un desperdicio válido, solo qué tan laxo es el tipeo aceptado.
#
# Se intentan en orden y se usa el primero que matchee:
#   1. "(DES|DS) [X] <valor> <UND?> X"  (unidad opcional, con X de cierre) ->
#      "DES X 136.12 KG X ...", "DES X 2488 UN X VARIOS 50743",
#      "DES X 339.7 X" (sin unidad; el grupo opcional queda vacío)
#   2. "(DES|DS) [X] <valor> <UND>"     (SIN exigir X de cierre; fallback — la
#      unidad es obligatoria aquí, es lo único que acota el número) ->
#      "DES X 128 KG AJST ARRAN DESC PELUZA F 18", "DS X 613.69 K" (sin X de
#      cierre — este es el caso real que rescata la variante DS/K)
# Este patrón lo reutilizan tanto la NOTA de la OP (_parse_desperdicio_nota,
# que ignora la unidad: para la nota siempre es kg) como los movimientos
# Kardex de la regla farmacéutica (_sumar_kardex_farmaceutico, que sí necesita
# la unidad real del movimiento, p. ej. "UN"). Validado (ver test de
# regresión) que aflojar la X/el decimal NO cambia el parseo farma real (OP
# 462854, "DES X 373 UN X VARIOS" -> 373 UN, idéntico); si algún día un caso
# farma real SÍ cambiara, hay que separar un patrón propio para Kardex en vez
# de seguir compartiendo estas constantes.
_NUM_PATRON = r"\d+(?:\s*[.,]\s*\d+)?"

NOTA_DESPERDICIO_PATRONES = (
    re.compile(rf"\b(?:DES|DS)\s*(?:X\s*)?({_NUM_PATRON})\s*([A-Za-z]{{1,6}})?\s*X", re.IGNORECASE),
    re.compile(rf"\b(?:DES|DS)\s*(?:X\s*)?({_NUM_PATRON})\s*([A-Za-z]{{1,6}})\b", re.IGNORECASE),
)


def _parse_desperdicio_valor_unidad(texto):
    """
    Extrae (valor, unidad) de un texto con el patrón "DES X <valor> <UND> ...".
    `unidad` es la que aparece en el texto (p. ej. "KG", "UN"), en mayúsculas,
    o None si el texto no trae unidad (caso "DES X 339.7 X"). Devuelve
    (None, None) si no hay patrón o el valor no es numérico.
    """
    if not texto:
        return None, None
    cadena = str(texto)
    m = None
    for patron in NOTA_DESPERDICIO_PATRONES:
        m = patron.search(cadena)
        if m:
            break
    if not m:
        return None, None
    # El valor puede venir con punto ("23.5"), coma decimal manual ("23,5") o
    # espacio alrededor del separador ("23 .5", "23. 5") — se quita TODO
    # espacio interno antes de normalizar el separador. Los valores son < 1000
    # con punto decimal, así que NO se manejan separadores de miles; si por
    # robustez llegaran ambos separadores, se prioriza el punto como decimal y
    # se descartan las comas (evita que float() falle y devuelva None).
    crudo = re.sub(r"\s+", "", m.group(1).strip())
    if "." in crudo:
        crudo = crudo.replace(",", "")
    else:
        crudo = crudo.replace(",", ".")
    try:
        valor = float(crudo)
    except ValueError:
        return None, None
    unidad = (m.group(2) or "").strip().upper() or None
    return valor, unidad


def _parse_desperdicio_nota(nota):
    """
    Extrae el valor de desperdicio (KG) del campo NOTA. Ignora la unidad (para
    la nota de la OP siempre es kg, confirmado con negocio); el patrón está
    generalizado en _parse_desperdicio_valor_unidad, que también reutiliza la
    regla farmacéutica sobre movimientos Kardex (unidad UN u otras).
    Devuelve un float, o None si no se encuentra el patrón o el valor no es
    numérico.
    """
    valor, _unidad = _parse_desperdicio_valor_unidad(nota)
    return valor


def _sumar_cant1_2a(cursor, op):
    """
    Suma el consumo del detalle (op1) para una OP, filtrando los códigos que
    empiezan por '2A0' (2A02, 2A03, ... 2A09, incluido 2A08 de mezcla) más los
    '2A62' (excepción, no empieza por 2A0). Devuelve (suma, n_filas). Usa
    parámetros para la OP.

    Este filtro amplio es correcto para TODOS los productos (manga, ducto,
    película, etc.): el detalle de cada orden ya contiene solo lo que esa orden
    realmente consumió, así que 2A0% + 2A62% suma exactamente su consumo.

    FALLBACK POR FILA CANT1 -> CANT (verificado con datos reales, diagnóstico
    Fase 0/1, ventana jun-jul 2026): planta a veces NO captura CANT1 en una
    fila (queda 0/NULL) pero SÍ captura CANT; en las 344 filas donde CANT1 SÍ
    se capturó, CANT fue IDÉNTICO a CANT1 en el 100% de los casos (0
    excepciones) — ambos campos representan la MISMA magnitud de consumo, solo
    que CANT1 a veces no se registra. Por eso, POR FILA: si CANT1 > 0 se usa
    CANT1 (como siempre); si CANT1 es 0/NULL se usa CANT como respaldo. NUNCA
    se suman ambos (serían el mismo consumo contado dos veces). Una fila con
    ambos en 0/NULL sigue aportando 0, igual que antes.

    Este mismo fallback (mismo criterio POR FILA, verificado por separado con
    su propia evidencia) se replicó también en _sumar_cant1_patron para la
    mezcla 2A01% del compuesto 2A02, desde Fase 3 — ver esa función para el
    detalle de esa verificación (inicialmente se había descartado ahí por la
    coincidencia CANT==CANTE en las 5 órdenes huérfanas, hasta confirmar con
    un diagnóstico más amplio que esa coincidencia es el comportamiento típico
    del proceso, no un indicio de dato falso). Farma (Kardex) no aplica: usa
    CANT directamente, sin CANT1.

    UNIDAD: CANT1/CANT de estos códigos está en KILOGRAMOS (kg), la misma
    unidad que el valor de desperdicio de la NOTA (confirmado con negocio).
    Esta igualdad de unidades es la que hace válido el % = kg desperdicio / kg
    consumo × 100. No mezclar con CANTE de la cabecera OP, que está en metros.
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
    Suma el consumo del detalle (op1) de una OP para un ÚNICO patrón LIKE de
    COD. Parametrizada: marcadores para la OP y para el patrón (nada
    concatenado). Devuelve (suma, n_filas). Hoy la usa SOLO el compuesto 2A02
    con la mezcla 2A01% (ver REGLAS_DESPERDICIO_POR_PRODUCTO / llamador único
    en _consultar_ordenes) — es una función DISTINTA de _sumar_cant1_2a (no
    comparten código; cada una tiene su propio SQL), aunque desde Fase 3
    replican el MISMO criterio de fallback.

    FALLBACK POR FILA CANT1 -> CANT (mismo criterio que _sumar_cant1_2a,
    verificado AQUÍ por separado, no asumido): diagnóstico read-only sobre
    1054 filas 2A01 de órdenes 2A02 con CANT1>0 (ene-jul 2026) confirmó
    CANT == CANT1 exacto en 1046/1046 filas "normales genuinas" (100%) — las
    8 diferencias observadas son, sin excepción, las 8 órdenes ANULADA ya
    conocidas (Fase 2), donde CANT1>0 pero CANT=0 (no activan este fallback,
    que solo entra cuando CANT1<=0). Mismo estándar de evidencia que motivó
    el fallback de la regla general, y respaldado por conocimiento de
    negocio: en un proceso de mezcla/peletizado el desperdicio suele ser bajo
    o nulo, por eso el hallazgo previo "CANT==CANTE en las órdenes con
    CANT1=0" no es un indicio de dato falso sino el comportamiento típico del
    proceso (ver diagnóstico read-only correspondiente).

    Las 8 órdenes ANULADA NO llegan a depender de este fallback para su
    clasificación: el gate ANULA en _calcular_desperdicio_2a02 corta por
    CANTE<=0 (independiente del consumo de mezcla) ANTES de usar `suma` en
    cualquier cálculo — ver ese gate para el detalle.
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


# --- Kardex (regla farmacéutica, prefijos 2B/2C) ---------------------------
# Para estos productos la NOTA de la OP está bloqueada; el desperdicio se lee
# de los movimientos de inventario Kardex, en tres tablas con los MISMOS
# campos (COD, CANT, OP_OC, DES) separadas por ANTIGÜEDAD de la OP. Antes se
# consultaban las tres con UNION ALL por prudencia (no se sabía en cuál caía
# cada orden); validado con datos reales que la partición depende de la
# FECHA_T (término) de la propia OP, así que ahora se resuelve UNA sola tabla
# por orden (ver _tabla_kardex_por_fecha) — Kardexhi tiene ~4M filas y
# escanearla siempre añadía minutos por OP. Solo lectura.
KARDEX_TABLAS = ("Kardex", "KardexA", "Kardexhi")
KARDEX_TABLAS_VALIDAS = set(KARDEX_TABLAS)


def _tabla_kardex_por_fecha(fecha_t, hoy=None):
    """
    Resuelve en cuál de las tres tablas Kardex está una OP farmacéutica, según
    su FECHA_T (fecha de TÉRMINO; FECHA_I NO sirve para esto), relativa a la
    fecha actual — las tres particionan por antigüedad (validado con datos
    reales: OP 461221 FECHA_T=2026-07-06 -> "Kardex"; OP 445393
    FECHA_T=2025-12-22 -> "Kardexhi"):

        mismo año y mismo mes que hoy   -> "Kardex"
        mismo año, mes ANTERIOR a hoy   -> "KardexA"
        año ANTERIOR a hoy              -> "Kardexhi"

    Se compara contra la fecha actual en cada ejecución (nunca un valor
    fijo). Devuelve None si fecha_t es nula o si no encaja en ninguna de las
    tres ventanas (p. ej. una fecha futura, que no debería darse en una OP ya
    terminada) — la orden queda "sin cálculo" con alerta, sin reventar.
    `hoy` es inyectable para pruebas; por defecto date.today().
    """
    if fecha_t is None:
        return None
    if hoy is None:
        hoy = date.today()
    if fecha_t.year == hoy.year and fecha_t.month == hoy.month:
        return "Kardex"
    if fecha_t.year == hoy.year and fecha_t.month < hoy.month:
        return "KardexA"
    if fecha_t.year < hoy.year:
        return "Kardexhi"
    return None

# Detecta si un movimiento Kardex es una fila de desperdicio: su campo DES,
# ya normalizado con strip() (tolera espacios al inicio/fin del dato crudo),
# EMPIEZA con "DES X" (ancla ^ sobre el texto normalizado — a diferencia de
# NOTA_DESPERDICIO_PATRONES que busca en cualquier posición, aquí NUNCA se
# detecta "DES X" en mitad de otro texto). No se filtra por COD: la selección
# es por el contenido de DES, la orden puede tener filas de todo tipo en
# Kardex.
FILA_DESPERDICIO_PATRON = re.compile(r"^DES\s*X", re.IGNORECASE)


def _es_fila_desperdicio(des):
    """True si el campo DES (normalizado con strip()) de un movimiento Kardex
    es una fila de desperdicio."""
    return bool(des) and bool(FILA_DESPERDICIO_PATRON.match(str(des).strip()))


KARDEX_COLUMNAS = "OP_OC, COD, CANT, VMP, DOC, LOTE, DES"


def _consultar_kardex_op(cursor, op, tabla):
    """
    Trae los movimientos Kardex de una orden por OP_OC, de UNA sola tabla (la
    resuelta por _tabla_kardex_por_fecha según la FECHA_T de la OP) en vez del
    UNION ALL sobre las tres — Kardexhi tiene ~4M filas y escanearla siempre
    para las tres tablas tardaba minutos por OP.

    `tabla` DEBE venir del resultado de _tabla_kardex_por_fecha (nunca de
    entrada de usuario). El nombre de tabla no puede ir parametrizado con '?'
    en T-SQL, así que se valida contra KARDEX_TABLAS_VALIDAS (un set fijo) y
    solo entonces se interpola — la OP_OC sí va parametrizada. Solo lectura.
    """
    if tabla not in KARDEX_TABLAS_VALIDAS:
        raise ValueError(f"Tabla Kardex no válida: {tabla!r}")
    sql = f"SELECT {KARDEX_COLUMNAS} FROM {tabla} WHERE OP_OC = ?"
    return _fetch_dicts(cursor, sql, [op])


def _sumar_kardex_farmaceutico(cursor, op, fecha_t):
    """
    Numerador/denominador de la regla farmacéutica para una orden, a partir de
    sus movimientos Kardex de UNA sola tabla (ver _tabla_kardex_por_fecha,
    resuelta según la FECHA_T de la propia OP). Solo cuentan para el % las
    filas cuyo DES empieza con "DES X" (_es_fila_desperdicio); de esas, se
    parsea el valor y la unidad con _parse_desperdicio_valor_unidad. Si una
    fila DES no parsea, se IGNORA por completo (ni su valor ni su CANT
    cuentan):

        num = Σ(valor parseado de DES)     de las filas que sí parsearon
        den = Σ(CANT)                      de esas mismas filas

    Devuelve (num, den, n_filas_des, n_filas_usadas, unidad, filas, tabla):
    - n_filas_des: total de filas con patrón "DES X" encontradas (diagnóstico).
    - n_filas_usadas: cuántas de esas efectivamente parsearon (num/den las
      incluyen; n_filas_des - n_filas_usadas se ignoraron).
    - unidad: unidad común de las filas usadas (KG, UN, ...), o None si no hay
      ninguna o si las filas usadas mezclan unidades distintas (ambiguo).
    - filas: TODAS las filas Kardex de la OP (consumo + desperdicio), para
      mostrar el detalle completo en la vista — así el usuario ve qué
      material (2A/2B) se consumió aunque no haya fila "DES X" que dispare
      un %. Esto es puramente visual: el cálculo de num/den arriba sigue
      basándose SOLO en las filas "DES X" que parsean, exactamente igual que
      antes. Cada dict trae una clave extra "_usada" (bool): True solo si esa
      fila tiene el patrón "DES X" Y parseó (entró en num/den); False para
      cualquier otra fila (consumo, o DES X que no parseó).
    - tabla: la tabla Kardex efectivamente consultada, o None si no se pudo
      resolver (FECHA_T nula o fuera de las tres ventanas) — en ese caso no se
      ejecuta ninguna consulta y se devuelve todo vacío, sin reventar.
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
            continue  # fila de solo consumo: no cuenta para el %, pero SÍ se muestra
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


# Detecta si una nota tiene una construcción "DES/DS [X] <dígito>" (intento
# REAL de registrar un desperdicio), no cualquier subcadena que empiece
# igual — crítico para no dispararse con "DESASIGNACION" (ni "50679
# DESASIGNACION POR REIMPRESION"): tras el token exige, sin nada más que un
# "X" opcional y espacios de por medio, un dígito; "DESASIGNACION" sigue con
# letras ("ASIGNACION...", sin dígito inmediato) y por eso NO matchea. Se usa
# SOLO para clasificar en _calcular_desperdicio (bucket (e) vs (b)), nunca
# para extraer el valor (eso es _parse_desperdicio_nota).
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


def _consultar_ordenes(form, excluir_productos=True):
    """
    Ejecuta las consultas de cabecera (según el modo del filtro) y detalle, y
    devuelve los resultados agrupados por número de orden (OP).

    Usa siempre consultas parametrizadas. Lanza ValueError si el filtro es
    inválido y pyodbc.Error si falla la base de datos.

    `excluir_productos`: si es True (default), quita "PP FILM" (2A10, ver
    _es_pp_film_2a10) de `cabecera_filas` ANTES de traer detalle/calcular —
    el punto más temprano posible del pipeline, para que la orden excluida
    nunca dispare consultas de detalle ni entre a ninguna clasificación.
    /diagnostico pasa `excluir_productos=False` (única excepción) para
    seguir viéndolas, con trazabilidad de qué se excluye y por qué.
    """
    condicion, params_cabecera, _ = _construir_filtro(form)

    sql_cabecera = f"SELECT {CABECERA_COLUMNAS} FROM OP WHERE {condicion}"

    conn = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cabecera_filas = _fetch_dicts(cursor, sql_cabecera, params_cabecera)

        if excluir_productos:
            cabecera_filas = [
                fila for fila in cabecera_filas
                if not _es_pp_film_2a10(fila.get("COD"), fila.get("NOM"))
            ]

        # El detalle (op1) se trae para las órdenes encontradas en la cabecera,
        # EN LOTES (ver CHUNK_SIZE_IN / _fetch_por_ops_en_lotes): un rango de
        # fechas amplio puede juntar miles de OPs, y un solo IN con un
        # marcador por orden revienta el límite ~2100 parámetros del driver
        # ODBC (confirmado con 2C01 ene-jul 2026, 2488 órdenes).
        ops = [fila["OP"] for fila in cabecera_filas]
        detalle_filas = _fetch_por_ops_en_lotes(
            cursor, ops,
            lambda marcadores: (
                f"SELECT {DETALLE_COLUMNAS} FROM op1 "
                f"WHERE OP IN ({marcadores}) AND (COD LIKE '2A0%' OR COD LIKE '2A62%')"
            ),
        )

        # Suma de CANT1 (consumo 2A0%+2A62%) por cada OP, para el desperdicio.
        sumas_2a = {op: _sumar_cant1_2a(cursor, op) for op in ops}

        # Consumo de mezcla (2A01%) SOLO para las órdenes cuya regla lo requiere
        # (hoy el compuesto 2A02, que calcula por diferencia). Se detecta por la
        # misma regla registrada, evitando la consulta extra para los demás.
        cod_por_op = {fila["OP"]: fila.get("COD") for fila in cabecera_filas}
        sumas_2a01 = {
            op: _sumar_cant1_patron(cursor, op, "2A01%")
            for op in ops
            if _regla_desperdicio(cod_por_op.get(op)) is _regla_compuesto_2a01
        }

        # Movimientos Kardex SOLO para las órdenes cuya regla lo requiere (hoy
        # el farmacéutico 2B/2C, que calcula sobre las filas "DES X" de UNA
        # sola tabla Kardex/KardexA/Kardexhi, resuelta por la FECHA_T de cada
        # OP — ver _tabla_kardex_por_fecha). Se detecta por la misma regla
        # registrada, evitando la consulta extra (de solo lectura) para los
        # demás.
        fecha_t_por_op = {fila["OP"]: fila.get("FECHA_T") for fila in cabecera_filas}
        sumas_kardex = {
            op: _sumar_kardex_farmaceutico(cursor, op, fecha_t_por_op.get(op))
            for op in ops
            if _regla_desperdicio(cod_por_op.get(op)) is _regla_farmaceutica
        }

        # Detección "Automático" (op1) para la clasificación de productos 2C
        # (ver REGLAS_CLASIFICACION_2C) — SOLO se consulta si el resultado
        # tiene órdenes de un prefijo con regla "automatico" registrada. La
        # señal "Semi" no necesita consulta aparte: ya viaja en
        # detalle_kardex (lista blanca 2B, ver más abajo).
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
            # En lotes por el mismo límite ODBC (ver CHUNK_SIZE_IN): 2C01
            # solo ya junta miles de OPs en un rango de varios meses.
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

    # Agrupar cabecera y detalle por número de orden (OP).
    agrupado = {}

    def _bucket(op):
        return agrupado.setdefault(
            op, {"op": op, "cabecera": None, "detalle": [], "detalle_kardex": []})

    for fila in cabecera_filas:
        _bucket(fila["OP"])["cabecera"] = fila
    for fila in detalle_filas:
        _bucket(fila["OP"])["detalle"].append(fila)
    for op, tupla_kardex in sumas_kardex.items():
        filas_kardex = tupla_kardex[5]  # posición 5: filas (todas, sin filtrar)
        _bucket(op)["detalle_kardex"] = [
            f for f in filas_kardex if _en_lista_blanca_detalle_kardex(f)
        ]

    # Calcular el desperdicio de cada orden (regla según el producto).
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

        # Clasificación Automático/Semi-automático (filtro de presentación,
        # ver REGLAS_CLASIFICACION_2C) — solo para los 5 productos 2C de la
        # tabla; para cualquier otro producto queda en None (sin filtro).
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

    # Ordenar por número de OP para una salida estable.
    return [agrupado[k] for k in sorted(agrupado)]


def _extraer_filtro(form):
    """
    Extrae el filtro en un dict simple para reenviarlo (campos hidden) desde
    la vista de resultados hacia la ruta de exportación.
    """
    _, _, filtro = _construir_filtro(form)
    return filtro


def _porcentaje_ponderado(num, den):
    """
    % de desperdicio ponderado de un grupo: suma(valor_nota) / suma(CANT1) * 100.
    Devuelve None si no hay base (den <= 0), coherente con _calcular_desperdicio.
    """
    if den and den > 0:
        return round((num / den) * 100, 2)
    return None


def _agrupar_ponderado(ordenes, clave):
    """
    Agrupa las órdenes ya consultadas (en memoria, sin tocar SQL) según la
    función `clave(orden) -> (id_grupo, etiqueta)` y calcula por grupo el
    desperdicio PONDERADO: suma(valor_nota) / suma(suma_cant1) * 100, NO el
    promedio de los % individuales.

    Solo acumula en el ponderado las órdenes con valor_nota y suma_cant1
    válidos (las mismas que producen un porcentaje en _calcular_desperdicio);
    `n_ordenes` cuenta todas las órdenes del grupo. Si `clave` devuelve None
    para una orden, esa orden se omite del agrupado.

    Devuelve una lista de dicts: {id, etiqueta, n_ordenes, porcentaje}.
    """
    grupos = {}
    for orden in ordenes:
        info = clave(orden)
        if info is None:
            continue
        gid, etiqueta = info
        g = grupos.get(gid)
        if g is None:
            g = grupos[gid] = {
                "id": gid,
                "etiqueta": etiqueta,
                "n_ordenes": 0,
                "num": 0.0,
                "den": 0.0,
            }
        g["n_ordenes"] += 1

        desp = orden.get("desperdicio") or {}
        num = desp.get("num_ponderado")
        den = desp.get("den_ponderado")
        # DEFINICIÓN DEL PONDERADO: cada orden aporta un numerador (kg de
        # desperdicio) y un denominador (su base) que fija cada regla:
        #   - Regla por nota: num = kg de la nota, den = consumo (2A0%+2A62%).
        #   - Regla 2A02 (por diferencia): num = kg (consumido-entregado, >=0),
        #     den = entregado (CANTE).
        # Solo entran las órdenes con base den > 0 (las mismas que producen un %
        # por orden); las órdenes sin nota, sin consumo o sin entregado NO se
        # incluyen (ni su num ni su den). Un grupo por mes/cliente puede mezclar
        # ambos métodos: el ponderado sigue siendo Σnum/Σden×100 y es coherente
        # porque en ambos num=kg de desperdicio y den=base de la orden.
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
    """Clave de agrupación por producto: usa COD/NOM de la cabecera."""
    cab = orden.get("cabecera") or {}
    cod = cab.get("COD")
    nom = cab.get("NOM")
    cod_txt = str(cod).strip() if cod is not None else ""
    nom_txt = str(nom).strip() if nom is not None else ""
    etiqueta = " — ".join(p for p in (cod_txt, nom_txt) if p) or "Sin producto"
    return (cod_txt or "—", etiqueta)


def _hacer_clave_cliente(mapa_clientes):
    """
    Devuelve una función clave(orden) -> (id_grupo, etiqueta) para agrupar
    "Por cliente" (Opción B: grupo conjunto). El grupo se determina por el
    producto (COD) de la orden vía la relación producto->cliente(s):

    - Producto con varios clientes (p. ej. ["FMCA","BEKER"]) -> un ÚNICO grupo
      "FMCA + BEKER" (clientes unidos por " + ", en el orden almacenado). Las
      referencias compartidas NO se suman a cada cliente por separado.
    - Producto con un cliente -> grupo con ese nombre.
    - Producto que NO está en la relación -> "Sin cliente asignado".

    Cada orden cae en EXACTAMENTE un grupo, así la suma de los grupos iguala el
    total (sin doble conteo). El % lo calcula _agrupar_ponderado igual que el
    resto (Σ num / Σ den × 100, respetando nota/diferencia).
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
    """Clave de agrupación por año-mes de FECHA_I."""
    cab = orden.get("cabecera") or {}
    fecha = cab.get("FECHA_I")
    if isinstance(fecha, datetime):
        gid = f"{fecha.year:04d}-{fecha.month:02d}"
        return (gid, gid)
    if hasattr(fecha, "year") and hasattr(fecha, "month"):
        gid = f"{fecha.year:04d}-{fecha.month:02d}"
        return (gid, gid)
    # Sin fecha utilizable: se agrupa aparte y se ordena al final.
    return ("9999-99", "Sin fecha")


def _clave_dia(orden):
    """Clave de agrupación por día (YYYY-MM-DD) de FECHA_I."""
    cab = orden.get("cabecera") or {}
    fecha = cab.get("FECHA_I")
    if isinstance(fecha, datetime) or (
        hasattr(fecha, "year") and hasattr(fecha, "month") and hasattr(fecha, "day")
    ):
        gid = f"{fecha.year:04d}-{fecha.month:02d}-{fecha.day:02d}"
        return (gid, gid)
    # Sin fecha utilizable: se agrupa aparte y se ordena al final.
    return ("9999-99-99", "Sin fecha")


def _fechas_validas(ordenes):
    """
    Devuelve las FECHA_I utilizables como objetos date (normaliza datetime a
    date para poder medir el rango sin mezclar tipos).
    """
    fechas = []
    for orden in ordenes:
        cab = orden.get("cabecera") or {}
        f = cab.get("FECHA_I")
        if isinstance(f, datetime):
            fechas.append(f.date())
        elif hasattr(f, "year") and hasattr(f, "month") and hasattr(f, "day"):
            fechas.append(f)
    return fechas


# Umbral (en días) para decidir la granularidad del gráfico temporal: si el
# rango de la consulta supera este valor se agrupa por mes; si no, por día.
UMBRAL_DIAS_AGRUPAR_MES = 60


def _tendencia_por_grupo(ordenes, orden_productos, agrupacion):
    """
    Serie temporal por producto para el gráfico de líneas del tab Resumen:
    una línea por producto, con el % de desperdicio ponderado en cada periodo.

    Reutiliza _agrupar_ponderado con una clave compuesta (producto, periodo);
    NO lanza consultas nuevas a SQL Server. `orden_productos` indica el orden
    en que deben salir los productos (el mismo del gráfico de barras) para que
    los colores de la paleta sean coherentes entre ambos gráficos.

    Devuelve {labels, series, agrupacion, suficiente}. `suficiente` es False si
    no hay al menos dos periodos que graficar (una línea necesita >= 2 puntos).
    """
    clave_periodo = _clave_dia if agrupacion == "día" else _clave_mes

    def _clave(orden):
        pid, plabel = _clave_producto(orden)
        perid, perlabel = clave_periodo(orden)
        return ((pid, perid), (plabel, perlabel))

    celdas = _agrupar_ponderado(ordenes, _clave)

    # Periodos del eje X, ordenados cronológicamente por su id.
    periodos = {}
    valores = {}
    for c in celdas:
        _, perid = c["id"]
        plabel, perlabel = c["etiqueta"]
        periodos.setdefault(perid, perlabel)
        valores[(plabel, perid)] = c["porcentaje"]

    periodos_orden = sorted(periodos)
    labels = [periodos[p] for p in periodos_orden]

    # Una serie por producto, respetando el orden recibido y solo con productos
    # que tengan al menos un punto con % calculable (evita líneas vacías).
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


# Regla de color del % de desperdicio (única fuente de verdad en backend):
#   0% <= x < 5%  -> verde (aceptable) · 5% <= x < 10% -> amber (atención) ·
#   x >= 10%      -> naranja (alto)
# UMBRALES ajustados (antes: <10 verde / 10-15 amber / >15 naranja) — los
# colores en sí NO cambiaron, solo los cortes. 5% y 10% pertenecen al color
# SUPERIOR (amber y naranja respectivamente); el 0% real sigue en verde.
# El macro Jinja `nivel_pct` (macros.html) y el JS `nivelDesperdicio` (motor
# de recálculo en vivo, ordenes_resultado.html) replican esta MISMA regla —
# si se vuelve a tocar el umbral, actualizar los 3 en paridad.
def _nivel_desperdicio(pct):
    """Devuelve 'verde' | 'amber' | 'naranja' según el % (None -> None)."""
    if pct is None:
        return None
    if pct < 5:
        return "verde"
    if pct < 10:
        return "amber"
    return "naranja"


# Colores de traza para las sparklines (coherentes con los tokens CSS).
_NIVEL_HEX = {"verde": "#0E9F6E", "amber": "#E8A317", "naranja": "#F07A1E"}
_GRIS_SPARK = "#C7CAD1"
_GRIS_SPARK_DOT = "#9296A1"

# Umbral de pendiente (|slope| en % por orden) para considerar la tendencia
# "estable" en lugar de "sube"/"baja".
UMBRAL_PENDIENTE = 0.1


def _sparkline(puntos, nivel):
    """
    Construye una mini-línea (sparkline) SVG a partir de la serie de % por
    orden del producto. Devuelve las coordenadas listas para el <polyline> y el
    punto final, escaladas a un viewBox de 120x30. La forma se escala al propio
    rango del producto (min..max) porque interesa la tendencia, no el absoluto.
    """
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
        # Indicio: línea punteada gris (se estiliza en CSS/atributo).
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
    """
    Dirección de la tendencia del desperdicio de un producto:
      - <=1 punto -> 'na' ('— dato único')
      - 2 puntos  -> 'na' ('indicio (2 datos)')
      - 3+ puntos -> pendiente de una regresión lineal simple sobre TODOS los
        puntos; <0 'baja' (mejora), >0 'sube' (empeora), ~0 'estable'.
    """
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


def _productos_resumen(ordenes):
    """
    Construye la lista de productos para el tab Resumen (barras horizontales y
    tabla de tendencia con sparklines), en memoria y sin nuevas consultas.

    Por producto (agrupado por COD): nombre, código, nº de órdenes, % ponderado
    global, nivel de color, ancho de barra relativo al máximo, sparkline SVG de
    la serie de % por orden (cronológica) y dirección por regresión lineal.
    Se ordena de mayor a menor % y se excluyen productos sin % calculable.
    """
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
        # Mismo criterio de ponderado que _agrupar_ponderado: num = kg de
        # desperdicio, den = base de la orden (consumo por nota; entregado para
        # 2A02). Solo entran las órdenes con base > 0.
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
            continue  # sin % calculable -> no se grafica ni se lista
        # Serie de % por orden, en orden cronológico (fecha ascendente).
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
    # Ancho de barra proporcional al máximo % (el primero tras ordenar).
    maximo = productos[0]["porcentaje"] if productos else 0.0
    for p in productos:
        p["width"] = round(p["porcentaje"] / maximo * 100) if maximo > 0 else 0
    return productos


def _fecha_orden(cab):
    """Fecha de la orden como date ordenable; sentinela alto si no hay fecha."""
    f = cab.get("FECHA_I")
    if isinstance(f, datetime):
        return f.date()
    if hasattr(f, "year") and hasattr(f, "month") and hasattr(f, "day"):
        return f
    return date.max


# Umbral de órdenes CON CÁLCULO (den_ponderado > 0) que debe alcanzar un
# producto para poder ganar los KPIs "Desperdicio más alto"/"más bajo" (ver
# _kpis_producto_extremos). Decisión de negocio: descarta productos de
# prueba/con muy pocas órdenes (1 sola OP con un % extremo) que distorsionan
# el KPI — nombrada aparte para poder ajustarla fácil.
MIN_ORDENES_KPI = 5


def _kpis_producto_extremos(ordenes, min_ordenes=MIN_ORDENES_KPI):
    """
    KPIs "Desperdicio más alto"/"más bajo" POR PRODUCTO (ya no por orden
    individual): agrupa por producto (mismo criterio que _productos_resumen)
    y, entre los productos con AL MENOS `min_ordenes` órdenes CON CÁLCULO
    (den_ponderado > 0 — no cuenta el total de órdenes del producto, solo las
    que tienen base para el ponderado), devuelve el de mayor/menor % ponderado
    (Σnum/Σden×100, el mismo que "Por producto"/"Top 8").

    Si NINGÚN producto alcanza el umbral, devuelve (None, None) — el umbral
    NUNCA se baja ni se cae a un producto con menos órdenes (así un producto
    con una sola OP de prueba y un % extremo no puede ganar el KPI).

    Devuelve (max, min), cada uno None o
    {cod, nom, n_ordenes (=n_con_calculo), porcentaje}.
    """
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
    """
    Construye los KPIs y los datos para los gráficos del tab "Resumen" a partir
    de los resultados ya obtenidos en memoria (NO lanza consultas nuevas a SQL
    Server). Reutiliza la agregación por producto de `analisis`.

    Devuelve un dict apto para serializar a JSON y consumir desde Chart.js:
    - total: nº de órdenes de la consulta.
    - max / min: POR PRODUCTO (ver _kpis_producto_extremos), no por orden --
      {cod, nom, n_ordenes, porcentaje} del producto con mayor/menor %
      ponderado entre los que tienen >= MIN_ORDENES_KPI órdenes con cálculo
      (None si ninguno alcanza el umbral).
    - promedio_ponderado: suma(valor_nota) / suma(CANT1) * 100 del conjunto
      (sin cambios, sigue siendo global — NO usa el umbral de MIN_ORDENES_KPI).
    - grafico_producto / grafico_tiempo: {labels, data} listos para graficar.
    """
    total = len(ordenes)

    # Ponderado general (KPI "Promedio ponderado" - global, sin umbral).
    num_total = 0.0
    den_total = 0.0
    for orden in ordenes:
        desp = orden.get("desperdicio") or {}
        num = desp.get("num_ponderado")
        den = desp.get("den_ponderado")
        # Mismo criterio de ponderado: num = kg de desperdicio, den = base de la
        # orden (consumo por nota; entregado para 2A02). Solo con base > 0.
        if num is not None and den is not None and float(den) > 0:
            num_total += float(num)
            den_total += float(den)

    promedio = _porcentaje_ponderado(num_total, den_total)

    # KPIs "más alto"/"más bajo": por producto, con el umbral MIN_ORDENES_KPI.
    max_kpi, min_kpi = _kpis_producto_extremos(ordenes)

    # Gráfico por producto: reutiliza la agregación (ya ordenada desc) del tab
    # Análisis; solo se grafican los grupos con % calculable.
    prod = [f for f in analisis["por_producto"] if f["porcentaje"] is not None]
    grafico_producto = {
        "labels": [f["etiqueta"] for f in prod],
        "data": [f["porcentaje"] for f in prod],
    }

    # Gráfico temporal: por día si el rango es corto, por mes si es amplio.
    fechas = _fechas_validas(ordenes)
    agrupacion = "mes"
    if fechas and (max(fechas) - min(fechas)).days <= UMBRAL_DIAS_AGRUPAR_MES:
        agrupacion = "día"
    clave = _clave_mes if agrupacion == "mes" else _clave_dia
    temporal = _agrupar_ponderado(ordenes, clave)
    temporal.sort(key=lambda f: f["id"])  # cronológico; "Sin fecha" al final
    temporal = [f for f in temporal if f["porcentaje"] is not None]
    grafico_tiempo = {
        "labels": [f["etiqueta"] for f in temporal],
        "data": [f["porcentaje"] for f in temporal],
        "agrupacion": agrupacion,
    }

    # Tendencia por producto (líneas): reutiliza la agregación en memoria y el
    # orden de productos del gráfico de barras para colores coherentes.
    tendencia = _tendencia_por_grupo(ordenes, grafico_producto["labels"], agrupacion)

    # Productos para el tab Resumen v2 (barras horizontales + tabla sparklines).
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
    """
    Construye el análisis agregado sobre los resultados ya obtenidos en memoria
    (NO lanza consultas nuevas a SQL Server). Devuelve un dict con tres bloques:

    - por_producto: agrupado por COD/NOM, ordenado de mayor a menor % ponderado.
    - por_mes: agrupado por año-mes de FECHA_I, ordenado cronológicamente.
    - por_cliente: pendiente hasta que la consulta de OP incorpore el cliente;
      la estructura ya queda lista para poblarla sin rehacer el tab.
    """
    por_producto = _agrupar_ponderado(ordenes, _clave_producto)
    # Mayor desperdicio primero; None (sin base) al final.
    por_producto.sort(
        key=lambda f: (f["porcentaje"] is None, -(f["porcentaje"] or 0.0))
    )

    por_mes = _agrupar_ponderado(ordenes, _clave_mes)
    por_mes.sort(key=lambda f: f["id"])  # cronológico; "Sin fecha" (9999-99) al final

    # --- Por cliente (Opción B: grupo conjunto) ---
    # Se agrupa vía la relación CIFRADA producto->cliente(s). Si la clave falta
    # o el archivo no es descifrable, se degrada con un mensaje claro sin
    # romper el resto del análisis (producto/mes siguen funcionando).
    try:
        mapa_clientes = cargar_clientes()
        clave_cliente = _hacer_clave_cliente(mapa_clientes)
        # Se anota el id de grupo en cada orden para que el acordeón del tab
        # empareje sus miembros sin rehacer el mapeo en la plantilla.
        for orden in ordenes:
            orden["grupo_cliente"] = clave_cliente(orden)[0]
        filas_cliente = _agrupar_ponderado(ordenes, clave_cliente)
        # Mayor desperdicio primero; "Sin cliente asignado" y % None al final.
        filas_cliente.sort(
            key=lambda f: (
                f["id"] == "Sin cliente asignado",
                f["porcentaje"] is None,
                -(f["porcentaje"] or 0.0),
            )
        )
        por_cliente = {"disponible": True, "mensaje": None, "filas": filas_cliente}
    except ClientesError as exc:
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
    """
    Dataset por orden para el motor de agregación en cliente (buscador que
    re-renderiza Resultado/Análisis/Resumen sin reconsultar). Se llama DESPUÉS
    de _analizar_ordenes (que anota `grupo_cliente` en cada orden) para poder
    incluirlo. NO recalcula nada: solo lee valores que el backend YA calculó
    (num_ponderado/den_ponderado/porcentaje de la regla de cada orden, el
    mismo grupo_cliente Opción B de Análisis).

    `mes` usa FECHA_I (igual que _clave_mes; FECHA_T es solo para resolver la
    tabla Kardex, un asunto distinto). `fecha` (ISO YYYY-MM-DD o None) es un
    campo EXTRA no pedido explícitamente, necesario para que el sparkline de
    "Tendencia por producto" ordene los puntos cronológicamente igual que
    _fecha_orden — con "mes" solo, dos órdenes del mismo mes quedarían en
    orden arbitrario y el sparkline no coincidiría con el de Python.
    `suma_cant1`/`desperdicio_kg`/`unidad` también se agregan (ya calculados,
    cero costo) para que las sub-tablas de detalle del acordeón (clic en una
    fila de Análisis) puedan reconstruirse completas en JS, igual que
    ui.detalle_grupo hoy en Jinja.

    IMPORTANTE: `suma_cant1`/`den_ponderado` de la regla por NOTA vienen tal
    cual de pyodbc (decimal.Decimal, ver _sumar_cant1_2a), no como float — a
    diferencia de las reglas 2A02/kardex que ya normalizan. `tojson`/`json`
    NO sabe serializar Decimal, así que aquí se fuerza float() a los 4 campos
    numéricos (ninguno debe llegar nunca como Decimal al HTML).

    `motivo` (p. ej. "anulada") se agrega tal cual para que el JS pueda
    mostrar el mismo badge informativo "Anulada" que el render inicial
    (Jinja), en paridad — ver detalleGrupoHtml/pctBadgeHtml.
    """
    def _num(v):
        return float(v) if v is not None else None

    datos = []
    for orden in ordenes:
        cab = orden.get("cabecera") or {}
        desp = orden.get("desperdicio") or {}
        fecha_i = cab.get("FECHA_I")
        # Mismo criterio que _clave_mes: pyodbc puede devolver datetime.datetime
        # O datetime.date "pelado" (sin hora) según el tipo de columna en SQL
        # Server; hay que aceptar ambos, no solo datetime.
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


@app.route("/ordenes-produccion/consultar", methods=["POST"])
@login_required
def ordenes_produccion_consultar():
    """
    Ejecuta la consulta y renderiza los resultados agrupados por orden.
    """
    try:
        ordenes = _consultar_ordenes(request.form)
    except ValueError as exc:
        return render_template(
            "ordenes_resultado.html", error=str(exc), ordenes=[]
        ), 400
    except Exception as exc:
        return render_template(
            "ordenes_resultado.html",
            error=str(exc),
            traceback=traceback.format_exc(),
            ordenes=[],
        ), 500

    analisis = _analizar_ordenes(ordenes)
    filtro = _extraer_filtro(request.form)
    # Columna "Uso" en Análisis "Por producto": SOLO presentación, exclusiva
    # de 2A10 (ver PROMPT "Uso"). "Qué código fue consultado" se sabe por
    # filtro.cod (modo=producto); en modo=orden no hay un único código, así
    # que la columna no se muestra (no hay una forma confiable de saberlo).
    mostrar_uso = (
        filtro.get("modo") == "producto"
        and str(filtro.get("cod") or "").strip().upper().startswith("2A10")
    )
    # usos_map crudo (clave=sufijo de 4 dígitos) se embebe para el motor JS
    # (paridad exacta con uso_de_producto/obtener_uso en el render inicial);
    # se carga solo si aplica, para no tocar el archivo en consultas de otros
    # prefijos.
    try:
        usos_map = cargar_usos() if mostrar_uso else {}
    except UsosError:
        usos_map = {}
    # Filtro "Proceso" (Automático/Semi-automático/Sin clasificar, ver
    # REGLAS_CLASIFICACION_2C): visible solo si AL MENOS una orden del
    # resultado quedó clasificada (orden["proceso_2c"] no es None) — eso
    # ocurre únicamente para los 5 productos 2C de la tabla, en cualquier
    # modo de búsqueda (producto u orden), sin tener que adivinar el prefijo
    # consultado.
    mostrar_proceso_2c = any(o.get("proceso_2c") is not None for o in ordenes)
    return render_template(
        "ordenes_resultado.html",
        error=None,
        ordenes=ordenes,
        analisis=analisis,
        resumen=_resumen_ordenes(ordenes, analisis),
        filtro=filtro,
        ordenes_data=_ordenes_data_json(ordenes),
        min_ordenes_kpi=MIN_ORDENES_KPI,
        mostrar_uso=mostrar_uso,
        usos_map=usos_map,
        mostrar_proceso_2c=mostrar_proceso_2c,
    ), 200


def _generar_excel(ordenes):
    """
    Construye un .xlsx en memoria: una sola tabla con una fila por OP y las
    columnas OP, Fecha, Metros, Kg compuesto, Kg desperdicio, Unidad y
    % desperdicio. La columna Unidad aclara en qué unidad están las dos
    anteriores: 'KG' para las reglas por nota/diferencia, o la unidad real del
    movimiento (p. ej. 'UN') para la regla farmacéutica (Kardex).
    Si una OP tiene alerta, el % y los Kg desperdicio quedan con el texto de la
    alerta / vacíos. Devuelve un BytesIO listo para send_file.
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Órdenes de Producción"

    header_font = Font(bold=True, color="334155")
    header_fill = PatternFill("solid", fgColor="F1F5F9")
    left = Alignment(horizontal="left", vertical="center")

    encabezados = [
        "OP",
        "Código",
        "Nombre",
        "Fecha",
        "Metros",
        "Kg compuesto",
        "Kg desperdicio",
        "Unidad",
        "% desperdicio",
    ]
    for i, texto in enumerate(encabezados, start=1):
        c = ws.cell(row=1, column=i, value=texto)
        c.font = header_font
        c.fill = header_fill
        c.alignment = left

    fila = 2
    for orden in ordenes:
        cab = orden.get("cabecera") or {}
        d = orden.get("desperdicio", {})
        alerta = d.get("alerta")

        # Kg de desperdicio method-agnostic: la nota (regla general) o la
        # diferencia consumido-entregado (regla 2A02). None si hay alerta.
        if alerta:
            kg_desperdicio = d.get("desperdicio_kg")  # None si no fue calculable
            porcentaje = alerta
        else:
            kg_desperdicio = d.get("desperdicio_kg")
            porcentaje = d.get("porcentaje")

        # La fecha viene como datetime; nos quedamos solo con la parte de fecha
        # para que Excel no muestre hora/minutos/segundos.
        fecha_i = cab.get("FECHA_I")
        if isinstance(fecha_i, datetime):
            fecha_i = fecha_i.date()

        valores = [
            orden.get("op"),
            cab.get("COD"),        # Código
            cab.get("NOM"),        # Nombre
            fecha_i,               # Fecha (sin hora)
            cab.get("CANTE"),      # Metros (para 2A02 = kg entregado)
            d.get("suma_cant1"),   # Consumo (2A0/2A62; 2A02=mezcla 2A01; Kardex=Σ CANT)
            kg_desperdicio,        # Desperdicio (nota, diferencia o Kardex)
            d.get("unidad"),       # Unidad del consumo/desperdicio (KG, UN, ...)
            porcentaje,            # % o texto de alerta
        ]
        for i, valor in enumerate(valores, start=1):
            celda = ws.cell(row=fila, column=i, value=valor)
            # Columna 4 = Fecha: formato de fecha sin componente de hora.
            if i == 4 and valor is not None:
                celda.number_format = "yyyy-mm-dd"
        fila += 1

    # Anchos de columna para legibilidad
    anchos = [12, 14, 30, 14, 12, 16, 16, 10, 26]
    for i, ancho in enumerate(anchos, start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = ancho

    salida = BytesIO()
    wb.save(salida)
    salida.seek(0)
    return salida


@app.route("/ordenes-produccion/exportar", methods=["POST"])
@login_required
def ordenes_produccion_exportar():
    """
    Reejecuta la consulta con el mismo filtro y devuelve un archivo .xlsx.
    """
    try:
        ordenes = _consultar_ordenes(request.form)
    except ValueError as exc:
        return f"Filtro inválido: {exc}", 400
    except Exception as exc:
        return f"Error al consultar la base de datos: {exc}", 500

    excel = _generar_excel(ordenes)
    nombre = f"ordenes_produccion_{datetime.now():%Y%m%d_%H%M}.xlsx"
    return send_file(
        excel,
        as_attachment=True,
        download_name=nombre,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _criterios_reporte(filtro):
    """Texto legible de los criterios de la consulta para la portada del PDF."""
    if not filtro:
        return "Todos los resultados"
    if filtro.get("modo") == "orden":
        ops = ", ".join(str(o) for o in filtro.get("ordenes", []))
        return f"Órdenes (OP): {ops}"
    return (f"Producto {filtro.get('cod', '')}% · "
            f"Fechas {filtro.get('fecha_desde', '')} a {filtro.get('fecha_hasta', '')}")


def _generar_pdf(ordenes, analisis, resumen, filtro):
    """
    Construye el "Reporte de desperdicio" en PDF (en servidor) reutilizando los
    datos ya calculados por _consultar_ordenes / _analizar_ordenes /
    _resumen_ordenes. Texto real seleccionable, paginado, con la paleta índigo
    del aplicativo. Devuelve un BytesIO. Importa ReportLab de forma perezosa
    para que su ausencia solo afecte a esta ruta, no al arranque de la app.
    """
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfgen import canvas as _canvas
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer,
                                    Table, TableStyle, LongTable)

    # --- Paleta (design tokens del aplicativo) ---
    PRIMARIO = colors.HexColor("#4F46E5")
    PRIMARIO_OSC = colors.HexColor("#4338CA")
    PRIMARIO_SUAVE = colors.HexColor("#EEF0FE")
    TEXTO = colors.HexColor("#141519")
    TEXTO2 = colors.HexColor("#5C6270")
    TEXTO3 = colors.HexColor("#9296A1")
    BORDE = colors.HexColor("#EAEBEF")
    FONDO = colors.HexColor("#FBFBFC")
    VERDE = colors.HexColor("#0E9F6E")
    AMBER = colors.HexColor("#E8A317")
    NARANJA = colors.HexColor("#F07A1E")
    # Colores de texto del % (variantes -txt, legibles sobre fondo claro).
    HEX_PCT = {"verde": "#0E9F6E", "amber": "#A67908", "naranja": "#D9631A"}
    BAR_COL = {"verde": VERDE, "amber": AMBER, "naranja": NARANJA}

    fecha_gen = datetime.now().strftime("%Y-%m-%d %H:%M")
    ancho_util = A4[0] - 36 * mm  # márgenes de 18mm por lado

    def esc(s):
        return (str(s) if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def hex_pct(pct):
        return HEX_PCT.get(_nivel_desperdicio(pct), "#5C6270")

    def fmt_num(x):
        if x is None:
            return "—"
        try:
            f = float(x)
        except (TypeError, ValueError):
            return esc(x)
        if abs(f - round(f)) < 1e-9:
            return str(int(round(f)))
        return f"{f:.2f}"

    def fmt_fecha(f):
        if isinstance(f, datetime) or hasattr(f, "strftime"):
            try:
                return f.strftime("%Y-%m-%d")
            except (ValueError, AttributeError):
                return "—"
        return "—"

    # --- Estilos de párrafo ---
    S = {
        "title": ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=20,
                                textColor=PRIMARIO_OSC, leading=23, spaceAfter=3),
        "sub": ParagraphStyle("sub", fontName="Helvetica", fontSize=9.5, textColor=TEXTO2, leading=13),
        "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=13, textColor=TEXTO,
                            leading=16, spaceBefore=16, spaceAfter=8),
        "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=8.5, textColor=TEXTO, leading=11),
        "cellr": ParagraphStyle("cellr", fontName="Helvetica", fontSize=8.5, textColor=TEXTO, leading=11, alignment=2),
        "cellc": ParagraphStyle("cellc", fontName="Helvetica", fontSize=8.5, textColor=TEXTO, leading=11, alignment=1),
        "th": ParagraphStyle("th", fontName="Helvetica-Bold", fontSize=7.5, textColor=TEXTO3, leading=10),
        "thr": ParagraphStyle("thr", fontName="Helvetica-Bold", fontSize=7.5, textColor=TEXTO3, leading=10, alignment=2),
        "thc": ParagraphStyle("thc", fontName="Helvetica-Bold", fontSize=7.5, textColor=TEXTO3, leading=10, alignment=1),
        "klab": ParagraphStyle("klab", fontName="Helvetica", fontSize=8, textColor=TEXTO2, leading=10),
        "kval": ParagraphStyle("kval", fontName="Helvetica-Bold", fontSize=19, textColor=TEXTO, leading=21, spaceBefore=3),
        "ksub": ParagraphStyle("ksub", fontName="Helvetica", fontSize=7.5, textColor=TEXTO3, leading=10, spaceBefore=2),
        "empty": ParagraphStyle("empty", fontName="Helvetica", fontSize=12, textColor=TEXTO2, alignment=1, leading=18),
    }

    # --- Canvas con encabezado/pie y numeración "Página X de Y" ---
    class _CanvasReporte(_canvas.Canvas):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._paginas = []

        def showPage(self):
            self._paginas.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._paginas)
            for i, estado in enumerate(self._paginas, start=1):
                self.__dict__.update(estado)
                self._encabezado_pie(i, total)
                super().showPage()
            super().save()

        def _encabezado_pie(self, num, total):
            w, h = A4
            lm, rm = 18 * mm, 18 * mm
            # Encabezado: marca PLASTITEC + módulo
            self.setFillColor(PRIMARIO)
            self.setFont("Helvetica-Bold", 11)
            self.drawString(lm, h - 15 * mm, "PLASTITEC")
            x2 = lm + self.stringWidth("PLASTITEC", "Helvetica-Bold", 11) + 5
            self.setFillColor(TEXTO3)
            self.setFont("Helvetica", 9)
            self.drawString(x2, h - 15 * mm, "— Cálculo de desperdicio")
            self.setStrokeColor(BORDE)
            self.setLineWidth(0.7)
            self.line(lm, h - 17 * mm, w - rm, h - 17 * mm)
            # Pie: fecha de generación + numeración
            self.line(lm, 15 * mm, w - rm, 15 * mm)
            self.setFillColor(TEXTO3)
            self.setFont("Helvetica", 8)
            self.drawString(lm, 10.5 * mm, f"Generado: {fecha_gen}")
            self.drawRightString(w - rm, 10.5 * mm, f"Página {num} de {total}")

    flow = []
    flow.append(Paragraph("Reporte de desperdicio", S["title"]))
    flow.append(Paragraph(esc(_criterios_reporte(filtro)), S["sub"]))
    flow.append(Paragraph(f"Fecha de generación: {fecha_gen}", S["sub"]))
    flow.append(Spacer(1, 4 * mm))

    # --- Caso límite: sin resultados ---
    if not ordenes:
        flow.append(Spacer(1, 40 * mm))
        flow.append(Paragraph(
            "Sin datos para el reporte.<br/>"
            "La consulta no devolvió órdenes con el filtro indicado.", S["empty"]))
        buf = BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                                topMargin=24 * mm, bottomMargin=20 * mm,
                                title="Reporte de desperdicio")
        doc.build(flow, canvasmaker=_CanvasReporte)
        buf.seek(0)
        return buf

    productos = resumen.get("productos", [])

    # --- 2. Resumen ejecutivo (KPIs) ---
    flow.append(Paragraph("Resumen ejecutivo", S["h2"]))

    def kpi_cell(label, valor, color_hex, sub):
        return [
            Paragraph(esc(label), S["klab"]),
            Paragraph(f'<font color="{color_hex}">{esc(valor)}</font>', S["kval"]),
            Paragraph(esc(sub), S["ksub"]),
        ]

    maxk, mink = resumen.get("max"), resumen.get("min")
    prom = resumen.get("promedio_ponderado")
    kpis = [[
        kpi_cell("Órdenes encontradas", resumen.get("total", 0), "#141519",
                 f"{len(analisis.get('por_producto', []))} producto(s)"),
        # "más alto"/"más bajo" son POR PRODUCTO (ver _kpis_producto_extremos),
        # no por orden individual -- el sub muestra código/nombre + N órdenes.
        kpi_cell("Desperdicio más alto", f"{maxk['porcentaje']}%" if maxk else "—",
                 hex_pct(maxk["porcentaje"]) if maxk else "#5C6270",
                 f"{maxk['cod']} — {maxk['nom']} ({maxk['n_ordenes']} órdenes)" if maxk else f"sin producto con ≥{MIN_ORDENES_KPI} órdenes"),
        kpi_cell("Desperdicio más bajo", f"{mink['porcentaje']}%" if mink else "—",
                 hex_pct(mink["porcentaje"]) if mink else "#5C6270",
                 f"{mink['cod']} — {mink['nom']} ({mink['n_ordenes']} órdenes)" if mink else f"sin producto con ≥{MIN_ORDENES_KPI} órdenes"),
        kpi_cell("Promedio ponderado", f"{prom}%" if prom is not None else "—",
                 hex_pct(prom) if prom is not None else "#5C6270", "sobre volumen total"),
    ]]
    t_kpi = Table(kpis, colWidths=[ancho_util / 4.0] * 4)
    t_kpi.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.7, BORDE),
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 11), ("BOTTOMPADDING", (0, 0), (-1, -1), 11),
    ]))
    flow.append(t_kpi)
    flow.append(Spacer(1, 3 * mm))
    flow.append(Paragraph(
        "El % ponderado se calcula solo sobre las órdenes con nota de desperdicio; "
        "el consumo de órdenes sin nota no se incluye en el denominador.", S["ksub"]))

    # --- 3. Ranking de desperdicio por producto (tabla + barras) ---
    flow.append(Paragraph("Ranking de desperdicio por producto", S["h2"]))
    if productos:
        maximo = productos[0]["porcentaje"] or 0
        datos = [[Paragraph("PRODUCTO", S["th"]), Paragraph("ÓRDENES", S["thc"]),
                  Paragraph("NIVEL", S["th"]), Paragraph("% DESP.", S["thr"])]]
        for p in productos:
            barw = (p["porcentaje"] / maximo * 42 * mm) if maximo else 0
            barw = max(barw, 1.5)
            barra = Table([[""]], colWidths=[barw], rowHeights=[5 * mm])
            barra.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), BAR_COL.get(p["nivel"], TEXTO3)),
                ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]))
            datos.append([
                Paragraph(f'{esc(p["nom"])}<br/><font color="#9296A1" size="7">{esc(p["cod"])}</font>', S["cell"]),
                Paragraph(str(p["n_ordenes"]), S["cellc"]),
                barra,
                Paragraph(f'<b><font color="{hex_pct(p["porcentaje"])}">{p["porcentaje"]}%</font></b>', S["cellr"]),
            ])
        t_rank = Table(datos, colWidths=[70 * mm, 24 * mm, 50 * mm, 30 * mm], repeatRows=1)
        t_rank.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), PRIMARIO_SUAVE),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, BORDE),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (2, 1), (2, -1), "LEFT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        flow.append(t_rank)
        flow.append(Spacer(1, 3 * mm))
        flow.append(Paragraph(
            '<font color="#0E9F6E">■</font> Aceptable (&lt;10%)&nbsp;&nbsp;'
            '<font color="#E8A317">■</font> Atención (10–15%)&nbsp;&nbsp;'
            '<font color="#F07A1E">■</font> Alto (&gt;15%)', S["ksub"]))
    else:
        flow.append(Paragraph("Sin productos con desperdicio calculable.", S["sub"]))

    # --- 4. Tendencia por producto (dirección + % actual) ---
    flow.append(Paragraph("Tendencia por producto", S["h2"]))
    if productos:
        DIR = {"baja": ("↓ Baja", "#0E9F6E"), "sube": ("↑ Sube", "#D9631A"),
               "estable": ("Estable", "#9296A1")}
        datos = [[Paragraph("PRODUCTO", S["th"]), Paragraph("% ACTUAL", S["thr"]),
                  Paragraph("DIRECCIÓN", S["thr"])]]
        for p in productos:
            dtipo = p["direccion"]["tipo"]
            if dtipo in DIR:
                dtxt, dcol = DIR[dtipo]
            else:
                dtxt, dcol = esc(p["direccion"]["texto"]), "#9296A1"
            datos.append([
                Paragraph(f'{esc(p["nom"])}<br/><font color="#9296A1" size="7">{esc(p["cod"])} · {p["n_ordenes"]} orden(es)</font>', S["cell"]),
                Paragraph(f'<b><font color="{hex_pct(p["porcentaje"])}">{p["porcentaje"]}%</font></b>', S["cellr"]),
                Paragraph(f'<font color="{dcol}">{dtxt}</font>', S["cellr"]),
            ])
        t_tend = Table(datos, colWidths=[104 * mm, 30 * mm, 40 * mm], repeatRows=1)
        t_tend.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), PRIMARIO_SUAVE),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, BORDE),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        flow.append(t_tend)
        flow.append(Spacer(1, 2 * mm))
        flow.append(Paragraph(
            "Baja = el desperdicio mejora · Sube = empeora. "
            "La dirección solo se calcula con 3+ órdenes.", S["ksub"]))
    else:
        flow.append(Paragraph("Sin productos con desperdicio calculable.", S["sub"]))

    # --- 5. Detalle de órdenes (tabla paginada) ---
    flow.append(Paragraph("Detalle de órdenes", S["h2"]))
    datos = [[Paragraph("OP", S["th"]), Paragraph("CÓDIGO", S["th"]), Paragraph("NOMBRE", S["th"]),
              Paragraph("FECHA", S["th"]), Paragraph("CONSUMO", S["thr"]),
              Paragraph("DESPERD.", S["thr"]), Paragraph("%", S["thr"])]]
    for orden in ordenes:
        cab = orden.get("cabecera") or {}
        d = orden.get("desperdicio") or {}
        pct = d.get("porcentaje")
        if pct is not None:
            pct_par = Paragraph(f'<b><font color="{hex_pct(pct)}">{pct}%</font></b>', S["cellr"])
        else:
            pct_par = Paragraph(f'<font color="#9296A1" size="7">{esc(d.get("alerta") or "—")}</font>', S["cellr"])
        # Farmacéutico (Kardex): la unidad puede NO ser kg (p. ej. UN), se
        # aclara junto al número. Las demás reglas siguen mostrando el número
        # sin sufijo, como antes (siempre son kg).
        sufijo_unidad = f" {d['unidad']}" if d.get("metodo") == "kardex" and d.get("unidad") else ""

        def fmt_con_unidad(x):
            txt = fmt_num(x)
            return txt + sufijo_unidad if (txt != "—" and sufijo_unidad) else txt

        datos.append([
            Paragraph(esc(orden.get("op")), S["cell"]),
            Paragraph(esc(cab.get("COD")), S["cell"]),
            Paragraph(esc(cab.get("NOM")), S["cell"]),
            Paragraph(fmt_fecha(cab.get("FECHA_I")), S["cell"]),
            Paragraph(esc(fmt_con_unidad(d.get("suma_cant1"))), S["cellr"]),
            Paragraph(esc(fmt_con_unidad(d.get("desperdicio_kg"))), S["cellr"]),
            pct_par,
        ])
    t_det = LongTable(datos, colWidths=[16 * mm, 24 * mm, 54 * mm, 22 * mm, 24 * mm, 18 * mm, 16 * mm], repeatRows=1)
    t_det.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARIO_SUAVE),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, FONDO]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, BORDE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    flow.append(t_det)

    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=24 * mm, bottomMargin=20 * mm,
                            title="Reporte de desperdicio", author="PLASTITEC")
    doc.build(flow, canvasmaker=_CanvasReporte)
    buf.seek(0)
    return buf


@app.route("/ordenes-produccion/reporte-pdf", methods=["POST"])
@login_required
def ordenes_produccion_reporte_pdf():
    """
    Regenera los datos con el MISMO filtro que la consulta (reutilizando las
    funciones de consulta y agregación) y devuelve el reporte en PDF.
    """
    try:
        ordenes = _consultar_ordenes(request.form)
    except ValueError as exc:
        return f"Filtro inválido: {exc}", 400
    except Exception as exc:
        return f"Error al consultar la base de datos: {exc}", 500

    analisis = _analizar_ordenes(ordenes)
    resumen = _resumen_ordenes(ordenes, analisis)
    filtro = _extraer_filtro(request.form)

    try:
        pdf = _generar_pdf(ordenes, analisis, resumen, filtro)
    except ImportError:
        return ("La generación de PDF requiere la librería 'reportlab'. "
                "Instálala con: pip install reportlab==5.0.0"), 500

    nombre = f"reporte_desperdicio_{datetime.now():%Y%m%d_%H%M}.pdf"
    return send_file(pdf, as_attachment=True, download_name=nombre, mimetype="application/pdf")


# =============================================================================
# DIAGNÓSTICO DE SOLO LECTURA (temporal) — impacto del 0% real + insumo para
# la futura regla producto→consume.
#
# NADA de esto toca _calcular_desperdicio, las reglas por prefijo, el motor JS
# ni el export: reutiliza tal cual el resultado de _consultar_ordenes (la
# MISMA función que usa /ordenes-produccion/consultar) y solo lo reclasifica
# para el reporte. No persiste nada, no cambia ninguna respuesta existente.
# =============================================================================

def _diagnostico_bucket_nota(cab, desp):
    """
    Clasifica una orden de la regla por NOTA que hoy queda "sin cálculo" en
    uno de los 3 cubos del Bloque 1 (ver PROMPT de diagnóstico):
      'a' -> consumo real > 0 y NOTA vacía/ausente: candidata a "0% real".
      'b' -> NOTA con contenido pero NO parseable por los patrones actuales
             (formato desconocido; es responsabilidad nuestra, no es 0%).
      'c' -> sin consumo (op1 vacío o consumo=0): hueco de dato.
    Solo lectura: no reevalúa el parseo, se apoya en lo que YA calculó
    _calcular_desperdicio (desp["suma_cant1"] ya viene seteado siempre, tenga
    o no NOTA parseable).
    """
    nota_cruda = cab.get("NOTA")
    nota_vacia = nota_cruda is None or not str(nota_cruda).strip()
    consumo = desp.get("suma_cant1")
    consumo_val = float(consumo) if consumo is not None else 0.0
    if nota_vacia:
        return "a" if consumo_val > 0 else "c"
    return "b"


def _diagnostico_2a01_cant(cursor, ops):
    """
    SOLO para el Bloque 4 del diagnóstico (2A02): trae CANT (no solo CANT1,
    que es lo único que usa el cálculo real vía _sumar_cant1_patron) de las
    filas de mezcla 2A01% para las órdenes 2A02 dadas, para poder comparar
    Σ(2A01 CANT) contra CANTE (ver 4.4). Solo lectura, parametrizada (marcador
    por cada OP, EN LOTES vía _fetch_por_ops_en_lotes -- ver CHUNK_SIZE_IN);
    el patrón '2A01%' va fijo en el SQL (no es entrada de usuario). No la usa
    el cálculo real ni cambia ningún resultado existente.
    Devuelve {OP: [filas]}.
    """
    filas = _fetch_por_ops_en_lotes(
        cursor, ops,
        lambda marcadores: (
            f"SELECT OP, COD, CANT, CANT1 FROM op1 "
            f"WHERE OP IN ({marcadores}) AND COD LIKE '2A01%'"
        ),
    )
    por_op = {}
    for f in filas:
        por_op.setdefault(f["OP"], []).append(f)
    return por_op


def _generar_diagnostico(ordenes, filtro, detalle_2a01_cant=None):
    """
    Arma el reporte de texto de los bloques a partir de `ordenes`, el
    resultado YA calculado por _consultar_ordenes (mismas reglas, mismo
    desperdicio por orden que ve la vista real). Reporte puramente
    informativo — nadie más debe consumir este texto para calcular nada.

    `detalle_2a01_cant` (opcional): {OP: [filas 2A01 con CANT]} de
    _diagnostico_2a01_cant, solo para el Bloque 4 (2A02). Si no se provee, el
    4.4 simplemente reporta 0 casos en vez de fallar.
    """
    detalle_2a01_cant = detalle_2a01_cant or {}
    lineas = []

    def out(s=""):
        lineas.append(s)

    out("=" * 78)
    out("DIAGNÓSTICO DE SOLO LECTURA — no altera ningún cálculo real")
    out("=" * 78)
    if filtro:
        if filtro.get("modo") == "orden":
            out(f"Filtro: órdenes (OP) = {filtro.get('ordenes')}")
        else:
            out(f"Filtro: producto {filtro.get('cod')} · {filtro.get('fecha_desde')} a {filtro.get('fecha_hasta')}")
    out(f"Total de órdenes en el resultado: {len(ordenes)}")
    out()

    # --- BLOQUE 1: clasificación de las "sin cálculo" ----------------------
    out("-" * 78)
    out("BLOQUE 1 — Clasificación de las órdenes 'sin cálculo'")
    out("-" * 78)
    cubo_a, cubo_b, cubo_c = [], [], []
    otras_sin_calculo = []  # 2A02 / kardex: no usan NOTA, no aplican a/b/c
    for orden in ordenes:
        d = orden.get("desperdicio") or {}
        if d.get("porcentaje") is not None:
            continue
        cab = orden.get("cabecera") or {}
        metodo = d.get("metodo")
        if metodo == "nota":
            cubo = _diagnostico_bucket_nota(cab, d)
            (cubo_a if cubo == "a" else cubo_b if cubo == "b" else cubo_c).append(orden)
        else:
            otras_sin_calculo.append(orden)

    total_sin = len(cubo_a) + len(cubo_b) + len(cubo_c) + len(otras_sin_calculo)
    out(f"Total 'sin cálculo': {total_sin}")
    out(f"  (a) Consumo>0 y sin NOTA -> candidatas a 0% real : {len(cubo_a)}")
    out(f"  (b) NOTA presente pero NO parseable (formato desconocido) : {len(cubo_b)}")
    out(f"  (c) Sin consumo (hueco de dato) : {len(cubo_c)}")
    if otras_sin_calculo:
        out(f"  Otras reglas (2A02/kardex, no usan NOTA) : {len(otras_sin_calculo)}")
        por_alerta = {}
        for orden in otras_sin_calculo:
            d = orden["desperdicio"]
            clave = f"{d.get('metodo')}: {d.get('alerta')}"
            por_alerta.setdefault(clave, []).append(orden["op"])
        for clave, ops in por_alerta.items():
            extra = " ..." if len(ops) > 10 else ""
            out(f"    - {clave} ({len(ops)} orden(es)): OP {ops[:10]}{extra}")

    if cubo_b:
        out()
        out("Ejemplos del cubo (b) — NOTA cruda no parseable (hasta 15):")
        for orden in cubo_b[:15]:
            cab = orden.get("cabecera") or {}
            out(f"  OP {orden['op']!s:>8}  COD {cab.get('COD')!s:<14}  NOTA={cab.get('NOTA')!r}")
    out()

    # --- BLOQUE 2: impacto en el ponderado (actual vs. con 0% real) --------
    out("-" * 78)
    out("BLOQUE 2 — Impacto en el % ponderado (ACTUAL vs. CON 0% REAL)")
    out("-" * 78)
    out("CON 0% REAL solo agrega las órdenes del cubo (a): numerador 0, "
        "denominador = su consumo real ya calculado (suma_cant1). Los cubos "
        "(b) y (c) NO se tocan (dato malo o inexistente, no un 0% real).")
    out()

    por_producto = {}

    def _grupo(cod, nom):
        g = por_producto.get(cod)
        if g is None:
            g = por_producto[cod] = {
                "nom": nom, "num_a": 0.0, "den_a": 0.0,
                "num_b": 0.0, "den_b": 0.0, "n_add": 0,
            }
        return g

    num_actual = den_actual = 0.0
    num_nuevo = den_nuevo = 0.0
    for orden in ordenes:
        d = orden.get("desperdicio") or {}
        cab = orden.get("cabecera") or {}
        cod = str(cab.get("COD") or "—").strip()
        g = _grupo(cod, cab.get("NOM"))
        num, den = d.get("num_ponderado"), d.get("den_ponderado")
        if num is not None and den is not None and float(den) > 0:
            num_actual += float(num); den_actual += float(den)
            num_nuevo += float(num); den_nuevo += float(den)
            g["num_a"] += float(num); g["den_a"] += float(den)
            g["num_b"] += float(num); g["den_b"] += float(den)

    for orden in cubo_a:
        d = orden.get("desperdicio") or {}
        cab = orden.get("cabecera") or {}
        cod = str(cab.get("COD") or "—").strip()
        g = _grupo(cod, cab.get("NOM"))
        consumo = float(d.get("suma_cant1") or 0.0)
        den_nuevo += consumo
        g["den_b"] += consumo
        g["n_add"] += 1

    pct_actual = round(num_actual / den_actual * 100, 2) if den_actual > 0 else None
    pct_nuevo = round(num_nuevo / den_nuevo * 100, 2) if den_nuevo > 0 else None
    delta_global = (round(pct_nuevo - pct_actual, 2)
                    if (pct_actual is not None and pct_nuevo is not None) else None)
    out(f"GLOBAL   actual={pct_actual}%   con_0%_real={pct_nuevo}%   "
        f"Δ={delta_global}   (+{len(cubo_a)} orden(es) en 0%)")
    out()
    out(f"{'Producto':<16}{'%actual':>10}{'%con_0%':>10}{'Δ':>8}{'+ órdenes 0%':>14}")
    for cod, g in sorted(por_producto.items(), key=lambda kv: -kv[1]["n_add"]):
        pa = round(g["num_a"] / g["den_a"] * 100, 2) if g["den_a"] > 0 else None
        pb = round(g["num_b"] / g["den_b"] * 100, 2) if g["den_b"] > 0 else None
        delta = round(pb - pa, 2) if (pa is not None and pb is not None) else None
        out(f"{cod:<16}{(str(pa) + '%') if pa is not None else '—':>10}"
            f"{(str(pb) + '%') if pb is not None else '—':>10}"
            f"{delta if delta is not None else '—':>8}{g['n_add']:>14}")
    out()

    # --- BLOQUE 3: qué consume realmente cada producto ---------------------
    out("-" * 78)
    out("BLOQUE 3 — Qué consume realmente cada producto (insumo para la regla")
    out("           producto→consume; esto NO es la regla, es solo evidencia)")
    out("-" * 78)
    consumo_por_prefijo = {}
    for orden in ordenes:
        cab = orden.get("cabecera") or {}
        d = orden.get("desperdicio") or {}
        cod_prod = str(cab.get("COD") or "").strip()
        prefijo_prod = cod_prod[:4] if cod_prod else "—"
        filas = orden.get("detalle") or []
        fuente = "op1"
        if not filas and d.get("metodo") == "kardex":
            filas = orden.get("detalle_kardex") or []
            fuente = "kardex (solo filas DES X — ver nota abajo)"
        grupo = consumo_por_prefijo.setdefault(prefijo_prod, {"fuente": fuente, "prefijos": {}})
        for fila in filas:
            cod_consumido = str(fila.get("COD") or "").strip()
            if not cod_consumido:
                continue
            pref_consumido = cod_consumido[:4]
            info = grupo["prefijos"].setdefault(pref_consumido, {"n": 0, "ejemplos": set()})
            info["n"] += 1
            if len(info["ejemplos"]) < 5:
                info["ejemplos"].add(cod_consumido)

    for prefijo_prod, grupo in sorted(consumo_por_prefijo.items()):
        out(f"Producto {prefijo_prod} (detalle vía {grupo['fuente']}):")
        if not grupo["prefijos"]:
            out("    (sin filas de detalle observadas en esta muestra)")
            continue
        for pref_cons, info in sorted(grupo["prefijos"].items(), key=lambda kv: -kv[1]["n"]):
            out(f"    consume {pref_cons}%  ({info['n']} fila(s))  ejemplos: {sorted(info['ejemplos'])}")
    out()
    out("NOTA sobre farma (Kardex): el detalle disponible son las filas 'DES X' "
        "(desperdicio), no un consumo de insumos tipo BOM como en extrusión. El "
        "COD de esas filas no es directamente comparable al 'producto→consume' "
        "de op1 — se reporta igual como evidencia cruda, pero hace falta "
        "criterio de negocio adicional antes de usarlo para diseñar la regla.")
    out()

    # --- BLOQUE 4: diagnóstico CANT1=0 / CANT>0 (candidatas a fallback) ----
    # Puramente informativo: NO cambia _calcular_desperdicio, ninguna regla,
    # el ponderado ni la clasificación de las 4 categorías. Instrumenta el
    # caso "CANT1=0 pero CANT>0" para decidir, en un paso futuro aparte, si
    # conviene un fallback de consumo y si debe ser por fila o por orden.
    out("-" * 78)
    out("BLOQUE 4 — Diagnóstico CANT1=0 / CANT>0 (candidatas a fallback de consumo)")
    out("-" * 78)

    # 4.1 — caracterización de filas de detalle (filtro general 2A0%/2A62%,
    # ya traído en orden["detalle"] por _consultar_ordenes para TODAS las
    # órdenes del resultado, sean de la regla que sean).
    n_normal = n_candidatas = n_ambos_cero = 0
    candidatas_4_1 = []
    for orden in ordenes:
        for fila in orden.get("detalle") or []:
            cant1 = fila.get("CANT1")
            cant = fila.get("CANT")
            cant1_val = float(cant1) if cant1 is not None else 0.0
            cant_val = float(cant) if cant is not None else 0.0
            if cant1_val > 0:
                n_normal += 1
            elif cant_val > 0:
                n_candidatas += 1
                candidatas_4_1.append((orden["op"], fila.get("COD"), cant1, cant))
            else:
                n_ambos_cero += 1
    out("4.1 — Filas de detalle op1 (filtro consumo general 2A0%/2A62%):")
    out(f"  CANT1 > 0 (normal): {n_normal}")
    out(f"  CANT1 = 0/NULL y CANT > 0 (candidatas a fallback): {n_candidatas}")
    out(f"  Ambos 0/NULL: {n_ambos_cero}")
    if candidatas_4_1:
        out("  Detalle de candidatas (hasta 20):")
        for op, cod, cant1, cant in candidatas_4_1[:20]:
            out(f"    OP {op!s:>8}  COD {cod!s:<14}  CANT1={cant1!r}  CANT={cant!r}")
        if len(candidatas_4_1) > 20:
            out(f"    ... ({len(candidatas_4_1) - 20} más)")
    out()

    # 4.2 — órdenes de regla GENERAL (nota) "sin cálculo" SOLO por
    # Σ CANT1 = 0 con Σ CANT > 0. Clasificación de la nota (parsea / vacía /
    # caso (e)) reutiliza las MISMAS funciones que _calcular_desperdicio, sin
    # reevaluar ni cambiar el resultado real de la orden.
    ops_4_2 = []
    n_darian_real = n_darian_0 = n_seguirian_sin = 0
    for orden in ordenes:
        d = orden.get("desperdicio") or {}
        if d.get("metodo") != "nota" or d.get("porcentaje") is not None:
            continue
        suma_cant1 = float(d.get("suma_cant1") or 0.0)
        if suma_cant1 > 0:
            continue
        suma_cant = sum(
            float(f.get("CANT")) for f in (orden.get("detalle") or [])
            if f.get("CANT") is not None
        )
        if suma_cant <= 0:
            continue  # sigue siendo hueco de dato real (cubo c), no aplica
        cab = orden.get("cabecera") or {}
        nota = cab.get("NOTA")
        nota_vacia = nota is None or not str(nota).strip()
        if nota_vacia:
            clasif = "0% real (nota vacía)"
            n_darian_0 += 1
        elif _nota_valor_es_dimension(nota):
            clasif = "0% real (dimensión pegada)"
            n_darian_0 += 1
        else:
            valor = _parse_desperdicio_nota(nota)
            if valor is not None:
                clasif = f"% real = {round(float(valor) / suma_cant * 100, 2)}%"
                n_darian_real += 1
            elif _nota_tiene_token_desperdicio(nota):
                clasif = "seguiría SIN CÁLCULO (caso e, formato no reconocido)"
                n_seguirian_sin += 1
            else:
                clasif = "0% real (texto sin token DES/DS)"
                n_darian_0 += 1
        ops_4_2.append((orden["op"], cab.get("COD"), d.get("suma_cant1"), suma_cant, nota, clasif))

    out("4.2 — Órdenes de REGLA GENERAL 'sin cálculo' SOLO porque Σ CANT1 = 0 (Σ CANT > 0):")
    out(f"  Total: {len(ops_4_2)} orden(es) pasarían a tener cálculo si se usara Σ CANT como fallback")
    out(f"    -> con % real (nota parsea): {n_darian_real}")
    out(f"    -> con 0% real (nota vacía/sin token): {n_darian_0}")
    out(f"    -> seguirían sin cálculo (caso e): {n_seguirian_sin}")
    if ops_4_2:
        out("  Detalle (hasta 20):")
        for op, cod, sc1, sc, nota, clasif in ops_4_2[:20]:
            out(f"    OP {op!s:>8}  COD {cod!s:<14}  ΣCANT1={sc1!r}  ΣCANT={sc!r}  NOTA={nota!r}  -> {clasif}")
        if len(ops_4_2) > 20:
            out(f"    ... ({len(ops_4_2) - 20} más)")
    out()

    # 4.3 — órdenes MIXTAS: misma orden con filas normales (CANT1>0) Y filas
    # candidatas (CANT1=0/CANT>0). Si existen, el fallback (si se implementa
    # más adelante) tendría que ser POR FILA, no por orden completa.
    mixtas = []
    for orden in ordenes:
        tiene_normal = tiene_candidata = False
        for fila in orden.get("detalle") or []:
            cant1 = fila.get("CANT1")
            cant = fila.get("CANT")
            cant1_val = float(cant1) if cant1 is not None else 0.0
            cant_val = float(cant) if cant is not None else 0.0
            if cant1_val > 0:
                tiene_normal = True
            elif cant_val > 0:
                tiene_candidata = True
        if tiene_normal and tiene_candidata:
            cab = orden.get("cabecera") or {}
            mixtas.append((orden["op"], cab.get("COD")))
    out("4.3 — Órdenes MIXTAS (misma orden con filas normales y filas candidatas):")
    out(f"  Total: {len(mixtas)} orden(es) mixtas")
    if mixtas:
        out("  (el fallback, de implementarse, debería ser POR FILA, no por orden)")
        for op, cod in mixtas[:20]:
            out(f"    OP {op!s:>8}  COD {cod!s:<14}")
        if len(mixtas) > 20:
            out(f"    ... ({len(mixtas) - 20} más)")
    out()

    # 4.4 — 2A02: señal de 0% falso. Σ(2A01 CANT1)=0 pero Σ(2A01 CANT)>0.
    # `detalle_2a01_cant` viene de una consulta APARTE (_diagnostico_2a01_cant,
    # solo para este bloque) porque el cálculo real de 2A02 solo trae CANT1.
    casos_4_4 = []
    n_exactos = 0
    for orden in ordenes:
        d = orden.get("desperdicio") or {}
        if d.get("metodo") != "diferencia":
            continue
        suma_cant1_2a01 = float(d.get("suma_cant1") or 0.0)
        if suma_cant1_2a01 > 0:
            continue
        filas_2a01 = detalle_2a01_cant.get(orden["op"], [])
        suma_cant_2a01 = sum(
            float(f.get("CANT")) for f in filas_2a01 if f.get("CANT") is not None
        )
        if suma_cant_2a01 <= 0:
            continue
        cante = d.get("entregado")
        cante_val = float(cante) if cante is not None else 0.0
        exacto = cante_val > 0 and abs(suma_cant_2a01 - cante_val) < 0.01
        if exacto:
            n_exactos += 1
        casos_4_4.append((orden["op"], cante, suma_cant_2a01, exacto))

    out("4.4 — 2A02: señal de 0% falso (Σ(2A01 CANT1)=0 pero Σ(2A01 CANT)>0):")
    out(f"  Total: {len(casos_4_4)} orden(es) 2A02 en esta condición")
    if casos_4_4:
        for op, cante, suma_cant, exacto in casos_4_4:
            marca = "== CANTE (EXACTO)" if exacto else "≠ CANTE"
            out(f"    OP {op!s:>8}  CANTE={cante!r}  Σ(2A01 CANT)={suma_cant}  {marca}")
        out(f"  -> {n_exactos}/{len(casos_4_4)} orden(es) tienen Σ(2A01 CANT) == CANTE")
        if n_exactos >= len(casos_4_4) * 0.8:
            out("  CONCLUSIÓN: CANT ≈ CANTE en casi todas estas órdenes -> CANT NO sirve")
            out("  como consumo real de mezcla (solo repetiría lo entregado); 2A02 debe")
            out("  seguir sin cálculo en estos casos, NO aplicar fallback aquí.")
    out("=" * 78)

    return "\n".join(lineas)


@app.route("/diagnostico", methods=["GET"])
@admin_required
def diagnostico():
    """
    Diagnóstico de SOLO LECTURA (temporal, sin persistencia): reutiliza el
    MISMO filtro y la MISMA _consultar_ordenes que /ordenes-produccion, y solo
    reclasifica el resultado ya calculado para un reporte en texto plano — no
    toca _calcular_desperdicio, ninguna regla, el motor JS ni el export.

    Uso (repetir una vez por prefijo para muestrear varios productos):
      /diagnostico?cod=2A03&fecha_desde=2026-07-01&fecha_hasta=2026-07-30
      /diagnostico?modo=orden&ordenes[]=436615
    """
    if not request.args:
        return (
            "Uso: /diagnostico?cod=2A03&fecha_desde=YYYY-MM-DD&fecha_hasta=YYYY-MM-DD\n"
            "(o /diagnostico?modo=orden&ordenes[]=NNNNNN). Mismo filtro que "
            "/ordenes-produccion/consultar — solo lectura, no cambia nada."
        ), 200, {"Content-Type": "text/plain; charset=utf-8"}
    try:
        # excluir_productos=False: ÚNICA excepción a la exclusión de "PP
        # FILM" (2A10, ver _es_pp_film_2a10) — el diagnóstico debe seguir
        # mostrándolas, para trazabilidad de qué se excluye en las demás
        # vistas y por qué.
        ordenes = _consultar_ordenes(request.args, excluir_productos=False)
    except ValueError as exc:
        return f"Filtro inválido: {exc}", 400
    except Exception as exc:
        return f"Error al consultar la base de datos: {exc}", 500

    # Bloque 4.4 (2A02) necesita CANT (no solo CANT1) de las filas 2A01% —
    # una consulta APARTE, de solo lectura, exclusiva de diagnóstico (el
    # cálculo real de 2A02 nunca trae CANT, ver _sumar_cant1_patron). Si
    # falla, el reporte igual se genera (4.4 sale en 0), no debe tumbar
    # /diagnostico.
    detalle_2a01_cant = {}
    ops_2a02 = [o["op"] for o in ordenes if (o.get("desperdicio") or {}).get("metodo") == "diferencia"]
    if ops_2a02:
        conn = None
        try:
            conn = get_connection()
            cursor = conn.cursor()
            detalle_2a01_cant = _diagnostico_2a01_cant(cursor, ops_2a02)
            cursor.close()
        except Exception:
            detalle_2a01_cant = {}
        finally:
            if conn is not None:
                conn.close()

    filtro = _extraer_filtro(request.args)
    reporte = _generar_diagnostico(ordenes, filtro, detalle_2a01_cant)
    return Response(reporte, mimetype="text/plain; charset=utf-8")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
