"""
Entorno Jinja2 compartido por Flask y Django -- permite que Django renderice
las MISMAS plantillas (templates/, raiz del repo) SIN modificarlas, en vez
de reescribir ~85KB de HTML/JS a mano (riesgo real de divergencia visual,
que el plan de migracion trata como no negociable: "el usuario final no
debe notar diferencia visual ni de comportamiento"). Un backend Jinja2 es
una opcion oficialmente soportada por Django (django.template.backends.
jinja2.Jinja2), no un hack -- ver settings.py, TEMPLATES.

Shims necesarios porque las plantillas se escribieron para el entorno
Jinja2 de FLASK (que inyecta url_for/session automaticamente, distinto del
de Django):

- url_for(endpoint, **valores): traduce a la URL estatica (static()) o a
  reverse() de Django. Los endpoints que TODAVIA no existen en Django
  (login, logout, admin_usuarios/clientes/usos, health -- todos Fase 5) caen
  a "#" en vez de reventar el render -- el bloque que los usa en base.html
  solo se evalua cuando session.rol == 'admin', que hoy siempre es falso
  (sin login portado todavia), pero debe poder EVALUARSE sin excepcion.
- filtro `label`: alias legible de columna (ver ordenes/presentacion.py,
  COLUMN_LABELS -- mismo dict que COLUMN_LABELS en app.py).
- uso_de_producto(): equivalente a _uso_de_producto en app.py, pero lee de
  Postgres (productos_uso.UsoProducto) -- Postgres es la UNICA fuente para
  clientes/usos desde la sesion de "fuente unica de verdad" (ver
  PENDIENTES.md, D11/D13, RESUELTO). Reutiliza solo sufijo_codigo() de
  usos.py (funcion pura, sin I/O de archivo) para no duplicar el regex.
- csrf_input: NO es un global de este modulo -- Django.template.backends.
  jinja2.Jinja2 (el backend en si, ver django/template/backends/jinja2.py)
  ya inyecta `csrf_input`/`csrf_token` en el contexto de CADA render()
  automaticamente, en cuanto se le pasa `request` (que todas las vistas de
  este proyecto ya hacen via el shortcut django.shortcuts.render). Por eso
  las plantillas usan `{{ csrf_input }}` (variable de contexto, SIN
  parentesis) dentro de cada <form method="POST"> -- NO es una funcion para
  llamar. (Intento fallido documentado: registrar csrf_input como global de
  Environment y llamarlo `csrf_input(request)` explota con `TypeError:
  '__proxy__' object is not callable`, porque el valor de contexto ya
  inyectado por Django tapa al global con el mismo nombre.) Resuelve el
  hallazgo de CSRF (ver PENDIENTES.md, D12) -- antes de esto, ningun
  formulario llevaba token y CsrfViewMiddleware rechazaba todo POST.

`|tojson` NO necesita shim: es un filtro NATIVO de Jinja2
(jinja2.filters.do_tojson, ver jinja2/filters.py) -- Flask no lo agrega, ya
funciona igual con un Environment vainilla.

`session`/`request` en el contexto de cada plantilla: vía
OPTIONS.context_processors en settings.py (session_context de aqui abajo),
no en este modulo.
"""
from django.templatetags.static import static as django_static
from django.urls import NoReverseMatch, reverse
from jinja2 import Environment, Undefined


def url_for(endpoint, **valores):
    if endpoint == "static":
        nombre = valores.get("filename", "")
        url = django_static(nombre)
        # Cache-busting: ?v=<fecha de modificación>. Sin esto el navegador
        # sigue usando un styles.css/JS viejo tras un cambio de diseño (la
        # pantalla se ve "sin estilos" hasta forzar Ctrl+F5). Si el archivo no
        # se encuentra, se devuelve la URL tal cual.
        try:
            from django.contrib.staticfiles import finders
            ruta = finders.find(nombre)
            if isinstance(ruta, str):
                import os
                url += "?v=%d" % int(os.path.getmtime(ruta))
        except Exception:
            pass
        return url
    try:
        return reverse(endpoint, kwargs=valores or None)
    except NoReverseMatch:
        return "#"


def label_filter(col):
    from ordenes.presentacion import COLUMN_LABELS
    return COLUMN_LABELS.get(col, col)


def uso_de_producto(codigo_completo):
    # Imports diferidos: environment() corre durante el arranque de Django
    # (setup de TEMPLATES), antes de que el registro de apps este listo --
    # importar el modelo a nivel de modulo dispararia AppRegistryNotReady.
    from legado.usos import sufijo_codigo
    from productos_uso.models import UsoProducto

    sufijo = sufijo_codigo(codigo_completo)
    registro = UsoProducto.objects.filter(codigo=sufijo).first() if sufijo else None
    if registro is None:
        return {"uso": "Sin uso definido", "detalle": None}
    return {"uso": registro.uso, "detalle": registro.detalle}


def environment(**options):
    # Django, en DEBUG=True, por defecto usa jinja2.DebugUndefined (imprime
    # "{{ no such element: ... }}" en vez de vacio) para ayudar a detectar
    # variables sin definir -- pero eso es distinto de como Flask renderiza
    # `session.usuario` cuando la sesion todavia no tiene login real (Fase
    # 5): Flask/Jinja2 vainilla usa Undefined, que imprime "" (vacio). Se
    # fuerza aqui para que el render sea identico a Flask tambien en dev,
    # no solo en produccion (donde DEBUG=False ya usaria Undefined normal).
    options["undefined"] = Undefined
    env = Environment(**options)
    env.globals.update({
        "url_for": url_for,
        "uso_de_producto": uso_de_producto,
    })
    env.filters["label"] = label_filter
    return env


def session_context(request):
    """Context processor del backend Jinja2: expone `session` como
    request.session (dict-like), igual que Flask lo inyecta automaticamente
    en su propio entorno Jinja2."""
    return {"session": request.session}
