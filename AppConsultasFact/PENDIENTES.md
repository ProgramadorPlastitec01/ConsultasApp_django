# Pendientes y hallazgos — Migración Flask → Django

> Bitácora viva de la migración (ver `PLAN_MIGRACION_DJANGO.md` para las fases,
> `CLAUDE.md` para las reglas de negocio vigentes). Se actualiza en cada fase
> con lo que se encuentra en el camino: discrepancias entre documentación y
> código, decisiones tomadas por defecto, bloqueos y su resolución. No es un
> plan — es un registro de lo que ya se sabe para no perderlo entre sesiones.

---

## Hallazgos (discrepancias documentación vs. código)

### H1 — Escala de color del % de desperdicio, ya corregida en CLAUDE.md
**Estado:** Resuelto — CLAUDE.md ya se actualizó (0-5% verde / 5-10% ámbar / ≥10% naranja).
Antes de la actualización, CLAUDE.md y `context.md` documentaban 10%/15% mientras
el código real (`_nivel_desperdicio`, motor JS) ya usaba 5%/10%. La leyenda
visible en `ordenes_resultado.html` (líneas ~410-412, 464) **todavía muestra el
texto viejo** ("< 10%, 10–15%, > 15%") aunque el color que se pinta ya usa el
umbral nuevo — bug de UI existente hoy en Flask, no introducido por la
migración. No corregido (fuera de alcance de Fase 0/1); considerar arreglarlo
en Fase 4 (portación de plantillas) o antes, en Flask, si se prefiere no
migrar un bug conocido. **Actualización Fase 4:** confirmado que el MISMO
hallazgo también está en la leyenda del PDF (`_generar_pdf`), no solo en el
HTML — ver sección "Fase 4" más abajo. Como la plantilla HTML se reutiliza
tal cual (D10), el bug se porta también a Django tal cual — sigue sin
corregirse en ningún lado, a la espera de una decisión explícita.

### H2 — Parser de nota: "fallback sin unidad ni X de cierre" no existe en el código
**Estado:** Documentado con test, no corregido (decisión pendiente).
CLAUDE.md ("Regla GENERAL — por NOTA") describe un fallback que haría parsear
`".../DES X 231.79"` (sin unidad, sin "X" de cierre) → 231.79. El código real
(`NOTA_DESPERDICIO_PATRONES`, 2 patrones únicamente) **no tiene ese fallback**:
un número sin unidad y sin X de cierre no parsea y la orden queda "Sin
cálculo" con alerta de revisión — mismo comportamiento que el caso histórico
`"DS X 613.69"`, que el propio CLAUDE.md cita como ejemplo de nota que
intencionalmente se queda sin calcular (regla (e), red de seguridad).
Verificado con `_parse_desperdicio_nota` directamente (ver
`tests/test_calculo_desperdicio.py::ParserNotaTests::test_token_sin_unidad_ni_x_de_cierre_no_parsea`).
**Decisión pendiente:** ¿el fallback descrito en CLAUDE.md es aspiracional
(corregir el texto) o es un comportamiento real que falta implementar
(agregar un 3er patrón)? No se toca sin decisión explícita — es un cambio de
comportamiento de cálculo, requiere el "modo cuidadoso" (regla 7).

### H3 — `requirements.txt` incluye `reportlab` sin mención en CLAUDE.md regla 3
**Estado:** Sin impacto, solo nota. CLAUDE.md regla 3 dice que la única
dependencia especial aprobada es `cryptography`, pero `reportlab==5.0.0`
también está en producción (PDF). No es un problema — ya está aprobada de
facto (está en producción); solo hay que llevarla al `requirements-django.txt`
en la fase que porte la exportación PDF (Fase 4).

---

## Decisiones tomadas por defecto (revisar si no son las que se querían)

### D1 — Estructura de repositorio: Django vive en un subdirectorio del mismo repo
`consultas_fact_django/` (con `manage.py`) se creó **dentro de**
`AppConsultasFact/` (el mismo repo de Flask), no en un repo aparte. Razón:
es la forma más simple de cumplir "reutilizar el paquete de la Fase 0 tal
cual, sin modificarlo" sin empaquetarlo/publicarlo aparte, y mantiene una
sola historia de git para toda la migración. `calculo_desperdicio/` se
importa agregando la raíz del repo a `sys.path` desde `settings.py` (una
línea, comentada). Si esto molesta a mediano plazo, la alternativa es
empaquetar `calculo_desperdicio` con un `pyproject.toml` e instalarlo en modo
editable — no se hizo porque es complejidad que hoy no hace falta.

### D2 — `django-environ` para leer `.env`, en vez de `python-decouple`/config manual
Ya estaba preinstalado en el entorno junto con Django 5.2, DRF,
`django-filter`, `django-cors-headers`, `djangorestframework-simplejwt`
(hallazgo: el entorno de este equipo ya estaba preparado para la migración
antes de esta sesión). Se usa por ser la opción más idiomática en Django y
paralela a `python-dotenv` en Flask. DRF/simplejwt/cors-headers **no se usan
todavía**: el plan (Fase 4) apunta a plantillas Django server-rendered para
paridad visual exacta con Flask, no a una API. Quedan disponibles para los
módulos futuros fuera de alcance de esta migración (producción en tiempo
real, plano de planta).

### D3 — Credenciales de Factory/Tagslogic compartidas desde el `.env` de la raíz
Django lee `DB_HOST`/`DB_PORT`/`DB_USER`/`DB_PASSWORD` del **mismo** `.env`
que ya usa Flask (raíz del repo), en vez de duplicarlas en un `.env` propio
de `consultas_fact_django/`. Evita que las credenciales de Factory diverjan
entre ambas apps mientras conviven (Fase 6). Se agregaron variables nuevas al
mismo archivo para Tagslogic y PostgreSQL (ver `.env.example`).

---

## Bloqueos resueltos / diferidos

### B1 — Credenciales de PostgreSQL local — RESUELTO (25-ago-2026)
El usuario dio la contraseña del superusuario `postgres` local. Con ella se
creó un **rol dedicado de mínimo privilegio** `consultas_fact` (NO se usa el
superusuario para la app, coherente con la guía de producción de CLAUDE.md
"usuario de BD con permisos mínimos, no sa") y una base `consultas_fact` de
la que ese rol es owner. La contraseña del rol es una generada aparte
(`secrets.token_urlsafe`), distinta de la del superusuario — la del
superusuario no se guardó en ningún archivo. Credenciales del rol en `.env`
(`POSTGRES_*`, gitignored). `python manage.py migrate` corrió limpio sobre
la base vacía (contenttypes/auth/admin/sessions, las migraciones propias de
Django — las apps `core`/`factory_db` no tienen modelos todavía).

### B2 — Tagslogic — DIFERIDO por decisión explícita del usuario
El usuario aclaró: *"en el documento de plan de migración dice que estos
temas son solo ideas y que no se debe hacer aún"* — Tagslogic (fuente del
futuro módulo de producción en tiempo real) queda **fuera de alcance por
ahora**, aunque el texto de la Fase 1 en `PLAN_MIGRACION_DJANGO.md` la
mencione en el gate de validación. Se prioriza la instrucción explícita del
usuario sobre la letra literal del plan. `factory_db/conexion.py` ya tiene
`get_tagslogic_connection()` implementada (mismo patrón que Factory, lista
para cuando se retome) pero `TAGSLOGIC_DB_NAME` queda vacía a propósito, y
el chequeo correspondiente (`core/checks.py`) es informativo
(`obligatorio=False`) — no bloquea el resultado global de `smoke_test`/`/salud/`.
**Si en algún momento se retoma:** solo hace falta llenar `TAGSLOGIC_DB_NAME`
en `.env` (y confirmar si de verdad comparte host/usuario/contraseña con
Factory, como dice el plan, o si son credenciales propias).

---

## Estado verificado de la Fase 1 (esqueleto Django + PostgreSQL) — CERRADA

Proyecto creado en `consultas_fact_django/` (dentro de este mismo repo, ver
D1). `python manage.py check` sin errores. `python manage.py migrate` corrió
limpio sobre la base `consultas_fact` vacía. `python manage.py smoke_test`
(y la vista equivalente `/salud/`, ver `core/checks.py`) — resultado real
(25-ago-2026, tras resolver B1 y diferir B2):

| Chequeo | Resultado |
|---|---|
| `calculo_desperdicio` importable dentro de Django | ✅ OK — OP 436615 → 2.87% |
| Factory, solo lectura | ✅ OK — `SELECT 1` respondió |
| Tagslogic, solo lectura | ✅ diferido a propósito (ver B2) — no bloquea |
| PostgreSQL propio de Django | ✅ OK — migró limpio, `SELECT 1` respondió |

Los 4 puntos del gate de la Fase 1 (`PLAN_MIGRACION_DJANGO.md`) están
cubiertos con la salvedad documentada de Tagslogic (B2). Lista para pasar a
la Fase 2.

### D4 — Apps Django creadas en Fase 1: solo `core` y `factory_db`
El plan menciona "ej. lógica de cálculo, acceso a Factory/Tagslogic,
órdenes/desperdicio, usuarios, clientes, y una app de infraestructura común"
como estructura de referencia, pero aclara que Fase 1 **no porta login ni
vistas de consulta**. Por eso solo se crearon 2 apps ahora:
- `core`: infraestructura común (hoy solo el chequeo de salud `/salud/` y
  `manage.py smoke_test`).
- `factory_db`: conexión de solo lectura a Factory/Tagslogic (`conexion.py`,
  mismo patrón pyodbc que `app.py`).

`calculo_desperdicio` (Fase 0) NO se convirtió en un app de Django — sigue
siendo el mismo paquete puro, importado vía `sys.path` (ver D1). Los apps
`ordenes`, `usuarios`, `clientes` se crean en las fases que realmente los
necesiten (Fase 2 y 3), para no dejar carpetas vacías sin uso todavía.

---

---

## Fase 2 — Persistencia propia (usuarios, clientes, usos) — CERRADA (25-ago-2026)

Apps nuevas: `cuentas` (Usuario), `productos_clientes` (ProductoCliente),
`productos_uso` (UsoProducto).

### D5 — Nombres de app distintos a los módulos Flask (colisión real, no estética)
No se pudieron llamar `usuarios`/`clientes`/`usos` (como en el plan) porque
`settings.py` agrega la raíz del repo a `sys.path` (para importar
`calculo_desperdicio`, D1) y esa raíz **ya tiene** `usuarios.py`/`clientes.py`/`usos.py`
(los módulos de Flask) — `django-admin startapp` los detecta y rechaza el
nombre duplicado. Se usaron `cuentas`, `productos_clientes`, `productos_uso`.
Efecto colateral bueno: estos mismos módulos de Flask (`usuarios.py` etc.)
quedan importables tal cual desde los comandos de importación de datos (ver
D7) — se reutiliza su lectura de archivos en vez de reimplementarla.

### D6 — Decisión de hash de contraseña: compatible, SIN reseteo forzado
`cuentas/hashers.py` (`WerkzeugScryptPasswordHasher`) verifica los hashes
scrypt existentes **delegando en `werkzeug.security.check_password_hash`**
(la misma función que los generó), en vez de reimplementar el esquema
scrypt en el formato nativo de Django (que usa un layout de string
distinto). El hash importado se guarda como
`"werkzeugscrypt$" + hash_original` — Django lo enruta a este hasher por su
prefijo. Nunca se usa para crear hashes nuevos. Al primer login exitoso,
Django **re-hashea automáticamente** al formato nativo (mecanismo estándar
de Django, `verify_password`/`must_update`, no código propio) — sin pedirle
al usuario que cambie su contraseña. Validado con un caso sintético
(contraseña conocida, hash generado con werkzeug, importado con el prefijo):
autenticó correctamente y el hash se reemplazó por `pbkdf2_sha256` tras el
login (ver "Gate de validación" abajo). Efecto colateral: `AbstractUser.password`
(`CharField(max_length=128)`) no alcanza para el hash con prefijo (~180
caracteres) — se sobreescribió a `max_length=255` en el modelo `Usuario`.

### D7 — Reutilización directa de `usuarios.py`/`clientes.py`/`usos.py` para importar
Los comandos `importar_usuarios`/`importar_clientes`/`importar_usos` llaman
`cargar_usuarios()`/`cargar_clientes()`/`cargar_usos()` tal cual (los mismos
módulos que usa Flask), en vez de reabrir/reparsear los archivos a mano —
garantiza que lo importado es exactamente lo que Flask ya lee hoy (incluye
el descifrado Fernet de `clientes.dat` con `CLIENTES_KEY`). Comandos
idempotentes (`update_or_create` por clave natural: `username`/`cod`/`codigo`).

### D8 — Cifrado de clientes: SE MANTIENE en PostgreSQL (decisión explícita)
El plan pedía decidir esto explícitamente, no asumir. Se mantiene el cifrado
Fernet (misma `CLIENTES_KEY`) sobre el campo `clientes_cifrado` de
`ProductoCliente`, en vez de retirarlo por considerarlo redundante con los
controles de acceso de Postgres. Razón (ver docstring de
`productos_clientes/cifrado.py`): el cifrado protege contra un riesgo
*distinto* al control de acceso de la base — un backup/dump, una consulta
con un rol más amplio de lo previsto, o acceso de un tercero no autorizado
específicamente para ver la relación producto→cliente seguirían exponiendo
el dato en claro sin cifrado. El desarrollador original ya trató este dato
como "información sensible" (`clientes.py`); esta migración no reduce esa
protección sin una decisión de negocio explícita en sentido contrario — si
se prefiere simplificar y retirar el cifrado, es una decisión aparte, a
tomar conscientemente. Cambio de granularidad (mejora, no regresión): antes
un solo token Fernet para *todo* `clientes.dat`; ahora un token por fila
(por producto) — evita re-cifrar el dataset completo para tocar un producto.
`cod`/`nombre` quedan en claro (no son el dato sensible).

### D9 — Django Admin para `/admin/usuarios`, `/admin/clientes`, `/admin/usos`: SIN DECIDIR TODAVÍA
El plan exige declarar esta decisión explícitamente antes de implementar.
**No se decidió** — se dejó un registro *básico* de los 3 modelos en Django
Admin (`admin.py` de cada app) solo para poder inspeccionar los datos
importados durante el desarrollo, con una nota explícita en el código de que
esto NO es la decisión de reemplazar las rutas propias. Esa decisión
(¿Django Admin tal cual, Django Admin personalizado con la identidad visual,
o vistas propias para paridad exacta?) queda pendiente para cuando se porte
la UI de administración (probablemente Fase 5, junto con roles/permisos).

### Gate de validación de la Fase 2 — resultado real
Script de validación contra los datos reales (no sintéticos, salvo el punto 4):

| Punto del gate | Resultado |
|---|---|
| Usuarios de `usuarios.json` existen en Postgres con el rol correcto | ✅ 2/2, comparación campo a campo (rol, `debe_cambiar`, hash) |
| Clientes de `clientes.dat` existen, agrupación "Opción B" preservada | ✅ 38/38 productos; caso real multi-cliente verificado: `2A03003619` → `['FMCA', 'BEKER']` |
| Usos de `usos.json` preservados | ✅ 7/7 |
| Hash de contraseña: mecanismo probado | ✅ password conocida autenticó vía `check_password()`, hash se re-encodió a `pbkdf2_sha256` tras el login, password incorrecta correctamente rechazada |

No se pudo (ni se intentó) verificar el login real de `admin`/`aproduccion`
con sus contraseñas reales (no se conocen, con razón) — la validación
prueba el **mecanismo** con un caso sintético de contraseña conocida; al ser
exactamente el mismo código, se espera el mismo resultado con los usuarios
reales, pero queda como una verificación pendiente natural de la Fase 5
(cuando se porte el login de verdad).

---

---

## Fase 3 — Motor de cálculo y consulta de Órdenes de Producción — CERRADA (25-ago-2026)

App nueva: `ordenes` (sin colisión con módulos de Flask). `ordenes/consultas.py`
es un **puerto literal** de `_consultar_ordenes` y sus dependencias
(`app.py`, Flask): mismo SQL, mismos parámetros, mismo troceo por lotes
(`CHUNK_SIZE_IN=500`). Lo único que cambia es de dónde sale la conexión
(`factory_db.conexion.get_factory_connection()`, Fase 1) y que `form` ahora
es un `QueryDict` de Django en vez de un `ImmutableMultiDict` de Flask —
ambos exponen `.get()`/`.getlist()`, así que `_construir_filtro` no cambió
ni una línea de lógica. Todas las reglas de negocio (2A02, general, farma,
ANULA, PP FILM, clasificación 2C) vienen del paquete de la Fase 0
(`calculo_desperdicio`), sin tocarlo.

