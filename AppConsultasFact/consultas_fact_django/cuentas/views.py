"""
Autenticacion, cambio de contraseña obligatorio y gestion de usuarios --
FASE 5. Puerto de app.py (Flask): login/logout/cambiar_password,
admin_usuarios(_crear/_eliminar). MISMAS plantillas (login.html,
cambiar_password.html, admin_usuarios.html).

Diferencia deliberada con Flask: aqui se usa Django Auth de verdad
(authenticate/login/logout sobre el modelo Usuario, Postgres) en vez de
usuarios.json -- ver PENDIENTES.md, "Fase 5: Django pasa a ser su propio
sistema de verdad para usuarios/clientes/usos" (riesgo de divergencia con
Flask durante la convivencia, Fase 6).

request.session['usuario'/'rol'/'debe_cambiar'] (hallazgo de la sesion de
correccion de CSRF, ver PENDIENTES.md): las plantillas (base.html,
index.html, cambiar_password.html, admin_usuarios.html) leen `session.usuario`/
`session.rol`/`session.debe_cambiar` -- claves de un dict que Flask poblaba
a mano en su propia sesion. Django Auth (authenticate/auth_login) NO puebla
esas claves por si solo -- solo guarda su propio estado interno
(_auth_user_id, etc.) en request.session. Sin este paso, el login quedaba
"autenticado" de verdad (request.user.is_authenticated=True, @login_required
funcionaba) pero la UI se veia rota: nombre de usuario vacio, menu admin
nunca visible aunque el usuario fuera admin. auth_logout() limpia estas
claves solo (llama session.flush()), no hace falta limpiarlas aparte.
"""
from django.contrib.auth import authenticate, login as auth_login, logout as auth_logout
from django.contrib.auth import update_session_auth_hash
from django.shortcuts import redirect, render

from .decorators import admin_required
from .models import Usuario

LONGITUD_MIN_PASSWORD = 6
ROLES_VALIDOS = (Usuario.ROL_ADMIN, Usuario.ROL_CONSULTA)


def login_view(request):
    """Formulario de acceso. Valida contra Usuario (Postgres, Django Auth)."""
    if request.method == "POST":
        usuario = (request.POST.get("usuario") or "").strip()
        password = request.POST.get("password") or ""
        user = authenticate(request, username=usuario, password=password)

        if user is not None:
            auth_login(request, user)
            request.session["usuario"] = user.username
            request.session["rol"] = user.rol
            request.session["debe_cambiar"] = user.debe_cambiar
            if user.debe_cambiar:
                return redirect("cambiar_password")
            return redirect("index")

        return render(request, "login.html", {"error": "Usuario o contraseña incorrectos."}, status=401)

    if request.user.is_authenticated:
        return redirect("index")
    return render(request, "login.html", {"error": None})


def logout_view(request):
    """Cierra la sesión."""
    auth_logout(request)
    return redirect("login")


def cambiar_password_view(request):
    """
    Cambio de contraseña. Accesible para cualquier usuario logueado (no se
    bloquea por debe_cambiar, ya que es justamente donde se resuelve).
    """
    if not request.user.is_authenticated:
        return redirect("login")

    if request.method == "POST":
        nueva = request.POST.get("password") or ""
        confirmar = request.POST.get("confirmar") or ""

        error = None
        if not nueva:
            error = "La contraseña no puede estar vacía."
        elif len(nueva) < LONGITUD_MIN_PASSWORD:
            error = f"La contraseña debe tener al menos {LONGITUD_MIN_PASSWORD} caracteres."
        elif nueva != confirmar:
            error = "Las contraseñas no coinciden."

        if error:
            return render(request, "cambiar_password.html", {"error": error}, status=400)

        request.user.set_password(nueva)
        request.user.debe_cambiar = False
        request.user.save()
        request.session["debe_cambiar"] = False
        # Cambiar la contraseña invalida el hash de sesion de Django por
        # diseño (proteccion anti-secuestro) -- sin esto, el usuario queda
        # deslogueado en la siguiente request. Flask no tiene este concepto
        # (su sesion no depende del hash de password), por eso este paso no
        # tiene equivalente en app.py.
        update_session_auth_hash(request, request.user)

        return redirect("index")

    return render(request, "cambiar_password.html", {"error": None})


def _render_admin(request, error=None, mensaje=None, status=200):
    """Renderiza la vista de gestión de usuarios con la lista actualizada."""
    lista = [
        {"nombre": u.username, "rol": u.rol}
        for u in Usuario.objects.order_by("username")
    ]
    return render(request, "admin_usuarios.html",
                  {"usuarios": lista, "error": error, "mensaje": mensaje}, status=status)


@admin_required
def admin_usuarios(request):
    """Lista usuarios (sin exponer hashes) y ofrece crear/eliminar."""
    return _render_admin(request)


@admin_required
def admin_usuarios_crear(request):
    """Crea un usuario nuevo con debe_cambiar=True."""
    nombre = (request.POST.get("nombre") or "").strip()
    password = request.POST.get("password") or ""
    rol = (request.POST.get("rol") or "").strip().lower()

    error = None
    if not nombre:
        error = "El nombre de usuario es obligatorio."
    elif len(password) < LONGITUD_MIN_PASSWORD:
        error = f"La contraseña inicial debe tener al menos {LONGITUD_MIN_PASSWORD} caracteres."
    elif rol not in ROLES_VALIDOS:
        error = f"Rol inválido. Use: {', '.join(ROLES_VALIDOS)}."
    elif Usuario.objects.filter(username=nombre).exists():
        error = f"El usuario '{nombre}' ya existe."

    if error:
        return _render_admin(request, error=error, status=400)

    Usuario.objects.create_user(username=nombre, password=password, rol=rol, debe_cambiar=True)
    return _render_admin(request, mensaje=f"Usuario '{nombre}' creado. Deberá cambiar su contraseña al ingresar.")


@admin_required
def admin_usuarios_eliminar(request):
    """Elimina un usuario. No permite que el admin se elimine a sí mismo."""
    nombre = (request.POST.get("nombre") or "").strip()

    if nombre == request.user.username:
        return _render_admin(request, error="No puedes eliminar tu propio usuario.", status=400)

    try:
        usuario = Usuario.objects.get(username=nombre)
    except Usuario.DoesNotExist:
        return _render_admin(request, error=f"El usuario '{nombre}' no existe.", status=400)

    usuario.delete()
    return _render_admin(request, mensaje=f"Usuario '{nombre}' eliminado.")
