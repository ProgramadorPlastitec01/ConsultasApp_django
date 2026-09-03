# CLAUDE.md — Consultas Fact (Módulo de Cálculo de Desperdicio)

Instrucciones para trabajar en este repositorio. Léelas antes de hacer cambios.

---

## Qué es este proyecto

App **Django** (Python) que automatiza el cálculo del **% de desperdicio** de las órdenes de producción del ERP **Factory**. Es una **interfaz gráfica de consulta y cálculo de solo lectura** sobre Factory — no es un sistema con datos propios. Empresa: **PLASTITEC**, área de Tecnología de Información. Usuario principal: Administración de Producción (Rodrigo Peña Muñoz).

Todo (UI, mensajes, código de cara al usuario, commits) va en **español**.

> **Nota de migración:** este repositorio migró de Flask a Django + PostgreSQL — ver `PLAN_MIGRACION_DJANGO.md` (plan por fases) y `PENDIENTES.md` (estado real, decisiones y validaciones de cada fase). La migración local está completa y validada con datos reales: el proyecto vive por completo dentro de `consultas_fact_django/` (motor de cálculo, tests, plantillas y estáticos incluidos — ver "Estructura del proyecto" más abajo), sin ningún archivo de Flask. **El servidor de producción (172.16.2.240) sigue sirviendo la versión Flask** — el corte real (desplegar y apagar Flask) no se ha ejecutado todavía (bloqueado por falta de acceso de red al servidor desde la sesión de desarrollo, ver PENDIENTES.md). Este documento describe la lógica de negocio (vigente para ambos, mientras convivan) y la estructura de código del proyecto Django actual.

---

## Estructura del proyecto (post-consolidación)

Todo vive dentro de `consultas_fact_django/` — proyecto Django autocontenido, sin ninguna dependencia de código fuera de esa carpeta salvo `.env` (raíz del repo, nunca versionado):

```
consultas_fact_django/
├── manage.py
├── calculo_desperdicio/   motor de cálculo puro (Fase 0), framework-agnóstico, con sus tests
├── tests/                 suite de 46 tests de calculo_desperdicio (unittest, sin dependencias nuevas)
├── legado/                clientes.py/usos.py/usuarios.py originales de Flask, TAL CUAL — usados
│                          SOLO por importar_clientes/importar_usos/importar_usuarios (Fase 2),
│                          para re-importar desde una copia si hiciera falta. Ya no son el
│                          camino normal de lectura/escritura (ver Persistencia más abajo).
├── templates/, static/    plantillas Jinja2 y CSS/JS, reutilizados tal cual desde Flask
├── config/                settings, urls, wsgi/asgi
├── core/, factory_db/, cuentas/, productos_clientes/, productos_uso/, ordenes/   apps Django
└── deploy/_futuro_despliegue/   material para cuando se retome el despliegue (no aplica en local)
```

En la raíz del repo (fuera de `consultas_fact_django/`) solo quedan: `.env`/`.env.example`, `.gitignore`, `requirements-django.txt`, y documentación (`CLAUDE.md`, `PENDIENTES.md`, `PLAN_MIGRACION_DJANGO.md`, `context.md`). **No hay ningún archivo de Flask ni archivo de datos original** (`app.py`, `requirements.txt`, `crear_usuario.py`, `clientes.dat`, `usuarios.json`, `usos.json` — todos borrados; ver PENDIENTES.md para la sesión que hizo este cambio).

---

## Reglas críticas (NO romper)