Vista de depuración `GET /ordenes/debug/` (JSON crudo) — acepta los mismos
parámetros que el formulario de Flask (`modo`, `cod`, `fecha_desde`,
`fecha_hasta`, `ordenes[]`). Deliberadamente sin frontend/plantillas/export
todavía (eso es Fase 4).

### Gate de validación de la Fase 3 — resultado real, contra Factory real

**1) Los 9 casos de la sección 1.9, vía la vista Django, uno por uno:**

| OP | Regla | Esperado | Obtenido |
|---|---|---|---|
| 436615 | 2A02 | 2,87 % | 2,87 % ✅ |
| 462854 | farma | 4,24 % | 4,24 % ✅ |
| 460947 | general (fallback CANT1→CANT) | 16,38 % | 16,38 % ✅ |
| 460953 | general | 23,17 % | 23,17 % ✅ |
| 460962 | general | 29,65 % | 29,65 % ✅ |
| 460989 | general | 9,76 % | 9,76 % ✅ |
| 461289 / 461451 / 461589 | 0% real | 0,0 % | 0,0 % ✅ (las 3) |

Las 8 OP ANULADA de 2A02 (445806, 446019, 446629, 446916, 447496, 452862,
456478, 461351): las 8 con `porcentaje=None`, `motivo="anulada"` — excluidas
del ponderado, igual que en Flask.

**2) Rango amplio (troceo por lotes, sin error 500):** 2C01, ene-ago 2026,
**2.754 órdenes reales** → `status=200`, sin error. Tardó ~94s (ver nota de
rendimiento abajo).

**3) Muestreo cruzado Flask vs. Django** (mismo filtro, mismo momento,
contra el mismo Factory — se llamó `_consultar_ordenes` de cada lado
directamente, sin pasar por HTTP, comparando el `%` de CADA orden):

| Filtro | Órdenes | Coincidencia |
|---|---|---|
| 2A03, jun-2026 | 130 | ✅ 130/130 exactas |
| 2A02, ene-jul 2026 | 1.047 | ✅ 1.047/1.047 exactas |
| 2C01, jul-2026 | 331 | ✅ 331/331 exactas |

**1.508 órdenes reales comparadas orden por orden entre Flask y Django, 0
discrepancias**, cubriendo las 3 reglas de cálculo (general, 2A02, farma).

### Nota de rendimiento (no es una regresión, es el mismo patrón de Flask)
La consulta de 2.754 órdenes tardó ~94s — es **inherente al diseño actual**
(una consulta de detalle op1/Kardex POR ORDEN, N+1), no algo que empeoró al
portar: el mismo patrón ya existe en `app.py`. Se deja anotado porque un
módulo futuro (reportería avanzada, mencionada en el plan como fuera de
alcance de esta migración) probablemente necesite revisar este patrón de
acceso a datos — no se optimiza aquí para no desviarse del objetivo de la
fase (paridad de comportamiento, no rendimiento).

---

---

## Fase 4 — Frontend (plantillas, dashboard, exportación) — CERRADA (25-ago-2026)

**Alcance decidido con el usuario:** solo el flujo principal (Resultado /
Análisis / Resumen + motor JS en vivo + Excel/PDF). Login y las 3 pantallas
de administración quedan para cuando se aborde la Fase 5 (ver pregunta
respondida al iniciar esta fase).

### D10 — Plantillas: backend Jinja2 de Django, MISMOS archivos que Flask (decisión grande)
En vez de reescribir a mano `ordenes_resultado.html` (~85 KB de HTML/JS,
con macros Jinja2 muy usadas: `{% macro %}`/`{% call %}`/`{% import %}`,
sin equivalente directo en el Django Template Language), se configuró
`django.template.backends.jinja2.Jinja2` — backend **oficialmente
soportado** por Django — apuntando al **mismo** directorio `templates/` que
ya usa Flask (`consultas_fact_django/config/settings.py`, `TEMPLATES`).
Efecto: Django ejecuta **el mismo archivo, byte a byte**, sin copia ni
traducción — el riesgo de divergencia visual que el plan trata como no
negociable se reduce al mínimo posible (no hay "dos versiones" que puedan
desalinearse). Mismo criterio para `static/` (`STATICFILES_DIRS` apunta al
`static/` de la raíz — un solo `styles.css`).

Shims necesarios porque las plantillas se escribieron para el entorno
Jinja2 de *Flask* (`consultas_fact_django/core/jinja2_env.py`):
- `url_for(endpoint, **kwargs)`: traduce a `static()`/`reverse()` de
  Django. Los nombres de URL de Django se pusieron **idénticos** a los
  endpoints de Flask (`index`, `ordenes_produccion`,
  `ordenes_produccion_consultar`, etc.) para que no haga falta ninguna
  tabla de traducción. Los endpoints que aún no existen (`logout`,
  `admin_usuarios`, `health`... todos Fase 5) devuelven `"#"` en vez de
  reventar el render.
- `session` en el contexto: `request.session` vía un context processor del
  backend Jinja2 (no hay sesión de login real todavía — ver más abajo).
- Filtro `label` y global `uso_de_producto()`: iguales a `COLUMN_LABELS` y
  `_uso_de_producto` de `app.py`.
- `|tojson` **no necesitó shim**: es un filtro nativo de Jinja2
  (`jinja2.filters.do_tojson`), no algo que agregue Flask — ya funciona
  igual con un `Environment` de fábrica.
- Se forzó `undefined=jinja2.Undefined` explícitamente: Django, con
  `DEBUG=True`, usa por defecto `jinja2.DebugUndefined` (imprime
  `"{{ no such element: ... }}"` en vez de vacío) — distinto del `Undefined`
  vainilla que usa Flask. Sin este ajuste, `session.usuario` se veía feo en
  desarrollo (no en producción, donde `DEBUG=False` ya habría usado
  `Undefined` normal) — se corrigió para que el render sea idéntico también
  en dev.

### D11 — Fuente de lectura de clientes/usos en Fase 4: los archivos, NO Postgres — RESUELTO (25-ago-2026, sesión "fuente única de verdad")
**Estado al cerrar la Fase 4** (dejado tal cual para no reescribir historia):
`ordenes/presentacion.py` (análisis "Por cliente") y `core/jinja2_env.py`
(`uso_de_producto`) leían `clientes.dat`/`usos.json` — **no** las tablas
`productos_clientes`/`productos_uso` migradas en la Fase 2. Razón entonces:
Flask era el **único** lugar donde se editaban estos datos (el admin no se
había portado todavía); leer de Postgres habría creado una fuente de verdad
silenciosamente desactualizada.

**Resuelto:** con el admin ya en Django (Fase 5, escribe en Postgres) y con
confirmación explícita del usuario de que los 38 clientes / 7 usos ya
importados en Postgres son los correctos, se migraron las 3 lecturas
restantes al ORM:
- `ordenes/presentacion.py`: nueva función `_cargar_mapa_clientes()`, lee
  `ProductoCliente.objects.all()` (descifra por fila vía
  `productos_clientes/cifrado.py`, sin reimplementar el cifrado). El
  `except ClientesError` pasó a `except CifradoClientesError`.
- `core/jinja2_env.py` (`uso_de_producto`): lee `UsoProducto` vía ORM
  (import diferido dentro de la función, igual patrón que ya usaba para
  evitar `AppRegistryNotReady`); reutiliza solo `usos.sufijo_codigo()`
  (función pura, sin I/O) para no duplicar el regex del sufijo.
- `ordenes/views.py` (`usos_map`, el mapa embebido para el motor JS): se
  arma desde `UsoProducto.objects.all()` en vez de `cargar_usos()`.

Los comandos `importar_clientes`/`importar_usos` (Fase 2) **no se tocaron**
— siguen leyendo los archivos de Flask, mantenidos solo como vía de
re-importación manual si algún día se necesita, ya fuera del flujo normal.

**Validación de paridad (script de solo lectura, sin escribir nada):**
comparación directa archivo-vs-ORM, mismo caso real que la Fase 4 (2A03,
junio 2026, 130 órdenes):
- **Mapa de clientes:** 38/38 productos idénticos (mismas claves, mismo
  `nombre`, misma lista `clientes`, mismo `tamano_bolsa`) — 0 diferencias.
  Caso de referencia `2A03003619` → `['FMCA', 'BEKER']` en ambos lados.
- **Análisis "Por cliente":** 13 filas, **idénticas byte a byte** entre
  archivo y ORM (mismo id, mismo `n_ordenes`, mismo `porcentaje`) —
  `TECHNOFLEX` 15 órdenes/21.23%, `FMCA + BEKER` 17 órdenes/13.04%, etc.
- **Usos:** los 7 códigos (`8001`, `8537`, `8307`, `8047`, `8049`, `8045`,
  `8043`) dan el mismo `{"uso":..., "detalle":...}` desde `usos.obtener_uso`
  y desde `core.jinja2_env.uso_de_producto` (ORM).

**Re-verificación tras el cambio:** `manage.py check` limpio,
`showmigrations` sin pendientes, `smoke_test` OK (incluye Postgres),
**46/46 tests OK**. Arranque real (`runserver` en local, detenido al
terminar): `GET /` → 302 a `/login` (por `@login_required`, correcto),
`GET /login` → 200, `GET /salud` → 200 con los 4 chequeos en `ok`. Sin
tracebacks ni warnings en el log de arranque.

### D12 — Sin autenticación ni CSRF todavía (gap rastreado, no un descuido) — RESUELTO (26-ago-2026, sesión "CSRF + legado")
**Estado al cerrar la Fase 4** (dejado tal cual para no reescribir historia):
las vistas `ordenes_produccion_consultar/exportar/reporte_pdf` no tenían
`@login_required` todavía — eso quedaba explícitamente para la Fase 5.

**Actualización Fase 5:** `@login_required` **ya está agregado** a las 4
vistas del flujo principal (`ordenes/views.py`).

**Actualización 26-ago-2026 — RESUELTO de verdad, sin `@csrf_exempt`:** con
Flask ya borrado del repo (sesión anterior), la razón original para el
exempt ("la plantilla compartida rompería a Flask si tuviera token") dejó
de aplicar. Síntoma real que disparó esta sesión: el login daba 403 CSRF —
`CsrfViewMiddleware` está activo pero NINGÚN formulario llevaba token
(cero menciones de `csrf` en los 10 `<form method="POST">` del proyecto) y
`cuentas/views.py` nunca tuvo `@csrf_exempt` (solo `ordenes/views.py` sí lo
tenía, para sus 3 POST).

**Corrección aplicada** (patrón oficial de Django para backends que no son
DTL): Django, en `django/template/backends/jinja2.py`, YA inyecta
`csrf_input`/`csrf_token` en el contexto de cada `render()` en cuanto se le
pasa `request` (que todas las vistas de este proyecto ya hacen). Se agregó
`{{ csrf_input }}` (variable de contexto, SIN paréntesis) dentro de los 10
`<form method="POST">` (`login.html`, `cambiar_password.html`,
`admin_usuarios.html`×2, `admin_clientes.html`×2, `admin_usos.html`×2,
`ordenes_produccion.html`, `ordenes_resultado.html`). Se quitaron los 3
`@csrf_exempt` de `ordenes/views.py` (y el import). **Error propio detectado
y corregido en el camino:** el primer intento registró `csrf_input` como
global de `Environment` para llamarlo `{{ csrf_input(request) }}` — explotó
con `TypeError: '__proxy__' object is not callable`, porque el valor ya
inyectado por Django en el contexto (una lazy string, no una función) tapa
cualquier global de Jinja2 con el mismo nombre. Corregido usando el valor
de contexto directamente (`{{ csrf_input }}`), sin ningún global custom.

**Verificado con un login real vía HTTP** (no con `django.test.Client`; un
`runserver` real + peticiones HTTP reales, usuarios de prueba creados por
ORM y borrados al final):
- `GET /login` → 200, cookie `csrftoken` presente, token en el HTML.
- `POST /login` con usuario/password reales + token → **302 a `/`** (antes:
  403).
- `POST /login` **sin** token → sigue dando **403** (confirma que la
  protección real sigue activa, no se desactivó nada).
- `GET /` con la sesión ya autenticada → 200.
- `POST /ordenes-produccion/consultar` con token (cod=2A03, jun-2026) → 200,
  1.210.304 bytes, con resultados reales (mismo dataset de 130 órdenes
  validado en la Fase 4).
- Log del servidor sin tracebacks (solo la línea esperada
  `Forbidden (CSRF cookie not set.)` en la prueba deliberada sin token).

**Hallazgo adicional descubierto AL VERIFICAR el login de verdad (no
relacionado con CSRF, pero bloqueaba confirmar "el login funciona" en
sentido pleno) — también corregido:** `request.session['usuario']`/`['rol']`/
`['debe_cambiar']` nunca se poblaban. Django Auth (`authenticate`/
`auth_login`) autentica de verdad (`request.user`, `@login_required`/
`@admin_required` funcionaban bien — la seguridad real nunca estuvo rota),
pero NO puebla por sí solo esas claves de sesión al estilo Flask que las
plantillas SÍ leen (`base.html`, `index.html`, `cambiar_password.html`,
`admin_usuarios.html`). Efecto observable antes del fix: `GET /` autenticado
mostraba "Bienvenido, ." (nombre vacío), el menú admin nunca aparecía
aunque el usuario fuera admin, badge de rol siempre "Consulta". Corregido en
`cuentas/views.py`: `login_view` guarda las 3 claves tras `auth_login()`;
`cambiar_password_view` actualiza `debe_cambiar` tras el cambio.
`auth_logout()` limpia todo solo (`session.flush()`), no hizo falta tocarlo.
Verificado con un segundo usuario de prueba (rol admin): `Bienvenido,
_test_admin_csrf.`, enlace "Salud del sistema" presente, badge
"Administrador" presente — los 3 antes ausentes/vacíos.

### Gate de validación de la Fase 4 — resultado real

**Comparación byte a byte del HTML renderizado** (Flask vs. Django, MISMO
filtro — 2A03, junio 2026, 130 órdenes — vía cada test client, sesión
`rol=consulta` en ambos lados para que la sección de administración no
aparezca en ninguno):

- **30.816 líneas de HTML, 18 líneas de diferencia — las 3 únicas
  substanciales son exactamente las esperadas por no tener login todavía**
  (iniciales del avatar, nombre de usuario, `href` del botón de logout).
  **Todo lo demás — las 3 pestañas completas, tablas, badges, KPIs,
  sparklines, y los 5 bloques JSON embebidos para el motor JS
  (`ORDENES_DATA`, `USOS_MAP`, etc.) — es idéntico byte a byte.**
- Casos borde probados igual (filtro inválido → 400 en ambos; sin
  resultados → 200 en ambos, tamaños de respuesta consistentes).

**Exportación**, mismo filtro:
- **Excel:** 131 filas, `dimensiones` iguales, **todas las celdas
  idénticas** (comparación con openpyxl, celda por celda).
- **PDF:** 8 páginas en ambos, **26.791 bytes en ambos (idénticos)**, texto
  extraído (`pypdf`) **idéntico**, 14.820 caracteres.

