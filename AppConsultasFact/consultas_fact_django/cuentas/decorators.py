"""
Decoradores de acceso -- FASE 5. Puerto literal de login_required/
admin_required (app.py, Flask), sobre request.user (Django Auth) en vez de
session.get("usuario")/session.get("rol").
"""
from functools import wraps

from django.shortcuts import redirect, render

from .models import Usuario


def login_required(view):
    """Exige sesion activa. Si el usuario debe cambiar su contraseña, lo
    fuerza a /cambiar-password antes de acceder a la vista."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("login")
        if getattr(request.user, "debe_cambiar", False):
            return redirect("cambiar_password")
        return view(request, *args, **kwargs)

    return wrapper


def admin_required(view):
    """Como login_required, pero además exige rol admin (403 si no lo es)."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("login")
        if getattr(request.user, "debe_cambiar", False):
            return redirect("cambiar_password")
        if request.user.rol != Usuario.ROL_ADMIN:
            return render(request, "403.html", status=403)
        return view(request, *args, **kwargs)

    return wrapper