1. **Solo lectura sobre Factory.** Nunca INSERT/UPDATE/DELETE contra la base del ERP. Todas las consultas son de lectura.
2. **Consultas SIEMPRE parametrizadas** (marcadores `?`, nunca concatenar valores en el SQL). Aplica también a filtros `LIKE`, a las tablas Kardex, y al troceo por lotes (ver Infraestructura).
3. **Sin dependencias nuevas** salvo autorización explícita. La única dependencia especial ya aprobada es `cryptography` (para el cifrado de clientes). No añadir frameworks ni build steps.
4. **Sin build de frontend.** CSS plano con variables CSS (design tokens) + JS inline + Jinja2. Nada de Tailwind/Node/compilación.
5. **No exponer secretos.** Credenciales y claves viven en `.env` (no versionado, en la raíz del repo — el único archivo que sigue fuera de `consultas_fact_django/` a propósito). Nunca hardcodear claves. `.gitignore` cubre `.env`, entorno virtual, y los nombres de archivo de datos heredados de Flask (`clientes.dat`, `usuarios.json`, `usos.json` — ya no existen en este repo, la fuente de verdad es PostgreSQL, pero el patrón se conserva por si los comandos de importación legado los recrean).
6. **No romper lo que funciona.** Cálculo, tabs (Resultado/Análisis/Resumen), Excel, PDF, login/roles, gestión de usuarios/clientes/usos, filtros dinámicos y clasificación Automático/Semi deben seguir operativos tras cualquier cambio.
7. **Modo cuidadoso en cambios de cálculo:** implementar de forma aislada, luego VALIDAR con un caso conocido y reportar antes/después (incluyendo el impacto en el ponderado agregado), y confirmar que lo demás no cambió. No dar por cerrado sin validación.
8. **No asumir patrones de datos sin verificarlos.** Varias decisiones de este proyecto se revirtieron al comparar el campo correcto con evidencia real (ver fallback CANT1→CANT en 2A02). Antes de descartar o aceptar un fallback/regla nueva, verificar con una muestra real de Factory, no con memoria de un diagnóstico anterior.

---

## Convenciones de código

- **Idioma:** español en UI, mensajes de error, etiquetas y comentarios de cara al negocio.
- **Nombres internos:** no renombrar rutas/funciones existentes por estética (p. ej. la ruta interna sigue siendo `/ordenes-produccion` aunque el módulo se muestre como "Cálculo de desperdicio").
- **Persistencia:** PostgreSQL vía el ORM de Django — única fuente de verdad. Usuarios → `cuentas.Usuario`; clientes → `productos_clientes.ProductoCliente` (cifrado por fila, ver sección Clientes); usos → `productos_uso.UsoProducto`. Los módulos originales de Flask (`clientes.py`, `usos.py`, `usuarios.py` — portalocker + escritura atómica, `usos.py` espejo de `clientes.py` sin la capa Fernet) se conservan TAL CUAL dentro de `consultas_fact_django/legado/`, usados solo por los comandos `importar_clientes`/`importar_usos`/`importar_usuarios` (Fase 2) para re-importar desde una copia de los archivos originales si hiciera falta — ya no son el camino normal de lectura/escritura.
- **Diseño / design tokens** (definidos en `:root` de la hoja de estilos; referenciar SIEMPRE, no hardcodear colores):
  - Primario `#4F46E5`, primario oscuro `#4338CA`/`#3730A3`, primario suave `#EEF0FE`.
  - Fondo `#FBFBFC`, superficie `#FFFFFF`, borde `#EAEBEF`.
  - Texto `#141519`, texto-2 `#5C6270`, texto-3 `#9296A1`.
  - Tipografía **Inter**; números de KPI en peso 800 con `tabular-nums`. Sin serif.
  - Botones: **Excel = verde `#1D6F42`**, **PDF = rojo `#C8322B`**, resto índigo primario.
  - Badges de filtro agrupados por color (no reusar la escala de nivel de desperdicio para esto): **teal** = resultado calculado (Con/Sin desperdicio), **gris/slate** = ausencia de dato o clasificación (Sin cálculo, Sin clasificar, badge "Anulada"), **violeta** = clasificación de proceso (Automático/Semi-automático).
- **Escala de color del % de desperdicio** (verde/ámbar/naranja) — **ACTUALIZADA**:
  - **Verde `#0E9F6E`** → `0 % – 5 %` (aceptable)
  - **Ámbar `#E8A317`** (texto `#A67908`) → `5 % – 10 %` (atención)
  - **Naranja `#F07A1E`** (texto `#D9631A`) → `≥ 10 %` (alto)

---

## Lógica de negocio del cálculo (núcleo — tratar con máximo cuidado)