### Hallazgo adicional a H1 (no nuevo, más evidencia del mismo)
La leyenda de color del PDF (`ordenes/exportacion.py`, sección "Ranking de
desperdicio por producto") también muestra los umbrales viejos
("Aceptable &lt;10%... Alto &gt;15%") mientras el color real ya usa 5/10 —
mismo hallazgo H1 (arriba), ahora confirmado también en el PDF, no solo en
el HTML. Puerto literal, no corregido (fuera de alcance de "portar sin
cambiar comportamiento").

---

---

## Fase 5 — Autenticación, roles y permisos — CERRADA (25-ago-2026)

Incluye, por decisión del usuario al iniciar la Fase 4, el login y las 3
pantallas de administración (usuarios/clientes/usos) que se habían diferido.

### H4 — `/health` en Flask NO tenía la protección que CLAUDE.md documenta — RESUELTO (25-ago-2026)
CLAUDE.md dice: *"Rutas sensibles protegidas por rol en el backend
(@admin_required)... Aplica a /admin/usuarios, /admin/clientes, /admin/usos,
/health."* Pero `app.py` (líneas 506-507) define `/health` **sin ningún
decorador** — ni `@login_required` ni `@admin_required`. Hoy, cualquiera que
conozca la URL puede golpear `/health` sin autenticarse y ver el traceback
completo de pyodbc si la conexión falla (detalle de servidor, credenciales
en el mensaje de error según el driver). El enlace del menú SÍ está oculto
para no-admins (`{% if session.rol == 'admin' %}`), pero eso es solo
UI — la ruta en sí queda abierta. **No se tocó Flask** (fuera del alcance
de esta migración sin permiso explícito) — Django (`/health`, `core/views.py`)
implementa la política **documentada** (`@admin_required`), no la que
realmente corre hoy en Flask. **Corregido con autorización del usuario:** se agregó `@admin_required` a
`/health` en `app.py`. Validado (script aparte, `test_client` de Flask):
anónimo → redirect a login; rol consulta → 403; rol admin → 200 — mismo
comportamiento que las demás rutas de administración. `app.py` sigue
importando OK (20 rutas registradas, igual que antes del cambio).

### D13 — A partir de esta fase, Django es su propio sistema de verdad para usuarios/clientes/usos (riesgo de divergencia, gestionar antes del cutover) — LECTURA resuelta, ESCRITURA en paralelo sigue como riesgo aparte
**Actualización (25-ago-2026, sesión "fuente única de verdad"):** esta nota
mezclaba dos riesgos distintos. El de **lectura** — que las vistas de
consulta (análisis "Por cliente", `uso_de_producto`) leyeran de los
archivos de Flask en vez de Postgres, aunque el admin de Django ya escribía
ahí — quedó **resuelto**, ver D11 arriba: hoy TODA lectura de
clientes/usos en la app Django pasa por el ORM, sin excepción.

El riesgo de **escritura en paralelo** que describe el resto de esta nota
(Flask y Django, cada uno con su propio storage editable, mientras ambos
convivan en Fase 6) **sigue vigente tal cual** — no se tocó nada de
despliegue ni de Flask en esta sesión (fuera de alcance, "modo
conservador"). Los 2 caminos descritos abajo para el cutover (Fase 7)
siguen siendo la decisión pendiente.
El login y las pantallas de administración de Django (`cuentas`,
`productos_clientes`, `productos_uso`) leen y **escriben directamente en
Postgres** — ya NO tocan `usuarios.json`/`clientes.dat`/`usos.json`. Esto es
necesario para "portar el login a Django Auth" (no se puede autenticar de
verdad contra Django Auth leyendo un archivo JSON sin renunciar al framework
de auth completo). **Efecto colateral real:** desde ahora, cualquier
usuario/cliente/uso creado, editado o eliminado **en Flask** (que sigue
siendo el sistema que da servicio real hasta el cutover, Fase 7) **no se
refleja en Postgres**, y viceversa — son dos fuentes de verdad
independientes mientras conviven (Fase 6).

**Mitigado hoy porque:** según el diseño de la Fase 6, Django solo corre en
un puerto de prueba (nadie lo usa para trabajo real todavía) — el problema
es *potencial*, no activo, mientras se respete ese diseño.

**Antes del cutover (Fase 7) es OBLIGATORIO uno de estos dos caminos** (decidir
explícitamente, no asumir):
1. Volver a correr `importar_usuarios`/`importar_clientes`/`importar_usos`
   (Fase 2) justo antes del corte, para capturar cualquier edición hecha en
   Flask desde la importación original — y congelar la administración en
   Flask (no crear/editar/eliminar nada ahí) durante la ventana entre esa
   reimportación y el corte.
2. O bien, mover la administración a Django ANTES del cutover (dar por
   cerrado que Flask ya no administra estos datos, comunicarlo) y aceptar
   que Postgres es la única fuente de verdad desde ese momento.

Los 2 usuarios reales (`admin`, `aproduccion`) y los 38 clientes / 7 usos de
la Fase 2 siguen intactos en Postgres — verificado en el gate de esta fase.

### Otras decisiones de la Fase 5
- **Contraseñas nuevas:** cualquier usuario creado desde el admin de Django
  (`Usuario.objects.create_user(...)`) obtiene un hash con el hasher
  **preferido** de Django (PBKDF2), no el de compatibilidad werkzeug —
  correcto: el hasher de compatibilidad (Fase 2) es solo para los hashes
  YA existentes al momento de la migración.
- **`update_session_auth_hash`:** Django invalida la sesión activa cuando
  cambia la contraseña del usuario logueado (protección propia de Django,
  sin equivalente en la sesión de Flask) — sin esto, cambiar la contraseña
  dejaría al usuario deslogueado inmediatamente. Se agregó explícitamente en
  `cambiar_password_view`; validado que la sesión sigue activa después del
  cambio.
- **Orden de `urlpatterns`:** `/admin/usuarios`, `/admin/clientes`,
  `/admin/usos` se registraron **antes** que `path('admin/', admin.site.urls)`
  — si el Django Admin va primero, captura cualquier `/admin/...` (incluidas
  estas rutas) dentro de su propio urlconf y nunca les da el turno.
  Verificado explícitamente que ambos coexisten (`/admin/` sigue yendo al
  Django Admin real; `/admin/usuarios` va a la vista propia).
- **CSRF:** en su momento sin resolver (ver D12, Fase 4) — **resuelto
  26-ago-2026**, ver D12 arriba para el detalle completo (causa, fix, y
  verificación con login real).

### Gate de validación de la Fase 5 — resultado real
Script contra el servidor Django real (`django.test.Client`, cookies de
sesión reales, sin atajos), usuarios de prueba creados vía el ORM y
eliminados al final:

| Punto del gate | Resultado |
|---|---|
| Los 2 usuarios reales de la Fase 2 siguen intactos | ✅ rol, `debe_cambiar` y hash sin tocar |
| Sin sesión → redirige a login (no 403, no 500) | ✅ `/`, `/admin/usuarios`, `/ordenes-produccion` |
| **rol=consulta NO accede a rutas de admin (backend, no solo UI)** | ✅ 403 real en `/admin/usuarios`, `/admin/clientes`, `/admin/usos`, `/health` — sí puede usar `/ordenes-produccion` |
| **rol=admin conserva acceso completo** | ✅ 200 en las 4 rutas de administración + `/ordenes-produccion` |
| CRUD real (crear/eliminar usuario, cliente cifrado, uso) | ✅ los 3, incluyendo que un admin no puede eliminarse a sí mismo (400) |
| **Cambio de contraseña obligatorio en primer ingreso** | ✅ login con `debe_cambiar=True` → redirige a `/cambiar-password` en cualquier ruta protegida → tras cambiarla, `debe_cambiar=False`, acceso normal, sesión sigue activa |
| Django Admin propio no choca con las rutas de admin propias | ✅ `/admin/` → login de Django Admin; `/admin/usuarios` → vista propia |

Comparación byte a byte adicional (403.html, Flask vs. Django, rol
consulta): 133 líneas, mismo patrón de diferencia ya conocido (avatar/nombre
por usar usuarios de prueba distintos en cada lado) — el `href` de logout
ahora **coincide exactamente** (antes caía al fallback `"#"` en Fase 4, por
no existir todavía la ruta).

---

---

## Fase 6 — Despliegue en paralelo — BLOQUEADA (sin acceso al servidor desde esta sesión)

### B3 — El servidor de producción no es alcanzable desde esta máquina de desarrollo
Verificado explícitamente (25-ago-2026): `172.16.2.240` (el servidor Rocky
Linux 9) no responde ping y el puerto 22 (SSH) no está accesible desde esta
sesión — a diferencia de Factory (`172.16.2.116`), que sí lo es (por eso
pude validar las Fases 0-5 contra datos reales, pero no puedo tocar el
servidor). Hay cliente SSH disponible (`ssh.exe`/`scp.exe`, OpenSSH de
Windows) — el bloqueo es de red/alcance, no de herramientas.

**Lo que sí se dejó preparado**, ahora archivado en
`consultas_fact_django/deploy/_futuro_despliegue/` (movido ahí en la sesión
de higiene del 25-ago-2026 — ver más abajo — para dejar claro que no aplica
a la etapa local; el contenido no cambió):
- `appconsultas-django.service` — unidad systemd (mismo patrón que
  `appconsultas-nuevo.service`: `OPENSSL_CONF`, Gunicorn, `env/bin/gunicorn`).
- `nginx-appconsultas-django-test.conf` — bloque Nginx nuevo, puerto de
  prueba, sin tocar el `proxy_pass` que hoy sirve a Flask.
- `RUNBOOK_FASE6.md` — pasos completos, con 4 puntos explícitamente sin
  confirmar (¿Postgres instalado en el servidor?, ¿puertos 8056/8091
  libres?, usuario del servicio, credenciales de Postgres de producción) y
  la validación cruzada que pide el gate de esta fase.
- `requirements-django.txt` actualizado con lo que faltaba para producción
  (`gunicorn`, `openpyxl`, `reportlab`, antes solo estaban para desarrollo).

**Necesito del usuario para continuar esta fase:** acceso real al servidor
(ejecutarlo usted mismo siguiendo el runbook, o una sesión de Claude Code
con conectividad al servidor) — no es algo que pueda resolver solo con más
código local.

---

## Sesión de higiene y empaquetado (solo local, sin servidor ni GitHub) — 25-ago-2026

Objetivo de esta sesión: dejar el proyecto Django funcionando en local,
limpio y listo para que el usuario lo suba a GitHub por su cuenta. Modo
conservador: cero cambios de comportamiento en cálculo o vistas ya
validadas (Fases 0-5) — solo higiene, empaquetado y documentación.

**Verificado, sin cambios:** `manage.py check` limpio, `showmigrations` sin
pendientes, 46/46 tests de `calculo_desperdicio` OK (mismo resultado que en
la auditoría previa).

**Encontrado y corregido** (dependencias reales, no comportamiento):
- `requirements-django.txt` le faltaban **dos dependencias reales**
  (detectado instalando en un venv 100% limpio, no solo comparando imports
  a mano): `Jinja2` (el backend de plantillas de la Fase 4 lo necesita para
  arrancar Django) y `portalocker` (dependencia transitiva: `ordenes/
  presentacion.py` y los comandos `importar_*` reutilizan `usuarios.py`/
  `clientes.py`/`usos.py` de Flask, que la usan para el lock de archivo).
  Verificado con una reinstalación completa desde cero: `manage.py check`
  y `showmigrations` quedan limpios usando SOLO ese archivo.
- `.gitignore` (raíz del repo) estaba desactualizado desde la era Flask —
  ver el archivo para el contenido final. Le faltaban: `*.pyo`, `env/`
  (nombre del venv de este proyecto Django), `*.env`/`.claude/settings.local.json`
  (ver hallazgo de seguridad abajo), `clientes.dat.lock` (faltaba, ya
  estaban los otros dos `.lock`), `*.dat`, `*.key`, `db.sqlite3`, `*.log`,
  `*.bak`/`*.old`, `.DS_Store`.
- **Hallazgo de seguridad:** `.claude/settings.local.json` contiene, en el
  historial de comandos aprobados de una sesión anterior, el valor literal
  de `CLIENTES_KEY` (quedó embebido en un comando de PowerShell que en su
  momento inicializó el `.env`). Ese archivo **no estaba en `.gitignore`**
  — si se hubiera hecho `git add .` sin revisar, se habría subido a GitHub
  en texto plano. Se agregó a `.gitignore`. **No se modificó el contenido
  de `settings.local.json`** ni se rotó la clave — decisión del usuario si
  quiere limpiar ese historial o rotar `CLIENTES_KEY` (rotarla dejaría
  `clientes.dat` actual indescifrable, no es un cambio trivial).
- `.env.example`: revisado contra **todas** las variables que el código
  realmente lee (`os.getenv`/`env(`/`env.bool(`/`env.list(` en todo el
  repo) — está completo, sin faltantes.

**Creado:**
- `consultas_fact_django/README.md` — cómo levantar el proyecto en local
  desde cero (venv, `.env`, Postgres, migraciones, `importar_*`, `runserver`,
  tests).
- `consultas_fact_django/deploy/_futuro_despliegue/README.md` — deja claro
  que ese contenido es para cuando se retome la Fase 6, no para local.

**Movido (no borrado):** el contenido de `consultas_fact_django/deploy/`
(el `.service`, el `.conf` de Nginx, `RUNBOOK_FASE6.md`) a
`consultas_fact_django/deploy/_futuro_despliegue/`.

**Documentación corregida (solo texto, sin tocar código funcional):** el
docstring de `core/views.py` (decía que `/health` en Flask no tenía
decorador — ya lo tiene, corregido en la fase anterior) y la nota D12 de
este documento (el `@login_required` de las 4 vistas principales sí se
agregó en la Fase 5 — quedaba redactado como si siguiera pendiente).

### Pendiente para después de subir a GitHub

No se tocó nada de esto en esta sesión (fuera de alcance, "modo
conservador" explícito):

- ~~**CSRF** (D12)~~ — **resuelto 26-ago-2026**, ver D12 arriba.
- **Escritura en paralelo Flask/Django** (D13, la mitad de D11/D13 que
  sigue abierta — la mitad de LECTURA ya se resolvió, sesión 25-ago-2026,
  ver D11): mientras ambos frameworks convivan (Fase 6), Flask sigue
  escribiendo `usuarios.json`/`clientes.dat`/`usos.json` y Django escribe
  directo en Postgres — nada resincroniza los dos lados automáticamente.
  Resolver antes del cutover (Fase 7), con uno de los 2 caminos descritos
  en D13.
- **H1**: la leyenda de la escala de color (HTML y PDF) sigue mostrando el
  umbral viejo (10%/15%) aunque el color ya usa 5%/10%.
- **H2**: el parser de nota sigue con solo 2 patrones — el "tercer
  fallback" que describe CLAUDE.md no está implementado; falta decidir si
  es una corrección de documentación o una función pendiente de construir.

---

## Sesión "fuente única de verdad" (clientes/usos: archivo → ORM) — 25-ago-2026

Objetivo: eliminar la doble fuente de verdad de **lectura** que quedaba de
la Fase 4 — el admin (Fase 5) ya escribía clientes/usos en Postgres, pero
el análisis "Por cliente" y `uso_de_producto()` seguían leyendo
`clientes.dat`/`usos.json`. Modo cuidadoso: solo cambia DE DÓNDE salen los
datos, no QUÉ datos son ni cómo se calcula nada — motor de cálculo, reglas
de negocio y plantillas sin tocar. Detalle completo del cambio y de la
validación de paridad en **D11** (arriba, dentro de la Fase 4). Resumen:

- 3 lugares migrados a ORM (no 2 como se anticipaba — se encontró un
  tercero, `ordenes/views.py:usos_map`, mismo patrón, mismo fix):
  `ordenes/presentacion.py` (clientes), `core/jinja2_env.py` (usos),
  `ordenes/views.py` (usos, mapa embebido para el motor JS).
- Paridad archivo-vs-ORM verificada con datos reales: 38/38 clientes
  idénticos, 13/13 filas "Por cliente" idénticas (2A03, junio 2026, 130
  órdenes), 7/7 usos idénticos.
- `manage.py check`/`showmigrations`/`smoke_test` y 46/46 tests, todos
  verdes después del cambio. `runserver` local arrancó sin tracebacks ni
  warnings (`/` → 302 a `/login`, `/login` → 200, `/salud` → 200 con
  Postgres en `ok`); servidor detenido al terminar la prueba.
- Login y CRUD de admin (Fase 5) **no se tocaron** — confirmado que ya
  usaban el ORM (`usuarios.json`/`cargar_usuarios` solo sigue en el
  comando de importación, fuera del flujo normal).
- `importar_clientes`/`importar_usos`/`importar_usuarios` (Fase 2) **se
  dejaron tal cual** — siguen siendo la vía de re-importación manual desde
  los archivos de Flask si algún día se necesita, ya no forman parte del
  flujo normal de la app.
- No se tocó Flask, ni despliegue, ni git/GitHub — fuera de alcance de
  esta sesión.

---

## Sesión "proyecto Django autocontenido" (consolidar → borrar Flask) — 26-ago-2026

Objetivo: un único proyecto Django, autocontenido en `consultas_fact_django/`,
sin ninguna dependencia de código fuera de esa carpeta (salvo `.env`). Estrategia
obligatoria del usuario: PRIMERO consolidar todo lo que Django usa, verificar
verde, DESPUÉS borrar Flask y sobrantes — nunca borrar a ciegas.

**Aclaración importante:** todo lo de esta sesión es sobre el **checkout local**
(este repo no tiene `.git` todavía). El servidor de producción (172.16.2.240)
**no se tocó** y sigue sirviendo la versión Flask completa (con
`usuarios.json`/`clientes.dat`/`usos.json` propios) — la nota "Escritura en
paralelo Flask/Django" (D13, arriba) sigue describiendo ese servidor, no este
checkout, que ya no tiene ningún archivo de Flask.

### Fase A — Mapeo (antes de mover nada)
Grep de imports en todo `consultas_fact_django/` hacia fuera de esa carpeta.
Resultado (nada inesperado, un hallazgo adicional al plan del usuario —
`static/`, ver abajo):
- `calculo_desperdicio/` — usado por `ordenes/consultas.py`, `presentacion.py`,
  `exportacion.py`.
- `clientes.py` (`cargar_clientes`, `ClientesError`, `normalizar_clientes`) —
  usado por el comando `importar_clientes` **y** por `productos_clientes/
  views.py` (vista viva del admin, no solo el comando).
- `usos.py` (`cargar_usos`, `UsosError`, `sufijo_codigo`) — usado por el
  comando `importar_usos` **y** por `core/jinja2_env.py` (`uso_de_producto`).
- `usuarios.py` (`cargar_usuarios`) — usado solo por el comando
  `importar_usuarios`.
- `templates/` — `config/settings.py` (`TEMPLATES[1].DIRS`).
- `static/` — `config/settings.py` (`STATICFILES_DIRS`) — **mismo patrón que
  templates/ pero no estaba en la lista explícita del usuario**; preguntado
  y confirmado: se consolida también.
- `.env` — el usuario decidió que NO se mueve; sigue siendo la única
  dependencia fuera de `consultas_fact_django/`, para eso `REPO_ROOT` se
  mantiene en `settings.py` (solo para ubicar `.env`).
- Se preguntó también por `requirements-django.txt`/`.env.example`: el
  usuario decidió dejarlos en la raíz (no son código que Django importe en
  tiempo de ejecución).

### Fase B — Consolidación
- `calculo_desperdicio/`, `tests/`, `templates/`, `static/` → movidos dentro
  de `consultas_fact_django/` (sibling de `manage.py`).
- `clientes.py`, `usos.py`, `usuarios.py`, `clientes_precarga.json` (dato
  compañero de `clientes.py`, su fallback de precarga si `clientes.dat` no
  existe) → movidos a un paquete nuevo `consultas_fact_django/legado/`
  (`__init__.py` + los 4 archivos, contenido intacto). 5 puntos de import
  corregidos a `from legado.xxx import ...`: `importar_clientes.py`,
  `productos_clientes/views.py`, `importar_usos.py`, `core/jinja2_env.py`,
  `importar_usuarios.py`.
- `config/settings.py`: se quitó `sys.path.insert(0, str(REPO_ROOT))` (ya no
  hace falta — `manage.py` agrega su propia carpeta a `sys.path`
  automáticamente, y ahí ya viven `calculo_desperdicio`/`legado`).
  `TEMPLATES[1].DIRS` y `STATICFILES_DIRS` pasaron de `REPO_ROOT / '...'` a
  `BASE_DIR / '...'`. `REPO_ROOT` se conserva (sigue haciendo falta para
  ubicar `.env`, también lo usa `factory_db/conexion.py`).
- **Verde intermedio (antes de borrar nada):** `check` limpio, `showmigrations`
  sin pendientes, `smoke_test` OK, 46/46 tests (ahora corridos desde
  `consultas_fact_django/tests`). Arranque real de más: `GET /login` → 200,
  `GET /salud` → 200, `GET /static/css/styles.css` → 200 (37.376 bytes) —
  confirma que Jinja2 y los estáticos sirven bien desde la nueva ubicación
  ANTES de borrar Flask (para poder diagnosticar con Flask todavía presente
  si algo hubiera fallado; no fue necesario).

### Fase C — Borrado (solo tras B en verde)
Borrado, con justificación (nada de esta lista aparecía como dependencia
viva de Django en el mapeo de la Fase A):
- `app.py` — exclusivo de Flask.
- `requirements.txt` — dependencias de Flask (`requirements-django.txt`
  sigue en la raíz).
- `crear_usuario.py` — CLI de Flask sobre `usuarios.py`; reemplazado por
  `importar_usuarios` + el admin de Django.
- `clientes.dat`+`.lock`, `usos.json`+`.lock`, `usuarios.json`+`.lock` — los
  3 archivos de datos originales, decisión explícita del usuario (tiene
  copias aparte; la app ya lee de Postgres desde la sesión anterior).
- 19 carpetas `__pycache__` (repo completo) — bytecode regenerable.

`importar_clientes`/`importar_usos`/`importar_usuarios` (Fase 2) **se
conservan** — código Django legítimo, sirven para re-importar desde una
copia si hiciera falta, aunque los archivos-origen ya no existan en este
repo.

**No se tocó** (no encaja en ninguna categoría autorizada): `CLAUDE.md`,
`PENDIENTES.md`, `PLAN_MIGRACION_DJANGO.md`, `context.md`,
`mockup_appconsultasfact.html`, `mockup_resumen_v2.html` (huérfanos —no los
usa ni Flask ni Django—, pero no son "exclusivo de Flask" ni sobrante en el
sentido pedido; quedan para que el usuario decida aparte), `.env`,
`.env.example`, `.gitignore`, `requirements-django.txt`.

### Cierre — verde final y arranque
`check` limpio, `smoke_test` OK, 46/46 tests, **0 `__pycache__` restantes en
todo el repo**. Arranque real final (`runserver`, detenido al terminar):
`GET /` → 302 a `/login`, `GET /login` → 200 (1.606 bytes), `GET /salud` →
200 con los 4 chequeos en `ok` (incluye Factory y Postgres). Sin tracebacks
ni warnings.

**Estructura final:** todo el código vive en `consultas_fact_django/`
(motor de cálculo, tests, plantillas, estáticos, apps, y el paquete
`legado/` para los comandos de importación). En la raíz del repo solo
quedan `.env`/`.env.example`, `.gitignore`, `requirements-django.txt` y
documentación — nada de Flask, nada de los archivos de datos originales.
`CLAUDE.md` actualizado en paralelo (sección "Estructura del proyecto"
nueva, más las referencias a `clientes.dat`/`usuarios.json`/`usos.json`/
`app.py` corregidas donde describían el estado local, distinguiendo
explícitamente de lo que sigue vigente en producción/Flask).

---

## Sesión "CSRF + legado/ + estado real de pendientes" — 26-ago-2026

Objetivo: (1) arreglar el CSRF que rompía el login, de forma correcta, sin
`@csrf_exempt`; (2) diagnosticar si `legado/` puede vaciarse; (3) estado real
de pendientes para cerrar el proceso local. Modo cuidadoso: sin cambios de
cálculo ni de diseño. Parte 1 (CSRF) — ver **D12** arriba (causa, fix,
verificación con login real, y el hallazgo adicional de
`session.usuario`/`rol`/`debe_cambiar` sin poblar, también corregido).

### Parte 2 — Diagnóstico de `legado/` (sin borrar ni mover nada)

| Archivo | Símbolos usados | Consumidor real | ¿Pura o con I/O? | Veredicto |
|---|---|---|---|---|
| `clientes.py` | `cargar_clientes`, `ClientesError` | `importar_clientes` (comando) | I/O (lee/descifra `clientes.dat`) | **Queda** — es exactamente el uso previsto para un comando de re-importación. |
| `clientes.py` | `normalizar_clientes` | `productos_clientes/views.py` (`admin_clientes_guardar`, vista **viva**, no un comando) | **Pura** — solo `str.split`/`strip`/`upper`, sin tocar disco | **Integrar** en `productos_clientes/` (la app que la consume en vivo) — no tiene sentido que una vista activa dependa de un módulo etiquetado "legado" para una función de validación de formulario. |
| `clientes.py` | `guardar_clientes`, `modificar_clientes` | **Nadie** (ningún import en todo `consultas_fact_django/`) | I/O | **Código muerto** dentro de Django — no se puede "eliminar legado/" mientras existan, pero no bloquean nada; se podrían quitar sin efecto (ver recomendación abajo). |
| `usos.py` | `cargar_usos`, `UsosError` | `importar_usos` (comando) | I/O (lee `usos.json`) | **Queda** — mismo caso que `cargar_clientes`. |
| `usos.py` | `sufijo_codigo` | `core/jinja2_env.py` (`uso_de_producto`, se llama en **cada render** que muestra la columna "Uso") | **Pura** — solo una regex | **Integrar** en `productos_uso/` (la app dueña de `UsoProducto`, el modelo con el que empareja) — mismo razonamiento que `normalizar_clientes`. |
| `usos.py` | `obtener_uso`, `guardar_usos`, `modificar_usos` | **Nadie** | I/O | **Código muerto** dentro de Django (eran el camino viejo antes de la migración a ORM de la sesión "fuente única de verdad" — `obtener_uso` ya no lo llama nadie). |
| `usuarios.py` | `cargar_usuarios` | `importar_usuarios` (comando) | I/O (lee `usuarios.json`) | **Queda** — mismo caso. Este archivo **no tiene ninguna función pura** usada en vivo, a diferencia de los otros dos. |
| `usuarios.py` | `guardar_usuarios`, `modificar_usuarios` | **Nadie** | I/O | **Código muerto** dentro de Django. |
| `clientes_precarga.json` | — (dato, no código) | Solo `clientes.py:_precarga()`, como semilla SI `clientes.dat` no existe | — | **No es un archivo-origen activo** — Postgres ya tiene los 38 clientes reales importados; esto es un respaldo histórico que solo se activaría si alguien corre `importar_clientes` sin haber restaurado antes una copia real de `clientes.dat` en `legado/`. **Trampa real a documentar:** en ese escenario, el comando "tiene éxito" silenciosamente pero importa la semilla vieja, no los datos reales actuales — no es obvio para quien lo corra. Mantener el archivo (dato real, no en la lista de borrado del usuario), pero con la advertencia explícita en el docstring/README. |

**Veredicto general: `legado/` NO se puede vaciar.** Los 3 comandos de
importación (`importar_clientes`/`importar_usos`/`importar_usuarios`) siguen
necesitando I/O de archivo real, y esa es precisamente su función
(re-importar desde una copia). Lo que SÍ se puede simplificar, cuando el
usuario decida (no ejecutado en esta sesión, es diagnóstico):
1. Mover `normalizar_clientes` → `productos_clientes/` y `sufijo_codigo` →
   `productos_uso/` (funciones puras, consumidas en vivo, no pertenecen
   conceptualmente a un paquete de "archivos heredados de Flask").
2. Opcionalmente, borrar `guardar_clientes`/`modificar_clientes` (en
   `clientes.py`), `obtener_uso`/`guardar_usos`/`modificar_usos` (en
   `usos.py`), `guardar_usuarios`/`modificar_usuarios` (en `usuarios.py`) —
   sin consumidor alguno en Django hoy. Bajo riesgo (no tienen caller), pero
   no se tocó porque el usuario pidió explícitamente solo el diagnóstico.
3. Documentar la trampa de `clientes_precarga.json` (arriba) para quien
   corra `importar_clientes` en el futuro sin restaurar `clientes.dat`
   primero.

### Parte 3 — Estado real de pendientes (clasificado)

**(a) Afecta el funcionamiento local AHORA:**
- Ninguno pendiente — los dos hallazgos reales de esta categoría (CSRF
  rompiendo el login, sesión sin poblar `usuario`/`rol`) se corrigieron en
  esta misma sesión (ver D12). `check`/`smoke_test`/46 tests en verde,
  login real verificado con HTTP real.

**(b) Solo relevante para el despliegue/cutover futuro (Fase 6/7) — NO
bloquea cerrar el proceso local:**
- **B3 — servidor de producción inalcanzable** desde esta sesión de
  desarrollo; bloquea solo la Fase 6 (desplegar), no nada local.
- **D13, mitad de escritura** — mientras Flask (producción) y Django
  convivan, cada uno escribe su propio storage sin resincronizar; hay que
  decidir uno de los 2 caminos descritos en D13 ANTES del cutover, no antes
  de seguir trabajando en local.
- **D9 — Django Admin sin decisión final** (¿se usa tal cual, personalizado,
  o se retiran los modelos y solo quedan las vistas propias `/admin/...`?)
  — hoy coexisten sin choque, es una decisión de pulido, no un bloqueo.
- **B2 — Tagslogic diferido** por decisión explícita del usuario, fuera de
  alcance hasta que se retome el módulo de producción en tiempo real.

**(c) Cosmético / decisión de negocio pendiente — no bloquea nada técnico:**
- **H1** — la leyenda de color (HTML y PDF) todavía muestra el umbral viejo
  (10%/15%) aunque el color ya pinta con 5%/10%. Bug de UI heredado de
  Flask, nunca corregido en ningún lado.
- **H2** — el parser de nota solo tiene 2 patrones; el "tercer fallback" que
  describe CLAUDE.md no existe en el código. Decisión pendiente: ¿corregir
  el texto de CLAUDE.md, o construir el fallback? Ninguna opción es
  urgente — el comportamiento actual es una red de seguridad deliberada
  (nota rara → "Sin cálculo" con alerta, no un cálculo silencioso erróneo).
- **`legado/`** — las 2 funciones puras que conviene reubicar y el código
  muerto sin consumidor (ver Parte 2 arriba). Limpieza de organización, cero
  impacto funcional.
- **3 ítems del "Roadmap heredado de CLAUDE.md"** (abajo) — backlog de
  negocio preexistente, no deuda de la migración; no forman parte de
  "cerrar el proceso de migración local".

### Cierre de esta sesión
`check` limpio, `smoke_test` OK, **46/46 tests OK** (verificado tanto antes
como después de los cambios). Login real verificado con `runserver` +
peticiones HTTP reales (no solo `django.test.Client`): CSRF correcto,
sesión con `usuario`/`rol` poblados, POST de consulta de órdenes con token
funcionando (200, resultados reales). Usuarios de prueba creados por ORM
para la verificación, borrados al terminar — solo quedan los 2 usuarios
reales (`admin`, `aproduccion`). No se tocó git/GitHub ni ningún servidor.

---

## Módulo nuevo "Consumo de órdenes" — 01-sep-2026

Nuevo módulo en el menú, debajo de "Cálculo de desperdicio". Mismo Factory,
mismas credenciales (`factory_db.conexion`), pero **sin filtro de
producto** (cualquier OP del rango de fechas) y **sin cálculo de
desperdicio ni filtrado de detalle** — lista lo que hay en Factory tal cual.

- Rutas: `/ordenes-consumo` (filtro), `/ordenes-consumo/consultar` (POST,
  listado de cabeceras), `/ordenes-consumo/ver/<op>` (GET JSON, detalle
  crudo). Vive dentro de la app `ordenes/` existente (`consultas.py`:
  `_construir_filtro_fechas`, `_consultar_cabeceras_rango`,
  `_detalle_crudo_orden`; `views.py`: `ordenes_consumo(_consultar/_ver)`).
- **Enrutamiento del detalle** reutiliza `_regla_desperdicio(cod)` (paquete
  de la Fase 0) solo para decidir la FUENTE (2B/2C → Kardex, todo lo demás
  → op1 — nunca hay "sin tabla conocida", `_regla_desperdicio` siempre cae
  a la regla general si el prefijo no está registrado). Sin aplicar
  ninguna de las condiciones que sí usa el cálculo (sin lista blanca
  Kardex, sin filtro `COD LIKE '2A0%'` en op1, sin fallback CANT1→CANT, sin
  parsear `DES`, sin excluir "PP FILM" — se ve todo tal cual existe).
- **Carga bajo demanda:** el listado inicial trae solo cabeceras (una sola
  consulta, sin N+1); el detalle de cada orden se pide por AJAX (`fetch`)
  solo la primera vez que se expande esa fila, y se cachea en el DOM
  (`data-cargado`) — decisión explícita para evitar el patrón N+1 ya
  documentado (~94s para 2.754 órdenes de un solo producto) ahora que no
  hay filtro de producto que acote el volumen.
- **Validado con Factory real:** `POST /ordenes-consumo/consultar` (junio
  2026, sin filtro) → 200, **2.577 órdenes**. `GET /ordenes-consumo/ver/436615`
  (2A02) → `fuente: "op1"`. `GET /ordenes-consumo/ver/462854` (farma) →
  `fuente: "kardex"`, `tabla_kardex: "KardexA"` (resuelta por `FECHA_T`,
  igual que en el cálculo). OP inexistente → 200 con `filas: []` (degrada
  seguro, no rompe). `check`/`smoke_test`/46 tests en verde.

**Riesgo de la v1 — RESUELTO (01-sep-2026):** el listado no tenía
paginación (~10 MB de HTML para 2.577 órdenes de junio-2026). Se agregó:

- **Filtro en vivo** (`#buscar-consumo`, por OP/código/nombre, mismo
  patrón `normaliza()` que ya usa `/ordenes-produccion`).
- **Contador "producto más frecuente"** (`ui.kpi`), recalculado sobre el
  subconjunto YA filtrado en cada tecleo.
- **Paginación por escala** (10/20/50/100 por página, botones tipo
  `.fpill`) con Anterior/Siguiente.

Rediseño clave: el backend YA NO renderiza las 2.577 filas en HTML —
`_consumo_data_json` (`ordenes/presentacion.py`, mismo patrón que
`_ordenes_data_json`) embebe las cabeceras como JSON compacto
(`ORDENES_DATA`) y **todo** (filtro, contador, paginación, y las filas de
cada página) lo arma JS en el cliente. El detalle real (op1/Kardex) sigue
cargándose aparte por AJAX solo al expandir una fila — sin cambios ahí.

**Validado con Factory real** (mismo filtro, junio-2026, 2.577 órdenes):
respuesta de **679 KB** (antes ~10,3 MB, ~15× más liviana). Lógica de
filtro/contador/paginación verificada aparte con Node.js sobre el
`ORDENES_DATA` real extraído de la página — contador coincide con un
cálculo manual independiente (`2C03007184`, 67 órdenes), filtro por OP y
por código dan los conteos exactos, paginación cuadra en los 4 tamaños
(suma de todas las páginas == total), y los casos borde (sin coincidencias,
conjunto vacío) no rompen. `check`/`smoke_test`/46 tests en verde.

### Consumo teórico vs. real (MASTER/MASTER1) — 02-sep-2026

Nueva base **EMP001_PROD** (mismo servidor/credenciales que Factory,
`factory_db.conexion.get_emp001_prod_connection()`, mismo patrón que
Tagslogic — solo cambia `DATABASE=`). Tablas `MASTER` (maestro de producto,
`LMIN` = tamaño de lote teórico) y `MASTER1` (BOM: por producto padre
`CODP`, cuánto `CANT` de cada componente `COD` corresponde a un lote de
`LMIN` unidades). Objetivo: comparar el consumo REAL de cada componente
(op1/Kardex, ya traído por `_detalle_crudo_orden`) contra el consumo
TEÓRICO que le correspondería según el BOM, escalado a la cantidad
realmente entregada de la OP.

**Fórmula** (`ordenes/consultas.py`, `_calcular_consumo_teorico`):
```
lotes_teoricos   = CANTE (OP) / LMIN (MASTER, por el código de la propia OP)
consumo_teorico  = lotes_teoricos × CANT (MASTER1, CODP=código OP, COD=componente)
% excedente      = (consumo_real − consumo_teorico) / consumo_teorico × 100
```
`% excedente` puede salir **negativo** (consumo real por debajo del
teórico) — se muestra tal cual, sin forzar a 0 (decisión explícita de
Rodrigo).

**Decisiones de negocio confirmadas con Rodrigo antes de implementar:**
- Se calcula **un % por componente**, no un agregado único por OP.
- La fila del detalle cuyo código coincide con el código de la propia OP
  (la que trae el campo `DES` en Kardex) se **excluye** — no es un
  componente consumido.
- Aplica a **todas las órdenes** del módulo, tanto op1 (extrusión) como
  Kardex (farma) — mismo criterio en ambas.
- Un componente sin fila en `MASTER1` se **excluye solo él** (queda con
  `CONSUMO_TEORICO`/`PCT_EXCEDENTE` en `null`), sin bloquear los demás ni la
  orden completa.
- "Consumo real" por componente reutiliza el MISMO criterio que ya usa el
  cálculo de desperdicio en cada tabla: op1 = CANT1 con fallback a CANT por
  fila; Kardex = CANT directo (Kardex no tiene CANT1).
- Degradación: si `EMP001_PROD` no responde, el detalle real (op1/Kardex)
  se sigue mostrando igual — `lotes_teoricos=None` con un `motivo_lotes`
  explicativo, sin romper la vista principal.

**Dónde se ve:** "Lotes teóricos" se agrega a la grilla de Cabecera del
acordeón (llega junto con el detalle, vía AJAX — no está en el dataset
liviano inicial). Cada fila de componente en la tabla de detalle gana 3
columnas nuevas: `Descripción (Master1)`, `Consumo teórico`, `% Excedente`.

**Validado con Factory real, caso de referencia de Rodrigo — OP 466143,
producto 2C01007609:** `MASTER` → `LMIN=500`; `lotes_teoricos = 9500/500 =
19` (coincide exacto). Componente `2B02007609`: `MASTER1.CANT=500` →
`consumo_teorico = 19×500 = 9500`; consumo real (Kardex) `10091` → `%
excedente = 6.22%` (coincide exacto con el cálculo manual de Rodrigo). La
fila con código igual al de la OP (la del campo `DES`) queda correctamente
excluida (`null`); el componente `6B010052_I` (sin fila en MASTER1) queda
correctamente excluido (`null`) sin afectar a los demás. Probado también
con 5 órdenes reales de extrusión (op1: 2A03/2A04) — sin errores, valores
coherentes (`LMIN` divide exacto en la mayoría, algún % de excedente
distinto de 0 donde el consumo real difiere del BOM). Probado end-to-end
por HTTP real (login + `GET /ordenes-consumo/ver/466143` + `POST
/ordenes-consumo/consultar`), JSON serializa sin errores (Decimal→float),
sintaxis del `<script>` renderizado validada con `node --check`.
`check`/`smoke_test`/46 tests en verde.

**Config nueva:** `.env`/`.env.example` — `EMP001_PROD_DB_NAME` (default
`EMP001_PROD`, mismo host/usuario/contraseña que `DB_*`).

### Ajustes de UI en el detalle — 02-sep-2026

Tres ajustes puntuales pedidos por Rodrigo sobre el acordeón de "Consumo de
órdenes" (`templates/ordenes_consumo_resultado.html`), sin tocar backend
(salvo lo indicado):

- **Columnas Documento/Componente/Vencimiento ocultas en AMBAS fuentes**
  (`COLUMNAS_OCULTAS = { kardex: ['DOC','CMP','VENCE'], op1: ['DOC','CMP','VENCE'] }`,
  filtro puramente visual en `tablaDetalleHtml()` — el backend sigue
  trayendo esas columnas igual, no se tocó `KARDEX_COLUMNAS`/
  `DETALLE_COLUMNAS` en `ordenes/consultas.py` para no afectar
  `_sumar_kardex_farmaceutico`, que reutiliza la misma consulta para el
  cálculo de desperdicio). Primer intento (mismo día) lo había limitado
  solo a Kardex por una lectura literal de "en las consultas que tienen
  KARDEX" — Rodrigo confirmó que el alcance real es el módulo completo
  "Consumo de órdenes" (ambas fuentes); corregido. `CMP`/`VENCE` en
  realidad nunca existieron en Kardex (`KARDEX_COLUMNAS` no las trae), asi
  que en esa fuente el cambio solo tiene efecto real sobre `DOC`.
- **Contador "producto más frecuente" eliminado** (KPI, función
  `actualizarProductoFrecuente` y sus 2 llamadas) — vuelve atrás la
  funcionalidad agregada el 01-sep-2026; el filtro en vivo y la paginación
  por escala se mantienen intactos.
- **Cabecera vs. Detalle real, más diferenciadas visualmente:** clases
  CSS NUEVAS `caja-cabecera` (tarjeta con fondo `--superficie` y borde
  `--borde` alrededor de la grilla de Cabecera) y `sec-label-detalle`
  (etiqueta "Detalle real..." en `--texto-2` y negrita) —
  `static/css/styles.css`. Deliberadamente NO se tocaron `.cabecera-grid`
  ni `.sec-label` (clases compartidas con `/ordenes-produccion`); solo se
  agregaron modificadores nuevos, aplicados únicamente desde el JS de este
  módulo.

**Validado por HTTP real:** `kpi-producto-frecuente`/`Producto más
frecuente`/`actualizarProductoFrecuente` ausentes de la página;
`COLUMNAS_OCULTAS`/`caja-cabecera`/`sec-label-detalle` presentes. Lógica de
filtrado de columnas verificada aparte en Node con los JSON reales de una
orden Kardex (466143: `DOC` oculto, `CONSUMO_TEORICO`/`PCT_EXCEDENTE`
visibles) y una orden op1 (466778: las 11 columnas, incluidas
`DOC`/`CMP`/`VENCE`, se mantienen). `check`/`smoke_test`/46 tests en verde.

**Corrección (mismo día):** el primer intento limitó el ocultamiento de
Documento/Componente/Vencimiento solo a Kardex; Rodrigo confirmó que el
alcance real es el módulo completo (ambas fuentes) — corregido y
reverificado por HTTP real.

### Botón "Excel" — 02-sep-2026

Nueva opción de exportación en "Consumo de órdenes", con un formato
PECULIAR pedido explícitamente por Rodrigo: **no es una fila por orden**
(como el Excel de "Cálculo de desperdicio") sino **una fila por cada ítem
de detalle real** (op1 o Kardex), con la cabecera de la OP **repetida** en
cada una. Una orden con 3 ítems de detalle genera 3 filas seguidas con la
misma cabecera.

- **3 campos nuevos de cabecera:** `LMP` (Materiales), `LMO` (Mano de
  obra), `LCF` (CF) + `Total` (suma de los 3) — **verificados como
  columnas reales/numéricas de la tabla `OP`** vía
  `INFORMATION_SCHEMA.COLUMNS` antes de usarlas (regla del proyecto: no
  asumir nombres de columna sin comprobarlos). Solo se agregaron a
  `CABECERA_COLUMNAS_EXPORT` (una constante NUEVA, aparte de
  `CABECERA_COLUMNAS`) — no se tocó el listado en pantalla ni el acordeón.
- **Decisiones de negocio confirmadas con Rodrigo antes de implementar:**
  el Excel NO incluye la comparación teórica (Lotes teóricos/Consumo
  teórico/% Excedente/Descripción Master1) — solo cabecera + detalle
  crudo, para no disparar miles de consultas extra a `EMP001_PROD` en
  rangos grandes; si a futuro se pide, se puede agregar aparte. Documento/
  Componente/Vencimiento SÍ van en el Excel (ocultarlas en pantalla fue
  solo un tema de espacio visual, no de excluir el dato — ver sección
  anterior). Una orden sin ningún ítem de detalle real se **omite** del
  archivo.
- **Rendimiento — mismo cuidado que el resto del módulo (sin filtro de
  producto, puede haber miles de órdenes en el rango):** `op1` se trae en
  UN solo lote de consultas `OP IN (...)` (`_fetch_por_ops_en_lotes`,
  igual que el resto del proyecto); Kardex se agrupa por la tabla resuelta
  según `FECHA_T` (Kardex/KardexA/Kardexhi) y se consulta en lotes de
  `OP_OC IN (...)` **por tabla** — nunca una consulta por orden
  (`_consultar_consumo_completo`, `ordenes/consultas.py`).
- **Formato del archivo:** una sola hoja, 24 columnas (unión de las
  columnas de op1 y Kardex — los campos que no aplican a la fuente de esa
  fila quedan en blanco, con una columna "Fuente" que indica cuál es).
  `_generar_excel_consumo` (`ordenes/exportacion.py`). Botón verde
  (`.btn-excel`, mismo patrón que `/ordenes-produccion`), formulario POST
  con `fecha_desde`/`fecha_hasta` ocultos hacia `/ordenes-consumo/exportar`.
- **Validado con Factory real** (25-31 ago-2026, ~693 órdenes en el rango):
  **~4.000 filas de detalle** generadas, ~650 OPs representadas, ~42
  omitidas correctamente (sin detalle real — cruzado contra
  `_detalle_crudo_orden` para una de ellas, OP 466563, confirmando 0
  filas). `Total = LMP+LMO+LCF` verificado. Mezcla real de ambas fuentes
  confirmada en el mismo archivo (ej. OP 466143 Kardex, OP 466639 op1) con
  los campos específicos de cada una en blanco donde no aplica. Descarga
  real por HTTP (login + POST) confirmada: `Content-Type`/
  `Content-Disposition` correctos, archivo abre con openpyxl.
  `check`/`smoke_test`/46 tests en verde.

**Corrección (mismo día) — Rodrigo pidió agregar Consumo teórico/%
Excedente al Excel** (la v1 los había dejado fuera a propósito, ver
decisión arriba, para no disparar miles de consultas a `EMP001_PROD`).
Agregados con la MISMA fórmula (`_consumo_teorico_y_pct`, extraída de
`_calcular_consumo_teorico` para que el cálculo de una sola orden y el
cálculo en lote NUNCA diverjan) pero resolviendo el problema de
rendimiento con **2 consultas en lote para TODO el export**, no una por
orden/componente: `_consultar_master_lote`/`_consultar_master1_lote`
(`ordenes/consultas.py`) traen MASTER y el BOM completo de MASTER1 para el
conjunto de códigos de producto ÚNICOS del rango (no por orden), y
`_anexar_consumo_teorico_lote` cruza todo en memoria. El Excel ahora tiene
**28 columnas** (antes 24): + "Lotes teóricos" (cabecera, después de
"Total") y + "Descripción (Master1)"/"Consumo teórico"/"% Excedente" (al
final, mismos campos que ya se ven al expandir una orden en pantalla).

**Validado — regresión + equivalencia lote/individual:** tras el refactor,
`_detalle_crudo_orden(466143)` sigue dando exactamente lo mismo que antes
(19 lotes teóricos, 6,22% para 2B02007609 — mismo caso de referencia de
siempre). Comparado además contra la versión en lote para la MISMA orden:
resultado idéntico. Cruce automático de **25 OPs al azar** (de 652 únicas
en el rango de prueba) entre `_detalle_crudo_orden` (individual) y
`_consultar_consumo_completo` (lote): **0 discrepancias** en
`LOTES_TEORICOS`/`CONSUMO_TEORICO`/`PCT_EXCEDENTE`, incluidas las
exclusiones (fila propia de la OP, componente sin `MASTER1`). Excel de
28 columnas verificado con openpyxl y por descarga HTTP real.
`check`/`smoke_test`/46 tests en verde.

### Nombre del código en el detalle (MASTER1.DESCRIP) — 04-sep-2026

Hallazgo de pruebas de usuario: el código del ítem de detalle (op1/Kardex)
no se entendía sin su nombre — ni op1 ni Kardex traen una columna de
descripción. `MASTER1.DESCRIP` (misma tabla ya usada para el consumo
teórico, base EMP001_PROD) sí la tiene, indexada por el mismo par
(CODP=código de la OP, COD=código del componente) que ya se consulta.
Reutilizada tal cual — no fue necesaria una consulta nueva.

- **Desacoplada del cálculo de consumo teórico:** antes, `DESCRIP_MASTER1`
  solo se llenaba cuando TAMBIÉN se podía calcular el % Excedente (mismo
  gate: consumo real > 0, lotes_teoricos disponible). Ahora se busca en
  `MASTER1` **siempre** que el código del componente sea distinto al de la
  propia OP, sin importar si el % se puede calcular — es solo para
  identificar qué es cada código. `CONSUMO_TEORICO`/`PCT_EXCEDENTE` siguen
  exigiendo TODAS las condiciones, sin cambios. Aplicado en ambas rutas
  (`_calcular_consumo_teorico` para una sola orden, `_anexar_consumo_teorico_lote`
  para el export) — la del lote no cuesta consultas extra (MASTER1 ya se
  trae completo por producto).
- **Posición — pegada a "Código", NO al final:** en pantalla (acordeón) y
  en el Excel, "Descripción del código" (antes rotulada "Descripción
  (Master1)", renombrada por claridad) va INMEDIATAMENTE después de la
  columna "Código (Detalle)" — separada del resto de la comparación
  teórica (Consumo teórico/% Excedente, que se quedan al final). En
  pantalla esto requirió reemplazar el orden de columnas "implícito"
  (`Object.keys(fila)`, dependía del orden de inserción del backend) por
  un orden EXPLÍCITO (`ORDEN_COLUMNAS_DETALLE`,
  `ordenes_consumo_resultado.html`) — más robusto a futuro. En el Excel
  fue solo reordenar/renombrar una columna (sigue siendo 28 columnas).
- **Validado:** regresión confirmada sobre el caso de referencia (OP
  466143 sigue dando 19 lotes / 6,22%). Desacople probado con 2 escenarios
  sintéticos usando datos reales de MASTER1 (código `2C01007609`/
  `6A040109_E`, nombre real "BOLSAS HDPE 50.8X63 CM..."): con `CANTE=0`
  (lotes_teoricos=None) y con consumo real=0 — en ambos casos el nombre
  aparece igual, mientras `CONSUMO_TEORICO` queda en `None`, confirmando
  que ya no dependen uno del otro. Orden de columnas en pantalla verificado
  con Node contra el JSON real de la OP 466143: `COD` en posición 1,
  `DESCRIP_MASTER1` en posición 2 (inmediatamente después). Excel
  verificado con openpyxl: columna 18 = "Descripción del código", justo
  después de columna 17 "Código (Detalle)". `check`/`smoke_test`/46 tests
  en verde.

**Corrección (04-sep-2026) — MASTER1.DESCRIP resultó insuficiente,
cambiado por JOIN contra MAESTRO:** Rodrigo verificó en producción que
`MASTER1.DESCRIP` viene **vacío** para la mayoría de códigos reales (5/5
componentes de la OP 466639 sin descripción) y encontró que la tabla
**`MAESTRO`** (catálogo general de productos) SÍ trae el nombre
consistentemente, filtrando por `COD` → campo `NOM`. Dato clave: `MAESTRO`
vive en **Factory (EMP001_INV)**, la MISMA base que `OP`/`op1`/`Kardex` —
no en `EMP001_PROD` (donde están MASTER/MASTER1). Esto permite resolver el
nombre con un **JOIN dentro de la misma consulta** (misma conexión, sin
round-trip adicional), en vez de una consulta aparte a otra base.

- **Implementación:** `DETALLE_COLUMNAS_CON_NOMBRE`/`KARDEX_COLUMNAS_CON_NOMBRE`
  (`ordenes/consultas.py`) — mismas columnas de siempre + `MAESTRO.NOM AS
  NOMBRE_COMPONENTE`, con `LEFT JOIN MAESTRO ON MAESTRO.COD = <alias>.COD`
  (alias de tabla obligatorio: `MAESTRO` también tiene una columna `COD`,
  ambigua sin calificar). Constantes **nuevas y separadas** de
  `DETALLE_COLUMNAS`/`KARDEX_COLUMNAS` — esas dos siguen intactas y las
  sigue usando tal cual `_consultar_ordenes` (Cálculo de desperdicio, el
  módulo protegido) y `_consultar_kardex_op` (compartida con
  `_sumar_kardex_farmaceutico`, el cálculo real) — CERO cambios ahí.
  Aplicado en las 4 consultas de detalle de "Consumo de órdenes":
  `_detalle_crudo_orden` (op1 y Kardex, una sola orden) y
  `_consultar_consumo_completo` (ambas, en lote — mismo troceo por OPs/
  OP_OC ya existente, el JOIN no cambia la estrategia de lotes).
- **`DESCRIP_MASTER1`/`MASTER1.DESCRIP` retirados por completo** — ya no
  se consulta ese campo (columna quitada de `MASTER1_COLUMNAS`, ahora solo
  `CODP, COD, CANT`). El nombre ahora es **completamente independiente**
  de `_calcular_consumo_teorico`/`_anexar_consumo_teorico_lote`: llega ya
  resuelto en la fila cruda (`NOMBRE_COMPONENTE`), ni siquiera depende de
  que EMP001_PROD esté disponible.
- **Validado con el caso EXACTO reportado por Rodrigo** (OP 466639, 5
  componentes): los 5 códigos (`2C07007718`, `6A010101_E`, `6B020037_I`,
  `6A050022_E`, `6A050105_E`) ahora traen su nombre real (ej. "PP BOLSA
  250mL OSCARNET", "CAJA # 3 IMPRESA 372X372X305 MM."), confirmado en
  `_detalle_crudo_orden`, en el export en lote y en el Excel real
  (columna "Descripción del código"). Regresión: OP 466143 sigue en 19
  lotes/6,22% — y de regalo, el componente `2B02007609` (antes con
  descripción vacía vía MASTER1) ahora también trae nombre real ("COLA
  800mL DILUYENTE MAREK"). Cruce automático de 25 OPs al azar entre
  `_detalle_crudo_orden` y `_consultar_consumo_completo`: 0 discrepancias
  en `NOMBRE_COMPONENTE`. Probado por HTTP real (AJAX + descarga de
  Excel). `check`/`smoke_test`/46 tests en verde.

### Overlay "Generando archivo Excel…" — 04-sep-2026

Mismo patrón visual que el overlay de "Consultando…" de
`ordenes_consumo.html` (`.overlay`/`.overlay-card`/`.spinner`, ya
definidas en `styles.css` — nada de CSS nuevo), aplicado ahora al botón
"Exportar Excel" del resultado.

- **Diferencia clave que obligó a NO copiar tal cual el patrón:** el
  overlay de "Consultando…" se oculta con el evento `pageshow` porque esa
  consulta navega a una página nueva. La descarga del Excel es un adjunto
  (`Content-Disposition: attachment`) -- el navegador NO navega, se queda
  en la misma página, así que `pageshow` nunca dispara ahí y el overlay
  se quedaría pegado. Se resolvió convirtiendo el formulario a un POST por
  `fetch()` (en vez del submit nativo del `<form>`): el overlay se cierra
  justo cuando el archivo YA llegó (blob listo, en `.finally()`), y la
  descarga se dispara manualmente con un `<a download>` temporal
  (nombre de archivo tomado del header real `Content-Disposition` de la
  respuesta, con `consumo_ordenes.xlsx` como resguardo si no matchea).
- **Validado:** `check` limpio; página real (HTTP, login real) confirma
  presencia de `#overlay-excel`, el texto "Generando archivo Excel", el
  formulario `#form-exportar-excel` y el listener JS
  (`formExportarExcel`). Sintaxis del `<script>` extraído validada con
  `node --check`. Regex de extracción del nombre de archivo probada
  aparte contra el header real ya observado en pruebas anteriores
  (`attachment; filename="consumo_ordenes_20260902_1627.xlsx"` →
  extrae `consumo_ordenes_20260902_1627.xlsx` correctamente). No se tocó
  el backend del export (`ordenes_consumo_exportar`) -- mismo
  `check`/`smoke_test`/46 tests en verde.

### Fix — componente repartido en varios ítems (% Excedente distorsionado) — 04-sep-2026

Hallazgo de Rodrigo, con caso real: **OP 466634, producto 3C01003733**.
El componente `2C01003733` aparece en **3 ítems del detalle** (mismo
código, distinto `LOTE`/movimiento: `3733-36H10`=48.000,
`3733-36H27`=48.000, `3733-36H28`=19.000 — total real 115.000). El % de
excedente se calculaba **por ítem individual**, comparando cada cantidad
PARCIAL contra el consumo teórico TOTAL (115.000, que no cambia porque
depende solo de `lotes_teoricos`/MASTER1, no de cuántos ítems tenga el
componente) — resultado: `-58,26 % / -58,26 % / -83,48 %`, un % sin
sentido de negocio (aparenta un excedente enorme cuando en realidad, al
sumar los 3 ítems, el consumo real 115.000 coincide EXACTO con el
teórico 115.000 → 0 %).

- **Fix:** antes de calcular "% Excedente", se suma el consumo real de
  TODOS los ítems que comparten el mismo código de componente **dentro de
  la misma OP** (`consumo_real_por_componente` en
  `_calcular_consumo_teorico`; `consumo_real_por_op_componente`, con
  clave `(OP, código)` para no mezclar órdenes distintas, en
  `_anexar_consumo_teorico_lote`) — esa suma es la que se compara contra
  "Consumo teórico", NO el valor de cada ítem por separado. "Consumo
  teórico" no cambió (ya era correcto: constante por componente,
  independiente del número de ítems). El gate "consumo real <= 0 →
  excluir" ahora se evalúa sobre la suma del grupo, no por ítem — un ítem
  con cantidad 0 dentro de un grupo con consumo positivo ya no queda
  huérfano con estado distinto al resto de su mismo código.
- **Validado con el caso EXACTO reportado:** las 3 filas de `2C01003733`
  ahora dan **0 %** (antes -58,26/-58,26/-83,48), con "Consumo teórico"
  igual a 115.000 en las 3 (verificado independientemente: 48.000+48.000+
  19.000 = 115.000 = lotes_teoricos(230) × MASTER1.CANT(500)). Confirmado
  en `_detalle_crudo_orden` (acordeón), en `_consultar_consumo_completo`
  (Excel) y por HTTP real. Las demás filas de la MISMA orden sin código
  repetido (`6B020037_I`, `6A050022_E`, `6A050105_E`) no cambiaron.
  Regresión: OP 466143 (caso de referencia de siempre, sin duplicados)
  sigue en 19 lotes/6,22 %, sin cambios. Cruce automático individual vs.
  lote sobre 25 OPs al azar + la propia 466634: 0 discrepancias.
  `check`/`smoke_test`/46 tests en verde.

### Columnas de costo: LMP/LMO/LCF → CMP/CMO/CCF — 07-sep-2026

Rodrigo pidió cambiar las columnas de costo usadas en la consulta del
Excel de `LMP`/`LMO`/`LCF` a `CMP`/`CMO`/`CCF`, manteniendo el Total
(suma de las 3) igual. Antes de tocar nada se verificó con
`INFORMATION_SCHEMA` + 5 órdenes reales: `CMP`/`CMO`/`CCF` SÍ existen como
columnas numéricas reales en `OP`, y son **exactamente iguales** a
`LMP`/`LMO`/`LCF` en los 5 casos probados (columnas gemelas) — el cambio
es un simple alias, no una fórmula distinta.

**Detalle importante que evitó un bug:** `CMP` YA estaba siendo usado en
`CABECERA_COLUMNAS` (columna compartida con TODO el resto de la app,
mostrada como "Componente (OP)"). Pedir `CMP` de nuevo en
`CABECERA_COLUMNAS_EXPORT` habría duplicado esa columna en el mismo
`SELECT` (mismo nombre dos veces), y `_fetch_dicts` arma el dict con
`dict(zip(columnas, fila))` -- una columna duplicada se pisa a sí misma
silenciosamente. Se resolvió reutilizando el valor de `CMP` YA traído por
`CABECERA_COLUMNAS` (para "Materiales") en vez de pedirlo dos veces;
`CABECERA_COLUMNAS_EXPORT` ahora solo agrega `CMO, CCF` (las 2 que
faltaban). "Componente (OP)" y "Materiales (CMP)" muestran a propósito el
mismo valor -- son la misma columna de Factory, no un error.

- **Cambios:** `CABECERA_COLUMNAS_EXPORT` (`ordenes/consultas.py`) ahora
  es `CABECERA_COLUMNAS + ", CMO, CCF"` (antes `+ ", LMP, LMO, LCF"`);
  `_consultar_consumo_completo` calcula `TOTAL_COSTO = CMP+CMO+CCF`;
  encabezados del Excel renombrados a "Materiales (CMP)"/"Mano de obra
  (CMO)"/"CF (CCF)" (`ordenes/exportacion.py`). `LMP`/`LMO`/`LCF` ya NO
  se consultan (columnas redundantes retiradas, no se piden 6 campos de
  costo para usar solo 3).
- **Validado:** mismas 4 órdenes de siempre (466142/466143/466639/466634)
  con `Total` idéntico al de antes del cambio (ej. 466143 → 6.569.968,
  mismo valor con `CMP+CMO+CCF` que antes con `LMP+LMO+LCF`). Confirmado
  que `LMP`/`LMO`/`LCF` ya no aparecen en la cabecera. Excel verificado
  con openpyxl y por descarga HTTP real (columnas 11-13 renombradas
  correctamente). `check`/`smoke_test`/46 tests en verde.

### Excel de "Consumo de órdenes": quitar columnas "Componente" duplicadas — 07-sep-2026

Rodrigo notó que el Excel traía dos columnas llamadas "Componente"
("Componente (OP)" en la cabecera y "Componente (Detalle)" en el
detalle op1) que mostraban el mismo campo `CMP` ya visible como
"Materiales (CMP)" -- sin aportar información nueva. Pidió quitarlas.

- **Alcance:** solo el Excel (`_generar_excel_consumo`,
  `ordenes/exportacion.py`). No se tocó la pantalla ni la consulta
  (`ordenes/consultas.py`) -- `CMP` sigue siendo necesario ahí para el
  cálculo de "Materiales (CMP)" y para el detalle en pantalla.
- **Cambios:** se quitaron del Excel las columnas "Componente (OP)"
  (cabecera, valor `cab.get("CMP")`) y "Componente (Detalle)" (detalle
  op1, valor `det.get("CMP")`, ya era `None` en Kardex). El reporte pasó
  de 28 a 26 columnas; se recalcularon los índices de formato de fecha
  (`COL_FECHA_I`/`COL_FECHA_T`: 8/9 → 7/8) y de "% Excedente"
  (`COL_PCT_EXCEDENTE`: 28 → 26), y el arreglo de anchos de columna.
- **Validado:** generado el Excel con datos reales (4.245 filas, rango
  25-31 ago 2026) y leído con openpyxl -- 26 encabezados, ninguno dice
  "Componente", "Materiales (CMP)" se conserva, y las columnas de fecha
  y "% Excedente" siguen formateadas en su posición correcta (7, 8 y 26
  respectivamente). `check`/`smoke_test`/46 tests en verde.

### Rediseño de la pantalla de login — 07-sep-2026

Rodrigo pidió llevar el mockup `mockup_login_consultas_factory.html` (raíz
del repo, solo referencia visual, no se ejecuta) a la plantilla real,
colores/layout/iconos/ilustración incluidos. Cambio exclusivamente de
presentación -- no se tocó `cuentas/views.py` (hashing, roles, sesión).

- **Decisión clave:** `templates/login.html` dejó de extender
  `base_auth.html` y pasó a ser un HTML standalone (su propio
  `<!DOCTYPE>`/`<head>`/`<body>`) que reproduce el mockup con Jinja2
  (`url_for`, `csrf_input`, `{% if error %}`). Motivo: `cambiar_password.html`
  también extiende `base_auth.html` y NO era parte de este rediseño --
  tocar `base_auth.html` habría cambiado su apariencia sin que se pidiera.
  `base_auth.html`/`cambiar_password.html` quedaron intactos, confirmado
  por HTTP real (ver Validado).
- **Campos/flujo sin cambios:** el formulario sigue usando `name="usuario"`/
  `name="password"`, método POST a `{{ url_for('login') }}` y
  `{{ csrf_input }}` -- los mismos que ya esperaba `login_view`
  (`cuentas/views.py`). El error de credenciales inválidas se muestra en
  `.login-error-msg` (antes `.alert-error`) vía el mismo context var
  `error` que ya pasaba la vista. No existía ningún "¿olvidaste tu
  contraseña?" que quitar (verificado por grep, cero resultados).
- **Assets:** Tabler Icons vía CDN (`cdnjs.cloudflare.com/.../tabler-icons`,
  misma versión que el mockup) -- nueva, no existía en el proyecto antes
  de este cambio (ninguna otra plantilla la usa). Inter ya se cargaba en
  `base.html`/`base_auth.html`; como `login.html` ya no extiende ninguno
  de los dos, se reusó el mismo `<link>` (mismos pesos 400-800) en vez de
  duplicar uno nuevo con menos pesos como tenía el mockup.
- **CSS:** clases nuevas en `static/css/styles.css`, TODAS prefijadas
  `login-` (`.login-card`, `.login-brand-panel`, `.login-field`, etc.) --
  el resto de la app ya usa `.field`/`.field-label` (macros.html) con un
  layout distinto (columna, sin ícono/borde); reusar esos nombres habría
  chocado. El mensaje de error reusa los mismos colores que `.alert-error`
  (`#FCECE8`/`#9A3520`), NO la escala verde/amber/naranja de % de
  desperdicio (esa mide un resultado calculado, no un error de
  credenciales -- ver CLAUDE.md). Colores de marca/ilustración vía los
  tokens existentes (`--primario`, `--texto-*`, etc.); se agregaron 2
  tokens nuevos (`--login-ilust-1/2`) solo para los círculos decorativos
  de la ilustración, sin uso fuera de ahí.
- **Responsive (decisión documentada):** bajo 760px se OCULTA el panel de
  ilustración (decorativo) y el panel de formulario pasa a ocupar el
  ancho completo -- el login sigue siendo 100% usable, solo se pierde el
  adorno visual. Ver comentario en `styles.css` junto al `@media`.
- **Validado con HTTP real** (servidor de pruebas local, usuarios
  temporales creados y borrados al final):
  - GET `/login` sin sesión → 200, estructura nueva presente
    (`login-card`, `login-field`, `login-btn-submit`), campos
    `name="usuario"`/`name="password"` y `csrfmiddlewaretoken` presentes.
  - POST con credenciales inválidas → 401 (sin cambio), mensaje "Usuario o
    contraseña incorrectos." visible dentro de `.login-error-msg`, diseño
    intacto.
  - POST con usuario real válido (`debe_cambiar=False`) → 302 a `/`,
    sesión con `session.usuario`/`session.rol` correctos (verificado en
    `base.html`: avatar, nombre y rol "Consulta" visibles).
  - POST con usuario real válido (`debe_cambiar=True`) → 302 a
    `/cambiar-password`; esa página siguió sirviendo `cambiar_password.html`
    (título "Cambiar contraseña — Consultas Fact", clase `auth-card`,
    banner "Debes establecer...") -- flujo y plantilla sin regresión.
  - `manage.py check` / `smoke_test` / 46 tests unitarios en verde.
- **No verificado con navegador real** (sin herramienta de automatización
  de navegador disponible en esta sesión): el toggle del ojo (JS plano,
  mismo patrón exacto que el mockup, solo con ids/clases renombrados) se
  validó por revisión de código, no por click real en un navegador --
  si Rodrigo nota algo raro en el toggle, revisar ahí primero.

### Fix — 2 regresiones reportadas por Rodrigo tras el rediseño del login — 07-sep-2026

1. **Ícono del ojo invisible (y en realidad TODOS los íconos Tabler de la
   página).** Causa raíz: el `<link>` copiado tal cual del mockup apuntaba
   a `tabler-icons/2.44.0/iconfont/tabler-icons.min.css` -- verificado con
   `Invoke-WebRequest` que esa URL da **404** (esa versión no existe en
   cdnjs; consultado `api.cdnjs.com/libraries/tabler-icons`, las
   versiones reales son 1.x y 3.x, nunca 2.x, y desde 3.x el CSS vive en
   la raíz del paquete, no en una carpeta `iconfont/`). Sin el `@font-face`
   cargado, NINGÚN ícono `ti-*` se veía (el del ojo se notó primero por
   ser el único interactivo). El JS del toggle nunca estuvo roto -- el
   ícono sobre el que hacía clic simplemente no se veía.
   - **Fix:** `<link>` actualizado a
     `tabler-icons/3.46.0/tabler-icons.min.css` (versión real, confirmada
     200 OK, con la fuente `.woff2` también verificada alcanzable, y los
     mismos nombres de clase `ti`/`ti-eye`/`ti-eye-off`/`ti-user`/etc. que
     ya usa la plantilla -- no hubo que tocar el HTML, solo la URL).
2. **Glow cuadrado y desalineado al enfocar "Usuario".** Causa raíz: una
   regla GLOBAL ya existente (`static/css/styles.css` línea ~327,
   `input[type="text"]:focus, input[type="password"]:focus { box-shadow:
   0 0 0 3px rgba(79,70,229,.15); ... }`, usada por `.input` de
   `macros.html` en el resto de la app) matchea también los `<input>` del
   login por su atributo `type` -- mismo problema con la regla base
   (no-focus) que agrega `padding: 9px 11px`. El wrapper `.login-field` sí
   pintaba su borde índigo limpio (`:focus-within`), pero el input de
   adentro sumaba su propio box-shadow cuadrado encima -- de ahí el efecto
   "doble borde desalineado".
   - **Fix:** NO se tocó la regla compartida (la usan otras pantallas).
     Se agregó `.login-field input` (reset total: sin borde/padding/
     radius/box-shadow propios) y `.login-field input:focus` (misma
     especificidad que la regla global -- `(0,2,1)` ambas -- pero
     definida después en el archivo, así gana por orden de aparición).
     Único indicador de foco que queda: el borde de `.login-field` vía
     `:focus-within`.
   - **De paso** (pedido explícito): fix de autofill de Chrome
     (`:-webkit-autofill` con `-webkit-box-shadow` inset color superficie
     + `-webkit-text-fill-color` + `transition` de delay largo) para que
     el navegador no pinte su propio fondo por encima del campo al
     autocompletar usuario/contraseña.
- **Validado por HTTP real:** GET `/login` devuelve el `<link>` nuevo
  (`tabler-icons/3.46.0/...`, 200 confirmado); el CSS servido por Django
  contiene `.login-field input:focus { border: none; outline: none;
  box-shadow: none; }` y las reglas de `-webkit-autofill`.
  `check`/`smoke_test`/46 tests en verde.
- **No verificado con clic real en Chrome** (mismo límite de la sesión
  anterior, sin herramienta de automatización de navegador): la
  especificidad CSS se calculó y confirmó a mano (ambas reglas en
  `(0,2,1)`, la de `.login-field` definida después → gana), y la URL del
  CDN se confirmó alcanzable con fuente incluida -- pero no hay captura
  de pantalla real de esta sesión. Si el glow persiste o el autofill se
  ve distinto en la práctica, revisar primero si el navegador de Rodrigo
  cachea el `styles.css`/CSS del CDN viejo (recargar sin caché).

### Autoalojar Tabler Icons + Inter en el login (quitar dependencia de CDN) — 07-sep-2026

Rodrigo pidió bajar la dependencia de CDN externo del login (Tabler Icons
+ Inter) a `static/vendor/`, referenciarlos vía `{% static %}`/`url_for`,
y confirmar si Tabler Icons se usa en algún otro lado. Pidió puntualmente
la versión "2.44.0" de Tabler Icons -- **esa versión nunca existió** (es
la que traía el mockup original y dio 404, ver el fix de la sesión
anterior); lo que el login sirve realmente desde ese fix es **3.46.0**,
así que se autoalojó esa versión real, no la 2.44.0 inexistente.

- **Confirmado por grep en todo `consultas_fact_django/`:** Tabler Icons
  (`cdnjs.cloudflare.com`/clases `ti`/`ti-*`) solo se usa en `login.html`
  -- ninguna otra plantilla depende de él. `fonts.googleapis.com`/
  `fonts.gstatic.com` sí se usa en 2 lugares más (`base.html` y
  `base_auth.html`) -- **fuera de alcance de este pedido** (el pedido fue
  puntualmente sobre el login), se dejaron sin tocar; ambas plantillas
  siguen cargando Inter desde Google Fonts CDN como antes.
- **Tabler Icons (`static/vendor/tabler-icons/`):** se descargó
  `tabler-icons.min.css` (211 KB, tal cual, incluye los ~5900 íconos del
  paquete -- no se recorta a mano, eso requeriría un paso de build que
  viola "sin build de frontend") + `fonts/tabler-icons.woff2` (452 KB,
  el único formato de fuente que se autoalojó). Se editó el bloque
  `@font-face` del CSS para apuntar solo a ese `.woff2` local, quitando
  las referencias a `.woff`/`.ttf` que no se descargaron (esos formatos
  son para navegadores muy antiguos, no relevantes acá; sin esto habrían
  quedado como referencias muertas, aunque inofensivas porque ningún
  navegador moderno llega a pedirlas). Mismos nombres de clase
  (`ti`/`ti-eye`/`ti-eye-off`/etc.) -- no hizo falta tocar `login.html`
  para los íconos.
- **Inter (`static/vendor/inter/`):** se autoalojó SOLO el subset "latin"
  (pesos 400/500) de `fonts.googleapis.com/css2?family=Inter:wght@400;500`
  -- ese subset cubre U+0000-00FF (con algunos extras), que incluye TODOS
  los caracteres de español (á é í ó ú ñ Ñ ¿ ¡, Latin-1 Supplement) --
  verificado explícitamente, no asumido. Hallazgo al extraer las URLs:
  Google sirve el MISMO archivo `.woff2` (una fuente variable) para los
  pesos 400 y 500 del subset latin -- confirmado programáticamente (no a
  simple vista, las URLs son casi idénticas), así que solo hizo falta
  descargar 1 archivo (`inter-latin.woff2`, 48 KB) y escribir un
  `inter.css` de mano con 2 bloques `@font-face` (400/500) que apuntan al
  mismo archivo, igual que hace Google -- no es una fuente completa
  (sin cyrillic/greek/vietnamese, que esta UI nunca renderiza).
- **`login.html`:** los 3 `<link>` de cabecera (Tabler CDN + 2 de Google
  Fonts) se reemplazaron por 3 `<link>` a `{{ url_for('static',
  filename='vendor/...') }}` + el `styles.css` de siempre. Confirmado por
  grep que no queda ningún `cdnjs.cloudflare.com`/`fonts.googleapis.com`/
  `fonts.gstatic.com` en la plantilla.
- **`collectstatic` no aplica a este proyecto:** documentado en
  `deploy/_futuro_despliegue/RUNBOOK_FASE6.md` ("no hace falta
  collectstatic") -- `STATIC_ROOT` nunca se configuró a propósito, tanto
  el dev server como Nginx en producción sirven directo desde
  `STATICFILES_DIRS` (`static/` en la raíz), sin copia intermedia. Se
  validó el resultado equivalente (los 4 archivos nuevos sirven bien) con
  el dev server, que es como esta app ya funciona hoy.
- **Validado por HTTP real:** GET `/login` devuelve los 3 `<link>` nuevos,
  los 4 archivos (`tabler-icons.min.css`, `fonts/tabler-icons.woff2`,
  `inter.css`, `inter-latin.woff2`) responden 200 desde
  `/static/vendor/...`. `check`/`smoke_test`/46 tests en verde.
- **No verificado con "Network" real de Chrome sin conexión** (sin
  herramienta de navegador en esta sesión): se confirmó por HTTP directo
  que la plantilla ya no referencia ningún host externo y que los 4
  archivos autoalojados responden 200 -- equivalente a "cero peticiones
  externas", pero no hay una captura real del panel Network. Si Rodrigo
  prueba offline y algo no carga, revisar primero caché del navegador con
  los `<link>` viejos del CDN.

### CEN + Clase OP/Prod + Tamaño en "Consumo de órdenes" — 16-sep-2026

Rodrigo (tras pruebas de Ing. Rodrigo Peña) pidió 4 campos nuevos para el
módulo "Consumo de órdenes": CEN (centro de costos) visible en pantalla y
en el Excel, y 3 columnas nuevas solo para el Excel (Clase OP, Tamaño,
Clase Prod). Antes de tocar nada se verificó con datos reales: `CEN`
existe como `CHAR(4)` en `OP` (ej. `'F2  '`, `'I3  '`, requiere
`.strip()`), y se revisaron ~40 nombres de producto reales para diseñar
el extractor de "Tamaño" -- el formato NO es uniforme (`100mL`, `250 mL`
con espacio, `2000ML` mayúscula, `100ML`), de ahí un regex
case-insensitive con espacio opcional. Se confirmó que no hay falsos
positivos con "mm" (milímetros, aparece en nombres de manga/lay flat).

- **Riesgo evitado:** `CABECERA_COLUMNAS` (la consulta de cabecera) es
  COMPARTIDA con `_consultar_ordenes` (Cálculo de desperdicio, módulo
  protegido). Se creó `CABECERA_COLUMNAS_CONSUMO = CABECERA_COLUMNAS +
  ", CEN"` -- una constante NUEVA y separada (mismo patrón que
  `DETALLE_COLUMNAS_CON_NOMBRE` para el JOIN de MAESTRO) -- y
  `CABECERA_COLUMNAS_EXPORT` ahora se construye sobre esta, no sobre la
  original. `_consultar_ordenes` sigue usando `CABECERA_COLUMNAS` tal
  cual, sin CEN -- confirmado por grep que es el único uso restante.
- **CEN en pantalla:** `_consultar_cabeceras_rango` y `_detalle_crudo_orden`
  (`ordenes/consultas.py`) ahora usan `CABECERA_COLUMNAS_CONSUMO`;
  `_consumo_data_json` (`ordenes/presentacion.py`) agrega `"CEN"`
  (stripped); `ordenes_consumo_resultado.html` agrega `CEN` a
  `ETIQUETAS`/`CABECERA_ORDEN` -- se ve en el grid de cabecera al
  expandir una orden (mismo lugar que "Componente"/"Nota"), NO se agregó
  como columna de la tabla principal (mismo criterio que el resto de
  campos de cabecera que no son OP/Código/Nombre/Cantidad/Fechas).
- **4 columnas del Excel** (`_consultar_consumo_completo`/
  `_generar_excel_consumo`): "Clase OP" (4 primeros caracteres de
  `cab.COD`) inmediatamente antes de "Código"; "Tamaño"
  (`_extraer_tamano_ml(cab.NOM)`) y "CEN" pegados después de "Nombre";
  "Clase Prod" (4 primeros caracteres de `det.COD`, el producto que se
  CONSUME) inmediatamente antes de "Código (Detalle)". El reporte pasó
  de 26 a 30 columnas; se recalcularon `COL_FECHA_I`/`COL_FECHA_T`
  (10/11) y `COL_PCT_EXCEDENTE` (30), y el arreglo de anchos.
- **Validado con datos reales** (rango 25-31 ago 2026, 693 cabeceras,
  4.245 filas de detalle): CEN sin vacíos en la muestra (ej. OP 466639 →
  `'EM'`); ejemplo real OP 466639/COD `3C07007718`/NOM `"PP BOLSA 250mL
  OSCARNET"` → Clase OP `"3C07"`, Tamaño `"250ml"` (extraído
  correctamente), CEN `"EM"`; detalle COD `"6B020037_I"` → Clase Prod
  `"6B02"` (confirma que el corte a 4 caracteres funciona igual con
  códigos de detalle que traen sufijo). Excel verificado con openpyxl
  (30 columnas, orden y posiciones exactas). CEN confirmado también por
  HTTP real en el JSON embebido de la pantalla (`"CEN": "EM"`).
  `check`/`smoke_test`/46 tests en verde.

### "Suma producto" — visualizar el componente repartido en varias filas — 16-sep-2026

Rodrigo Peña probó la orden real **OP 466602**: el componente
`2B02006350` aparece en 2 ítems de detalle (11200 y 246), ya sumados
correctamente para el % Excedente (2,2 % en ambas filas, fix del
04-sep) -- pero visualmente no se entendía que ese 2,2 % viniera de esa
suma. Pidió: en la fila del ítem de MAYOR cantidad, mostrar el TOTAL con
el desglose de los sumandos en letra chica y color (pantalla); en Excel,
una columna nueva "Suma producto" con el total solo en esa fila.

- **Generalizado a N repeticiones** (confirmado con Rodrigo), no solo
  pares: cualquier cantidad de filas de un mismo componente dentro de la
  misma orden se suma en la de mayor cantidad, con el desglose completo.
- **Alcance:** solo aplica a componentes que SÍ tienen % Excedente
  calculado (mismas condiciones de siempre: no autorreferencia, con
  MASTER1, con lotes_teóricos) -- confirmado con el propio ejemplo de
  Rodrigo: `2C01006350` también se repite en esa OP pero es
  autorreferencia (código de la propia OP), sigue sin "Suma producto" ni
  % Excedente, sin cambios.
- **Cambios (`ordenes/consultas.py`):** nueva función compartida
  `_marcar_suma_producto(grupos)`, llamada desde `_calcular_consumo_teorico`
  (pantalla, una orden) y `_anexar_consumo_teorico_lote` (Excel, en lote)
  -- mismo patrón que ya usan para no duplicar la fórmula. Agrega
  `SUMA_PRODUCTO_TOTAL`/`SUMA_PRODUCTO_DESGLOSE` (None si no aplica) a
  cada fila/registro.
- **Pantalla (`ordenes_consumo_resultado.html`):** `celdaDetalle` ahora
  recibe la fila completa; cuando la columna es "Cantidad" y
  `SUMA_PRODUCTO_TOTAL` no es null, muestra el total y, debajo, en 10px,
  el desglose "(11200 + 246)" -- color naranja si `PCT_EXCEDENTE > 0`
  (hubo excedente), verde si `<= 0`. Es un criterio propio, NO la escala
  verde/amber/naranja de % de desperdicio (esa mide otra cosa, ver
  CLAUDE.md) -- decisión de diseño ante la ambigüedad de "verde o
  naranja" del pedido original, documentada aquí por si Rodrigo prefiere
  otro criterio.
- **Excel (`ordenes/exportacion.py`):** columna "Suma producto" nueva,
  pegada justo después de "Cantidad (Detalle)" (antes de "Documento").
  El reporte pasó de 30 a 31 columnas; `COL_PCT_EXCEDENTE` recalculado a
  31 (`COL_FECHA_I`/`COL_FECHA_T` sin cambio, van antes de la inserción).
- **Validado con el caso real exacto** (OP 466602, 9 filas de detalle):
  fila principal (CANT=11200) → `SUMA_PRODUCTO_TOTAL=11446`,
  `SUMA_PRODUCTO_DESGLOSE=[11200, 246]`; fila secundaria (CANT=246) →
  sin total (None), igual que antes. Confirmado en las 2 rutas
  (`_detalle_crudo_orden` y `_consultar_consumo_completo`/Excel, 31
  columnas, posición exacta) y por HTTP real
  (`/ordenes-consumo/ver/466602`, JSON con `SUMA_PRODUCTO_TOTAL: 11446.0`
  en una sola de las 9 filas). `check`/`smoke_test`/46 tests en verde.
- **No verificado visualmente en navegador** (sin herramienta de
  automatización de navegador en esta sesión): el color/tamaño del
  desglose se confirmó por HTML/CSS servido, no por captura real -- si
  Rodrigo quiere otro color o tamaño, es un ajuste de una sola línea en
  `celdaDetalle`/`.suma-producto` (`styles.css`).

### "DES (Nota)" en el Excel de "Consumo de órdenes" — 16-sep-2026

Rodrigo pidió una columna nueva en el Excel para el campo `DES` de
Kardex, con un pedido escrito ambiguo (contradicción literal: "no se
debe mostrar en la cabecera de la OP pero no en el detalle"). Antes de
programar se confirmó por 3 preguntas puntuales: es el campo `DES` de
Kardex (no NOTA), solo cuenta cuando trae una nota REAL tipo "DES X ..."
(no un número de referencia como "50909", caso real OP 466602), y el
único cambio es en Excel -- la pantalla queda exactamente igual.

- **Reutilizado, no reinventado:** `_es_fila_desperdicio` (patrón `^DES\s*X`,
  `calculo_desperdicio/kardex.py`) YA estaba importado en
  `ordenes/consultas.py` (usado por el módulo protegido) -- se reutilizó
  tal cual para detectar la nota real, sin duplicar el regex.
- **Cambio (`_consultar_consumo_completo`):** por cada OP, se recorren
  TODOS sus ítems de detalle buscando un `DES` que matchee el patrón; el
  valor (o los valores, si hay más de una nota DISTINTA en la misma
  orden -- caso no visto en la muestra real pero no se descarta
  silenciosamente, se listan separados por " | ") se guarda en
  `cab.DES_NOTA`, a nivel de CABECERA (se repite igual en cada fila de la
  orden, mismo criterio que CEN/Clase OP/Tamaño). op1 no tiene campo
  `DES` -- queda `None` automáticamente, sin caso especial.
- **Excel (`_generar_excel_consumo`):** columna "DES (Nota)" nueva,
  pegada justo después de "Cant. Entregada" (antes de "Cant. Merma") --
  nombre deliberadamente distinto de la columna "DES" ya existente más
  adelante (el DES crudo por ítem, sin cambios) para no confundirlas. El
  reporte pasó de 31 a 32 columnas; `COL_FECHA_I`/`COL_FECHA_T`/
  `COL_PCT_EXCEDENTE` recalculados (11/12/32).
- **Pantalla: CERO cambios**, confirmado -- `_detalle_crudo_orden` (ruta
  del acordeón en pantalla) no trae `DES_NOTA` en ninguna fila ni en la
  cabecera; el DES crudo por ítem se sigue viendo exactamente igual que
  antes en el detalle.
- **Validado con el caso real exacto** (OP 466602, 9 filas): `DES_NOTA` =
  `"DES X 246 UN X VARIOS"` (deduplicada, aunque 2 de las 9 filas traen
  esa misma nota) en las 9 filas del Excel; el resto de filas con `DES`
  = "50909" (referencia, no nota) correctamente NO cuentan para
  `DES_NOTA`. Confirmado también con una orden op1 real → `DES_NOTA =
  None`, sin romper nada. `check`/`smoke_test`/46 tests en verde.

### Consolidación de componentes repetidos en el Excel — 07-oct-2026

Reporte de usuario: en el Excel de "Consumo de órdenes" aparecen filas que
se perciben como duplicadas cuando una OP consume el mismo componente
"cambiando algunas cosas". Pedido: dejar **una sola fila con el dato
consumido y una sola con el dato de MASTER**. Se pidió analizar antes de
ejecutar.

**Diagnóstico (solo lectura, rango real 25-ago a 30-sep-2026, 24.376 filas):**

- **Descartado que fuera un bug del `LEFT JOIN MAESTRO`** (sospecha
  inicial, por el cambio del 04-sep): `MAESTRO.COD` **es único**
  (10.144 filas / 10.144 códigos) y la prueba empírica sobre 400 órdenes
  dio **exactamente las mismas 2.405 filas con y sin el JOIN**. El JOIN no
  multiplica nada.
- **Los duplicados son del DATO REAL de Factory**, de dos tipos:
  - **(a) mismo componente en varios lotes/movimientos** — 170 de 286
    grupos en la muestra de `op1`. Ej. OP 466016 / `2B05007480`: 37.882
    (lote 7480-36H23) + 282.118 (lote 7480-36H24). Ambas son consumo real.
  - **(b) fila "fantasma"**: `CANT=0`, `CANT1=0`, sin `LOTE`, `DOC` =
    número de la propia OP — 116 de 286 en `op1`, pero **solo 13 de las
    24.376 filas del Excel** (la mayoría de esas órdenes son 2B/2C y su
    detalle sale de Kardex, no de `op1`).
- **Peso del problema:** 24.376 filas → **20.501 pares (OP, componente)
  únicos** = **3.875 filas de más (15,9 %)**, 3.286 componentes repetidos.
- **Costo de consolidar (medido):** entre filas del mismo componente,
  `VMP` difiere en el 78 % de los grupos, `DOC` en el 66 %, `DES` en el
  64 %, `LOTE` en el 29 %, `CMP`/`CANT1`/`VENCE` en 298/273/62. Consolidar
  **pierde ese detalle a propósito**.

**Decisiones confirmadas con el usuario antes de implementar:**
1. Sobrevive la fila de **mayor consumo real**; los campos que difieren se
   conservan **los de esa fila** (se descartó concatenarlos o vaciarlos).
2. **Solo el Excel.** La pantalla (acordeón, `_detalle_crudo_orden`) sigue
   mostrando el detalle crudo tal cual, útil para auditar.
3. El hallazgo de `MASTER1` ambiguo (abajo) se deja **documentado**, sin
   tocar el cálculo.

**Cambio:** `_consolidar_componentes_repetidos(filas_export)`, nueva en
`ordenes/consultas.py`, llamada al final de `_consultar_consumo_completo`
**después** de `_anexar_consumo_teorico_lote` — el % Excedente ya se
calculaba sobre la SUMA del componente (fix del 04-sep), así que
consolidar no cambia ningún número, solo colapsa filas que ya compartían
el mismo resultado. "DES (Nota)" también queda resuelto antes, recorriendo
todos los ítems. "Cantidad (Detalle)" pasa a ser la suma del consumo real
del grupo (mismo `_consumo_real_fila` de siempre); "Cantidad 1" se suma
aparte. Preserva el orden original. `ordenes/exportacion.py` **no se tocó**.

**Validado con datos reales:**
- Rango completo: **20.517 filas, 0 componentes repetidos**, filas == pares
  únicos.
- OP 469818 / `2B11007480` (220.000 + 120.000): queda **1 fila con 340.000**,
  lote `7480-36I28` (el de la fila mayor), Consumo teórico 340.000, 0 %.
- OP 466602 / `2B02006350` (caso del reporte anterior, 11.200 + 246): queda
  **1 fila con 11.446**, % Excedente **sigue en 2,2**.
- Regresión OP 466143 / `2B02007609`: **19 lotes teóricos / 6,22 %**, sin
  cambio.
- **Pantalla sin tocar**, confirmado: `_detalle_crudo_orden(466602)` y
  `(469818)` siguen devolviendo las 2 filas de cada componente.
- Excel real: 32 columnas, 20.517 filas. `check`/`smoke_test`/46 tests en
  verde.

**Efecto colateral a decidir:** con la consolidación, "Cantidad (Detalle)"
y **"Suma producto" muestran ahora el MISMO valor** en las filas que antes
estaban repartidas (ej. 340.000 en ambas) — esa columna quedó redundante.
Opciones: quitarla, o convertirla en el desglose (`"220000 + 120000"`,
como se ve en pantalla). **Pendiente de decisión del usuario**, no se tocó
porque fue un pedido explícito suyo del 16-sep.

### CORRECCIÓN — "Consumo de órdenes" lee `op1` también en 2B/2C (13-dic-2026)

**Reemplaza** el criterio de la consolidación de arriba (la función
`_consolidar_componentes_repetidos` se **eliminó**, nunca llegó a commit).

**Reporte de usuario:** la OP 473625 mostraba `6A040109_E` dos veces (64 +
64) y el ERP una sola (128). Revisando la OP 474992 contra capturas del ERP
aparecieron consumos hasta ×3 (`2A04008592`: 7.041 en la app vs 2.347 en el
ERP; `% Excedente` 253,6 % vs 17,87 % real).

**Causa (verificada con datos reales):** para 2B/2C el módulo leía Kardex, que
trae **un renglón por movimiento de bodega**: salida (`SAL…`), devolución
(`ENT…`, tipos 5035/9208/9217) y salida nueva. Se sumaban las tres como
consumo. El ERP muestra `op1` (neto, una fila por código + lote).

**Decisión (usuario):** el detalle de "Consumo de órdenes" (pantalla y Excel)
sale de `op1` para **todas** las órdenes, igual que el ERP.

**Evidencia que sustenta el diseño (nov-2026):**
- `op1` no tiene ningún grupo (OP, código, lote) repetido (0 en 9.664
  filas) → **no se consolida nada**; colapsar por código fusionaría lotes que
  el ERP muestra separados.
- En farma `CANT1` no es confiable (935 filas con `CANT1`≠`CANT`; 3.223 con
  `CANT1`=0 y `CANT`>0) y el ERP muestra `CANT` → nueva fuente
  `FUENTE_OP1_FARMA` (`"op1_farma"`): detalle de `op1`, consumo real =
  `CANT` directo. Órdenes no farma: sin cambio (`CANT1` con fallback a `CANT`).
- Comparación `op1` vs Kardex neto (restando `ENT…`) por (código, lote): 496
  de 496 pares coinciden. Solo en `op1`: 195 filas, todas con cantidad 0 (el
  ERP también las lista). Solo en Kardex: el producto terminado de la OP (no
  es consumo) y 4 con neto 0.

**Qué cambió:** `ordenes/consultas.py` (`_consultar_consumo_completo`,
`_detalle_crudo_orden`, `FUENTE_OP1_FARMA`), plantilla
`ordenes_consumo_resultado.html` (columnas ocultas para `op1_farma` y textos).
Kardex se sigue consultando **solo** para "DES (Nota)" del Excel (op1 no tiene
DES). Se pierden, para 2B/2C en este módulo, las columnas VMP y DES por ítem.
El cálculo de desperdicio (`_consultar_ordenes`, motor, Kardex farma) **no se
tocó**.

**Validado contra Factory real:** OP 473625 → una fila de 128; OP 474992 →
las 14 filas coinciden con las capturas del ERP (354 de `6B020036_I`, 200 y
2.147 de `2A04008592`, filas en 0 de `M1242`/`M1270`); 40 órdenes 2A
idénticas a HEAD; Excel 25–30-nov: `DES (Nota)` idéntico (147 vs 147), 0
órdenes perdidas, 10 que antes se omitían ahora aparecen; componentes con
`% Excedente` >300 %: 41 → 19, >100 %: 231 → 168. 46 tests en verde.

**Observación pendiente (no se tocó):** en farma algunos componentes de
empaque (ej. `6A040109_E`, `6A040110_E`) muestran `CANT` = 2 × `CANT1` y por
eso un `% Excedente` de 100 % exacto contra MASTER1. Puede ser un tema de
unidad/factor en MASTER1 o del teórico; se deja para revisar aparte.

**Ajuste posterior (13-dic-2026) — "Suma producto" también para los no
repetidos (solo Excel):** por pedido de negocio ("por temas de análisis"), los
componentes que aparecen una sola vez en la OP también llevan su cantidad en
"Suma producto" (`_completar_suma_producto_unicos`, llamada solo desde
`_consultar_consumo_completo`; la pantalla no cambia). Los repetidos conservan
la regla: total en la fila de mayor cantidad, el resto vacío. Se excluyen el
código vacío y la fila del propio producto de la OP. Validado (Excel 25–30-nov,
2.867 filas): 2.275 únicos con valor correcto, 280 repetidos sin cambio, nada
más cambió. Quedan 3 grupos repetidos sin total porque su % Excedente no se
pudo calcular (regla original de `_marcar_suma_producto`).

### REDISEÑO — "Consumo de órdenes" como comparativo consumo vs teórico (14-dic-2026, rama `develop`)

**Pedido:** la pantalla anterior (lista + acordeón de una orden a la vez) no
sirve para analizar. Objetivo: revisión **masiva** de consumo real vs teórico
(MASTER/MASTER1) y exceso, para detectar teóricos mal definidos ("siempre se
pasa") o consumos a reducir. Antes se hacía a mano con el Excel y "Suma producto".

**Qué hay ahora** (`ordenes_consumo_resultado.html`, reescrita):
- **KPIs en conteos** (órdenes, componentes, los que se pasan ≥ 5 %, sin teórico):
  NO se suman cantidades entre componentes (unidades distintas: kg, m, m², UN).
- **Pestaña "Por orden":** cabecera compacta (OP, producto, CEN, fechas,
  entregada, lotes teóricos) y la tabla de componentes (consumo total, teórico,
  diferencia, % exceso; los lotes se ven como sub-filas cuando hay más de uno).
- **Pestaña "Por producto":** agregado de todas las órdenes del rango; % **ponderado**
  Σ consumo ÷ Σ teórico (mismo código = misma unidad), cuántas órdenes se pasan,
  orden por columna, mínimo de órdenes (1/3/5/10, por defecto 3) y clic en una
  fila para ver sus órdenes.
- **Filtros:** búsqueda (OP, producto, CEN, código/nombre de componente) y
  nivel (Con exceso / ≥ 5 % / ≥ 10 % / Sin teórico). Escala de color de la app
  (verde < 5, ámbar 5-10, naranja ≥ 10); % < 0 usa el teal ("por debajo").

**Backend:** `_comparativo_por_orden` (`ordenes/consultas.py`) agrupa la salida de
`_consultar_consumo_completo` (misma del Excel: no recalcula teórico ni %, así que
pantalla y Excel no discrepan). `op1.UD` se agrega al detalle (unidad). La vista
`ordenes_consumo_consultar` embebe el dataset como JSON y JS hace el resto.
Excel, `ordenes_consumo_ver` y el cálculo de desperdicio no cambiaron.

**Límites conocidos:**
- Rango máximo **62 días** en pantalla (`MAX_DIAS_COMPARATIVO`): un mes = 2.363 órdenes,
  ~3 MB de JSON, 5-9 s. El Excel no tiene tope. El filtro es por FECHA_I.
- Se omiten las órdenes sin ningún ítem de detalle (igual que el Excel).
- Solo se ven componentes que tienen fila en op1: un componente del BOM (MASTER1)
  que **no** se consumió no aparece, y el teórico de un componente con consumo 0
  no se calcula (se muestra "—"). Posible mejora.
- Fix incluido: en las rutas de error la plantilla ya no serializa `ordenes_data`
  (antes un `TypeError` ocultaba el error real, p. ej. Factory sin conexión).

**Hallazgo que la pantalla ya deja ver (nov-2026, 27-nov):** `6A040110_E` (bolsas) se
pasa ≈ 100 % en 12 de 12 órdenes, y los tubos `2A040…` ≈ 147-150 % en todas;
sospecha: teórico/factor de unidad en MASTER1. Pendiente de validar con producción.

### PENDIENTE — `MASTER1` con `CANT` ambiguo para el mismo par (hallazgo 07-oct-2026)

Encontrado al revisar la parte de "una sola fila con el dato de MASTER".
**No es una regresión: es un problema preexistente que nadie había visto.**

- `MASTER1` tiene **7.114 pares (CODP, COD) repetidos**; de esos, **2.378
  traen un `CANT` DISTINTO entre sí** (los otros 4.736 repiten el mismo
  valor, inofensivo).
- Hoy `_consultar_master1_lote`/`_consultar_master1` se quedan con **la
  primera fila que devuelva SQL Server, SIN `ORDER BY`** → **el valor
  elegido no es determinista**: el mismo reporte puede dar "Consumo
  teórico" y "% Excedente" distintos entre dos ejecuciones.
- **311 de esos pares ambiguos SE USAN** en el rango 25-ago a 30-sep.
  Ejemplos reales:
  - `2C01007347` / `2A04003600` → `CANT` puede ser **13,5 o 20,0** (26 filas)
  - `2A08015981` / `M1106` → **7 valores**, de 35,19 a 41,99 (32 filas)
  - `2D01011962` / `M810` → 0,032 o 0,048 (23 filas)

**Decisión del usuario:** dejarlo documentado por ahora y **consultar con
Producción cuál es el `CANT` correcto** antes de tocar el cálculo. No se
modificó nada. Cuando se retome, las opciones son: (a) fijar un `ORDER BY`
explícito para que al menos sea reproducible —sin resolver cuál es el valor
correcto—, (b) un criterio de negocio (el mayor, el más reciente, …), o
(c) marcar esas filas como ambiguas en el reporte.

---

## Roadmap heredado de CLAUDE.md (no relacionado con la migración en sí, pero vigente)

- Regla ANULA en farma: pendiente de decisión aparte.
- Sub-consulta de segunda etapa para colas (2B01/2B02): bloqueado, sin campo en Factory que ubique la orden productora del lote.
- Categorización completa de bolsas y colas: pendiente, más allá de la clasificación Automático/Semi ya implementada.