### Principio general
- **% siempre PONDERADO**, en todos los niveles (orden, producto, mes, cliente, KPI): `% = Σ(numerador) / Σ(denominador) × 100`. **Nunca** promedio simple de porcentajes.
- Cada regla de cálculo expone `num_ponderado` y `den_ponderado`, de modo que un grupo (p. ej. por mes) pueda mezclar métodos y siga siendo `Σnum / Σden × 100`.
- El ponderado se calcula **solo sobre órdenes con `tiene_calculo=True`**; el consumo de órdenes "Sin cálculo" NO entra al denominador.
- **Conteo por construcción — 4 categorías, no 3:** `Todas = Con desperdicio (%>0) + Sin desperdicio (%=0, con cálculo) + Sin cálculo (sin base de datos)`. "Sin desperdicio" es una categoría de **presentación** (0% ya calculado, consumo real sin desperdicio); "Sin cálculo" es un **hueco de dato** (sin base para calcular, o excluido explícitamente como las anuladas). No confundirlas ni recombinarlas.

### Arquitectura de reglas por producto
`REGLAS_DESPERDICIO_POR_PRODUCTO` + `_regla_desperdicio(cod)` / `_calcular_desperdicio_producto`. Prefijo sin regla → regla general. **Para agregar un producto con cálculo distinto, registrar una entrada por prefijo; no reescribir las demás reglas.**

### Prefijos de producto consultables
`2A02, 2A03, 2A04, 2A05, 2A06, 2A10` (regla general/especial) y `2B01, 2B02, 2C01, 2C02, 2C03, 2C07, 2C34` (farmacéutico, Kardex). Prefijo inválido → mensaje de validación y no ejecutar.

### Regla GENERAL — por NOTA (manga 2A03, ducto 2A04, película 2A10, etc.)

**Parser de nota** (`_parse_desperdicio_nota` / `_parse_desperdicio_valor_unidad`), tolerante a variantes reales de captura:
- Token `DES` o `DS` (con `\b`, borde de palabra).
- La "X" que sigue al token es **opcional** (`"DES 58 KG X"` → 58).
- El número tolera espacio alrededor del separador decimal (`"DES X 45 .5 KG X"` → 45,5).
- Unidad genérica, tolera variantes/typos (`"DES X 27.5 KHG X"` → 27,5).
- Fallback final sin unidad ni "X" de cierre (`".../DES X 231.79"` → 231,79), con protección explícita para no confundir el número con una dimensión.
- Casos de referencia que NO deben romperse: `"DES X 325 KG X"` → 325 · `"DS X 613.69 K"` → 613,69.
> El problema de fondo de formatos inconsistentes se resolvió también por vía **administrativa**: gerencia estandarizó cómo el personal de planta debe registrar el desperdicio en Factory. No perseguir cada variante nueva a ciegas — si reaparece, confirmar primero si es un caso de captura a corregir en origen.

**Consumo (denominador):** suma del detalle op1 con `COD LIKE '2A0%' OR COD LIKE '2A62%'` (filtro ÚNICO para todos; NO crear consumo por producto). **Fallback CANT1→CANT por fila:** si `CANT1=0` pero `CANT>0` en la misma fila, usar `CANT`. Confirmado seguro con evidencia real (344 de 344 filas normales de op1 tienen `CANT == CANT1` exacto) — el dato existe, solo que a veces no se captura en `CANT1`.

**Clasificación cuando hay consumo > 0** (orden de evaluación, de arriba hacia abajo):
1. Consumo (tras fallback) `≤ 0` → **Sin cálculo**.
2. Nota contiene `"ANULA*"` → **excluida del ponderado** (ver Regla ANULA abajo).
3. Nota contiene `DES`/`DS` seguido de un valor tipo **dimensión** (ej. `"DES X 150*16.5"`) → **0% real** (confirmado por negocio: es un error de captura — una medida de rollo, no desperdicio — NO se parsea como valor).
4. Nota vacía/solo espacios, o con texto que NO menciona desperdicio (ej. `"CONS F 18101"`, `"ROLLOS 150*16.5"`) → **0% real** (`num=0, den=consumo`).
5. Nota con token `DES`/`DS` presente pero el valor no logra parsearse (ni vacío, ni dimensión) → **Sin cálculo**, marcado para revisión (red de seguridad: puede esconder desperdicio real mal escrito, caso histórico `"DS X 613.69"`).
6. Nota con `DES`/`DS` que sí parsea → `% = valor / consumo × 100`.

`% = valor_nota / consumo × 100`.

### Regla ESPECIAL — compuesto 2A02 (mezcla/peletizado), por DIFERENCIA
- Producido = **CANTE** (cantidad entregada, cabecera OP).
- Consumido = suma del detalle **`2A01%`** (mezcla). **Fallback CANT1→CANT por fila**, igual criterio que la regla general: confirmado seguro con evidencia real (1.046 de 1.046 filas "normales genuinas", excluyendo anuladas, tienen `CANT == CANT1` exacto). Respaldado además por conocimiento de negocio: el proceso de mezcla/peletizado genera naturalmente muy poco desperdicio, por eso `CANT1≈CANTE` es lo esperado, no sospechoso.
  > Nota histórica: este fallback se descartó una primera vez comparando `CANT` contra `CANTE` (resultó igual en 5/5 casos, lo cual parecía indicar que `CANT` era solo una copia de `CANTE`). La comparación correcta —`CANT` contra `CANT1`, misma fila— dio el resultado opuesto y es la que se implementó. **Lección:** comparar siempre el campo candidato contra el campo que reemplaza directamente, no contra un tercero.
- Desperdicio = Consumido − Entregado.
- **% = Desperdicio / Entregado × 100** (denominador = ENTREGADO).
- Validación de referencia: **OP 436615 → 2,87 %** (3.672,40 − 3.570 = 102,40; 102,40/3.570).
- Casos límite: CANTE=0 sin nota de anulación → sin cálculo; CANTE=0 con nota "ANULA" → excluida del ponderado (ver Regla ANULA); consumido<entregado → 0 %; sin filas 2A01 → sin cálculo.

### Regla ANULA — órdenes anuladas (regla general + 2A02)
- **Decisión de negocio:** una orden con NOTA que contiene `"ANULA*"` (anulada por error operativo: centro de costos, consumo, digitación, cantidad, "no se produce", etc.) representa **AUSENCIA de producción real**, no una observación válida de "0 % de desperdicio". Se **EXCLUYE del ponderado** (`tiene_calculo=False`, `num_ponderado`/`den_ponderado=None`, queda en "Sin cálculo") — NO se cuenta como 0 % real, porque eso diluiría el % agregado (sumaría al denominador sin sumar al numerador).
- **Detección:** patrón `\bANULA` (con borde de palabra — sin él, "ANULA" suelto matchea dentro de palabras como "GRANULADOR", falso positivo ya detectado). Centralizado en `_nota_es_anulacion`/`_ANULACION_PATRON` (`calculo_desperdicio/reglas.py`), compartido por la regla general y 2A02 — no duplicar el regex.
- **Orden de evaluación:** el gate ANULA se evalúa DENTRO del gate de datos existente (después de "sin consumo"/"CANTE=0", antes del parseo de la nota) — así el resultado no depende de que la nota además tenga o no un token `DES/DS`.
- **`motivo="anulada"`** se conserva en el resultado aunque la orden quede sin cálculo — alimenta el badge visual **"Anulada"** (color gris/neutro, NO la escala verde/ámbar/naranja) en Resultado y en el detalle de Análisis (Jinja + motor JS, en paridad).
- **Alcance:** regla general (2A03/04/05/06/10) y 2A02. **Farma (2B/2C) NO aplica todavía** — no lee NOTA de cabecera para esta decisión (ver Pendientes).
- Impacto medido con datos reales (25 órdenes: 17 regla general + 8 de 2A02, ene-jul 2026): 2A03 +0,038 pp, 2A04 +0,028 pp, 2A05 +0,030 pp, 2A10 +0,162 pp; 2A02 sin cambio (con CANTE=0 el denominador ya era 0, un no-op para el ponderado agregado con o sin este gate).

### Regla FARMACÉUTICO — prefijos 2B01, 2B02, 2C01, 2C02, 2C03, 2C07, 2C34 (Kardex)

**Selección de tabla — ACTUALIZADO, ya NO es `UNION ALL`:** para cada orden se elige **UNA sola tabla** según su `FECHA_T` (cabecera): mes actual → `Kardex`, mes anterior (año actual) → `KardexA`, año anterior → `Kardexhi`. El `UNION ALL` original se abandonó por rendimiento (`Kardexhi` tiene ~4M filas sin índice en `OP_OC`, causaba consultas de más de 2 minutos). El nombre de tabla se valida contra un set fijo (`KARDEX_TABLAS_VALIDAS`) antes de interpolarse en el SQL — nunca viene de input de usuario. `FECHA_T` nula o fuera de rango de las 3 tablas → **Sin cálculo** ("no se pudo determinar la tabla").

**Detección de fila de desperdicio:** campo `DES`, normalizado (`strip()`), patrón anclado al **inicio** del texto limpio (`"DES X"` o `"DS X"`). Tolera espacios al inicio/fin, no detecta el patrón en mitad de otro texto.

**Cálculo cuando SÍ existe fila de desperdicio:** `% = Σ(DES parseado) / Σ(CANT de esas filas) × 100`. Reutiliza el parser generalizado a cualquier unidad (UN, KG, …) de la regla general — verificar que un cambio al parser compartido no rompe los formatos ya validados de extrusión ni de farma (ej. OP 462854, `"DES X 373 UN X VARIOS"` → 4,24 %).

**Cálculo cuando NO existe ninguna fila con el patrón — REGLA NUEVA, alto impacto:** si `CANTE > 0` (hubo producción real) → **0% real** (`num=0, den=CANTE`, mismo criterio que 2A02). **Confirmado por negocio (Rodrigo): la ausencia del patrón "DES X" en Kardex significa que NO hubo desperdicio** — los valores numéricos que suele traer el campo `DES` son referencias/lotes, no desperdicio. Se aplica **sin distinción de fecha**, a todo el historial.
> **Advertencia documentada:** antes de mediados de julio de 2026 la captura de nota en Kardex estaba prácticamente inexistente (0% de las órdenes tenían el patrón en un diagnóstico de 5 productos). El % de ese período bajo esta regla da 0,00% exacto — es un **artefacto de ausencia total de captura**, no evidencia de que no hubo desperdicio real. Rodrigo está al tanto y acepta esta limitación; no "corregir" este período con una regla especial sin instrucción explícita.
- `CANTE ≤ 0` y sin fila de desperdicio → **Sin cálculo**.

**Detalle Kardex mostrado en UI (presentación, no afecta cálculo):** lista blanca — se muestran solo filas con código que empieza por `"2A"` o `"2B"`, más la fila `"2C"` que efectivamente tiene el patrón de desperdicio. Se ocultan códigos auxiliares (familia `"6A"`/`"6B"`) y filas `"2C"` sin desperdicio. Objetivo: que el usuario vea qué material real se consumió (manga, ducto, colas) incluso cuando la orden queda "Sin cálculo".

**Pendiente — Regla ANULA en farma:** no implementada. Diagnóstico confirmó que el campo `DES` de Kardex tampoco trae "ANULA" en las ventanas consultadas. Si se decide extender, definir primero la fuente (¿NOTA de cabecera, aunque hoy no se lee para nada en esta regla?) antes de implementar — no asumir que aplica igual que en la regla general.

### Clasificación Automático / Semi-automático (familia 2C) — filtro, NO afecta cálculo

Tabla de reglas confirmada por Rodrigo (correo formal):

| Producto | Proceso posible | Consumo que lo determina | Fuente de detección |
|---|---|---|---|
| 2C01 | Automático **y/o** Semi (único mixto) | 2A03 (Auto) / 2B01-02 (Semi) | 2A03 vía **op1**; 2B01/02 vía **Kardex** |
| 2C02, 2C03, 2C34 | Solo Semi | 2B01/2B02 | Kardex |
| 2C07 | Solo Automático | 2A10 | op1 |

- Implementado en `_clasificar_proceso_2c()`. Es **exclusivamente presentación/filtro** — nunca debe alterar `num_ponderado`/`den_ponderado` (Δ=0 verificado).
- Para 2C01, "Automático" usa `op1` y "Semi" usa el detalle Kardex ya filtrado (lista blanca) — son fuentes distintas a propósito: `2B01/2B02` nunca aparece en `op1`, y se confirmaron órdenes con `2A03` en `op1` sin ese mismo dato replicado en Kardex (por eso `op1` es la fuente más completa para "Automático", no un descuido de diseño).
- Órdenes sin ninguno de los consumos esperados → `"Sin clasificar"`.
- Filtro visible en el panel de badges solo cuando el código consultado es alguno de los 5 productos de la tabla.

### Exclusión total — "PP FILM" (código 2A10)

Cualquier orden 2A10 cuyo **nombre** de producto contiene "FILM" (case-insensitive) se excluye **por completo**: Resultado, Análisis, Resumen, 4 contadores, Excel, PDF. Confirmado por Rodrigo: el proceso de refilado (rollo ancho → varios rollos angostos) nunca genera un consumo de kg medible — evidencia real: 327 de 327 órdenes "PP FILM" tenían consumo=0. Única excepción: la ruta `/diagnostico`, que sí las muestra para trazabilidad. Implementado en el punto más temprano del pipeline (`_consultar_ordenes`, parámetro `excluir_productos`) para que se propague automáticamente a todos los módulos sin tocarlos uno por uno.

### Columna "Uso" (código 2A10)

Mapeo código de producto (sufijo de 4 dígitos) → uso final en bolsa (ej. `8047` → "Bolsa 500mL", `8001` → "Núcleo, no bolsa"). Vive en PostgreSQL (`productos_uso.UsoProducto`), administrable desde `/admin/usos`. Visible únicamente en la tabla "Por producto" de Análisis cuando el código consultado es 2A10. Es presentación pura, no altera el ponderado. Código 2A10 sin entrada → mostrar "Sin uso definido", no ocultar la fila.

---

## Presentación / UI (no afectan cálculo, mantener sin regresión)

- **4 contadores de estado:** Todas / Con desperdicio / Sin desperdicio / Sin cálculo (ver Principio general).
- **Ordenamiento de 3 clics** en Análisis (Por producto/mes/cliente), columnas "Órdenes" y "% Desperdicio": descendente → ascendente → orden natural. Grupos sin % siempre al final. Estado independiente por sub-vista, se conserva al cambiar filtros.
- **KPIs "más alto"/"más bajo"** en Resumen: por **producto** (no por orden individual), exigiendo mínimo **5 órdenes con cálculo** para ser elegible (evita que una orden de prueba distorsione el indicador). Sin ningún producto elegible → muestra "—".
- **Badges de filtro** en una sola fila, agrupados por color (ver Convenciones de código). Cliente y Producto permanecen en el modal "Filtros" (requieren buscador).
- **Módulos de administración** (Usuarios, Clientes, Usos): listado visible de inmediato arriba; formulario de creación dentro de un modal (botón "+"), no fijo debajo del listado.

---

## Infraestructura y rendimiento

- **Troceo de consultas por lotes:** el driver ODBC tiene un límite de ~2100 parámetros por consulta. Las consultas que arman `WHERE OP IN (?, ?, ...)` con un parámetro por orden (`op1`, la detección "Automático" de la clasificación 2C, `/diagnostico`) usan `_fetch_por_ops_en_lotes()` (lotes de 500 OPs) para evitar error 500 en rangos amplios (confirmado con 2488+ órdenes). Kardex no tiene este riesgo (filtra por `OP_OC = ?`, una orden a la vez). Si se agrega una consulta nueva con el mismo patrón `IN (?, ...)` sobre un conjunto de órdenes potencialmente grande, usar este helper — no repetir el problema.

---

## Clientes (análisis por cliente)

- Relación **producto → cliente(s)** en PostgreSQL (`productos_clientes.ProductoCliente`), **cifrada por fila** con `cryptography` (Fernet, ver `productos_clientes/cifrado.py`) — antes (Flask) se cifraba el archivo `clientes.dat` completo con un solo token; el modelo de datos y el criterio de "información sensible" no cambiaron, solo la granularidad del cifrado. Clave en `.env` como `CLIENTES_KEY` (nunca hardcodeada, NUNCA rotar sin necesidad real: invalida todo lo ya cifrado). El módulo original `clientes.py` se conserva en `consultas_fact_django/legado/`, usado solo por el comando `importar_clientes`.
- Modelo por fila: `cod` (PK), `nombre`, lista de `clientes` (una referencia puede tener varios, descifrada vía la propiedad `.clientes`), `tamano_bolsa` (reservado a futuro, hoy siempre null).
- **Agrupación Opción B:** referencias compartidas = **fila única** "A + B" (no sumar a cada cliente por separado). Cada orden se cuenta una vez; **Σ grupos = total** (sin doble conteo). Sin mapeo → "Sin cliente asignado".
- Gestión **solo admin**, protegida en **backend** (no solo ocultar enlaces).
- Si se pierde `CLIENTES_KEY`, la relación producto→cliente(s) guardada en Postgres es irrecuperable.

---

## Roles y seguridad

- Roles: **admin** (gestiona usuarios, clientes y usos; ve `/health`) y **consulta** (usa el módulo).
- Contraseñas con **hash scrypt** (werkzeug), nunca en texto plano.
- Rutas sensibles protegidas por rol **en el backend** (`@admin_required`), no solo ocultando enlaces. Aplica a `/admin/usuarios`, `/admin/clientes`, `/admin/usos`, `/health`.
- **Recuperación de acceso (producción, Flask — vigente mientras no se corte a Django):** si se pierden las credenciales de un usuario existiendo acceso SSH al servidor, generar un hash nuevo con `werkzeug.security.generate_password_hash` y reemplazarlo directamente en `usuarios.json` (con el servicio detenido para evitar choque con el lock de portalocker). `usuarios.json` vive fuera del repositorio (`.gitignore`) — `git pull`/`push` nunca lo afecta.
- **Recuperación de acceso (Django, local/futuro despliegue):** los usuarios viven en PostgreSQL (`cuentas.Usuario`), ya no en `usuarios.json` (que no existe en este checkout). Usar `python manage.py changepassword <usuario>` (comando estándar de Django) o editar el usuario desde `/admin/usuarios` con otra cuenta admin.

---

## Despliegue (producción)

- Servidor **Rocky Linux 9** (172.16.2.240). App servida con **Gunicorn** (3 workers, 127.0.0.1:8055) tras **Nginx** (puerto 8090, proxy inverso), gestionada por **systemd** (`appconsultas-nuevo.service`, enabled). `debug` SIEMPRE desactivado en producción.
- **Dato crítico:** el servicio define `Environment=OPENSSL_CONF=.../openssl_sql2012.cnf`. Ese `.cnf` es necesario para que **OpenSSL 3 acepte conectar a SQL Server 2012**. Sin él, la app arranca pero **falla la conexión a BD**. No olvidarlo en ningún servicio nuevo (incluida una futura migración a Django).
- El entorno virtual en el servidor se llama **`env`** (no `venv`) → ejecutable en `env/bin/gunicorn`.
- Servicio anterior de respaldo: `appconsultas.service`, puerto 8001 — detenido y deshabilitado, sin borrar.
- Conviven otros servicios en la VM que **NO se tocan**: SST (Django, `gunicorn.service` + `django_app.conf`, puerto 8000) y `tomcat.service`.
- Claves de producción distintas a las de desarrollo; usuario de BD con permisos mínimos (no `sa`); `CLIENTES_KEY`/`SECRET_KEY` guardadas también fuera del servidor.

---

## Al hacer cambios de cálculo o de datos, SIEMPRE

1. Implementar de forma aislada (registrar regla por prefijo si aplica; no tocar las demás).
2. **Verificar con datos reales antes de asumir un patrón** (ver nota en Reglas críticas #8) — no basarse en memoria de un diagnóstico anterior ni en una muestra pequeña.
3. **Validar con un caso conocido** y reportar **antes/después**, incluyendo el impacto en el ponderado agregado (p. ej. OP 436615 → 2,87 %; farma OP 462854 → 4,24 %).
4. Confirmar que **los demás productos NO cambiaron** su resultado.
5. Confirmar que no se rompió: 4 contadores, tabs, Excel, PDF, ponderado, sort, KPIs, clasificación Automático/Semi, paridad motor JS↔Python.
6. Documentar decisiones no obvias con un comentario en el código.

---

## Pendientes / roadmap

- **Regla ANULA en farma:** pendiente de decisión aparte (ver detalle en la sección de Regla Farmacéutico).
- **Sub-consulta de segunda etapa para colas (2B01/2B02):** bloqueado. Rodrigo pidió poder ver si la orden que produjo un lote de colas tuvo desperdicio propio (consumo de 2A03). Verificado con evidencia real: `OP.LOTE` está vacío en el 100% de las órdenes candidatas revisadas, y `OP_OC` en Kardex enlaza con la orden que **consume** la cola, no con la que la **produjo**. No existe hoy ningún campo que permita ubicar la orden productora específica de un lote. Pendiente de conversación con Rodrigo sobre si existe otra fuente en Factory.
- **Categorización completa de bolsas y colas:** solo se implementó la columna "Uso" (2A10) y el filtro Automático/Semi-automático (familia 2C). Queda pendiente el mapeo completo producto→consumo más allá de la clasificación de proceso, y la comparación explícita en tres partes (global/solo automáticas/solo semi) que Rodrigo mencionó en su correo original.
- **Migración a Django + PostgreSQL:** plan por fases en `PLAN_MIGRACION_DJANGO.md`. **Local: completa** (Fases 0-5 más una sesión de consolidación que dejó `consultas_fact_django/` autocontenido, sin archivos de Flask — ver PENDIENTES.md). **Producción: pendiente** — el servidor (172.16.2.240) sigue sirviendo Flask; el despliegue en paralelo (Fase 6) está bloqueado por falta de acceso de red al servidor desde la sesión de desarrollo, y el corte final (Fase 7) no puede planearse hasta resolver eso.
- **Documentación:** mantener actualizado este archivo y el Manual Técnico cada vez que se cierre un ajuste de cálculo o se agregue un módulo nuevo.
- **Mejoras futuras:** servicio con usuario dedicado (no `root`); tamaño de bolsa por referencia; ajustes screen/bocas vs Colpitts/Plumatts; nota ambigua tipo "dimensión pegada a DES" fuera de 2A03 (revisar caso por caso si aparece en otro producto).

---

## Glosario rápido

- **OP:** orden de producción. **CANTE:** cantidad entregada (producido). **CANT1 / detalle op1:** consumo (regla general y 2A02; farma usa `CANT` directo de Kardex, no tiene `CANT1`).
- **Nota:** campo de la OP con el desperdicio (extrusión). **DES (Kardex):** campo de movimientos usado en farmacéutico.
- **Ponderado:** `Σnum/Σden×100`.
- **Sin cálculo:** orden sin base de datos para calcular (consumo/CANTE=0, nota con token no parseable, anulada, o tabla Kardex no determinable). NO entra al ponderado.
- **Sin desperdicio:** orden con `%=0`, calculada con datos reales (consumo>0 sin desperdicio reportado). SÍ entra al ponderado (con `num=0`).
- **Anulada:** orden con NOTA `"ANULA*"` (error operativo). Va a "Sin cálculo" por decisión de negocio (no `0%` real); badge visual gris vía `motivo="anulada"`.
- **COLAS (2B01/2B02):** producto semi-terminado ("media bolsa"), segunda etapa del proceso semi-automático de bolsas (2C).
- **Automático / Semi-automático:** clasificación de proceso de fabricación de la familia 2C, según qué material consume (ver tabla en Regla Farmacéutico) — filtro de presentación, no afecta el cálculo.
