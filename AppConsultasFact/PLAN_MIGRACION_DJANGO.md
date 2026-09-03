# Plan de Migración — Consultas Fact: Flask → Django + PostgreSQL

> **Cómo usar este documento:** es el brief maestro de la migración. Se ejecuta **fase por fase**, no todo de una vez. Cada fase tiene su propia sección con objetivo, alcance, lo que NO puede cambiar, y una validación obligatoria antes de pasar a la siguiente. Pega la fase correspondiente (más las secciones 0 y 1, que son contexto permanente) en cada sesión de Claude Code. No saltar el gate de validación de una fase para empezar la siguiente, aunque parezca "obvio" que va a funcionar.

---

## 0. Qué es este proyecto (contexto permanente — incluir siempre)

Consultas Fact es una aplicación de PLASTITEC (Área de Tecnología de Información) que automatiza el cálculo del **% de desperdicio** de las órdenes de producción del ERP **Factory**, para Administración de Producción (Rodrigo Peña Muñoz). Es una interfaz de **solo lectura** sobre datos de producción — no genera ni modifica registros del ERP.

El proyecto lleva meses en producción bajo Flask y ha acumulado una cantidad significativa de reglas de negocio muy específicas, cada una descubierta y validada contra datos reales de Factory (no supuestos). Esa lógica es el activo más valioso y también el mayor riesgo de esta migración: **el objetivo no es "reescribir mejor", es preservar exactamente el mismo comportamiento observable, con una base técnica más robusta por debajo.**

**Motivo de la migración:** el aplicativo va a crecer hacia módulos que Flask + archivos JSON no van a soportar bien: un módulo de producción en tiempo real (nueva fuente de datos), un plano interactivo de planta, programación de producción, y reportería avanzada. Se requiere una base de datos propia real (parametrización, usuarios, clientes, configuración futura) y una estructura modular que permita agregar estos módulos sin reescribir la base cada vez.

**Restricción no negociable:** la migración debe ser **transparente para el usuario final**. La interfaz visual (HTML/CSS/JS, diseño, colores, layout, comportamiento del dashboard dinámico) debe verse y comportarse idéntica. Esto es una migración de backend, no un rediseño.

---

## 1. Reglas de negocio vigentes (deben reproducirse EXACTO, sin excepción)

Esta sección es el contrato de comportamiento de la aplicación. Cualquier fase que toque cálculo debe validarse contra estos casos antes de darse por cerrada.

### 1.1 Tres reglas de cálculo, por prefijo de producto

| Prefijo | Regla | Resumen |
|---|---|---|
| 2A02 | Especial — por diferencia | Producido=CANTE, Consumido=Σ2A01 (con fallback CANT1→CANT), Desperdicio=Consumido−Entregado, %=Desperdicio/Entregado×100 |
| 2A03, 2A04, 2A05, 2A06, 2A10 | General — por nota | Desperdicio parseado de NOTA (patrones DES/DS, ver 1.3), Consumo=Σ detalle op1 (2A0%/2A62%, con fallback CANT1→CANT) |
| 2B01, 2B02, 2C01, 2C02, 2C03, 2C07, 2C34 | Farma — Kardex | Fuente: tabla Kardex/KardexA/Kardexhi seleccionada por FECHA_T de la cabecera. Ver 1.4 |

**Principio universal:** el % siempre es **ponderado** — `% = Σ(numerador) / Σ(denominador) × 100`, nunca promedio simple de porcentajes individuales. Cada regla expone `num_ponderado` y `den_ponderado` para que un grupo (por producto/mes/cliente) pueda mezclar métodos.

### 1.2 Casos límite y fallbacks — regla GENERAL (nota)

- Consumo (Σ CANT1) = 0 → fallback por fila: usar CANT en su lugar (confirmado con evidencia: 344/344 filas normales tienen CANT==CANT1 exacto).
- Consumo (tras fallback) ≤ 0 → **Sin cálculo**.
- Nota vacía/solo espacios, con consumo>0 → **0% real** (num=0, den=consumo).
- Nota con texto que NO contiene token de desperdicio (DES/DS), con consumo>0 → **0% real**.
- Nota con "ANULA" (patrón `\bANULA`, cualquier variante: ANULADA, ANULACION, etc.) → **excluida del ponderado** (Sin cálculo, `motivo="anulada"` — NO es 0% real, no debe aportar al denominador).
- Nota con DES/DS seguido de un valor tipo dimensión (ej. `150*16.5`, detectado ANTES de intentar parsear) → **0% real** (confirmado por negocio: es un error de captura, no una medida de desperdicio).
- Nota con token DES/DS presente pero el valor no logra parsearse (no vacío, no dimensión) → **Sin cálculo**, marcado para revisión (red de seguridad: puede esconder desperdicio real mal escrito).
- Nota con DES/DS que sí parsea → `% = valor/consumo × 100`.

### 1.3 Parser de nota — variantes reales de formato que deben seguir soportadas

- Token `DES` o `DS`, con borde de palabra (`\b`).
- La "X" que sigue al token es **opcional**.
- El número tolera espacio alrededor del separador decimal (coma o punto).
- La unidad es genérica (cualquier secuencia corta de letras, tolera variantes/errores de tipeo).
- Casos de referencia que deben seguir dando el mismo resultado: `"DES X 325 KG X"` → 325 · `"DS X 613.69 K"` → 613.69 · `"DES X 45 .5 KG X"` → 45.5 · `"DES 58 KG X"` → 58 · `"DES X 150*16.5 X FOR 18101"` → no parsea como valor (se clasifica como 0% real por dimensión, ver 1.2).

### 1.4 Regla ESPECIAL — 2A02 (compuesto/mezcla)

- Fallback CANT1→CANT confirmado seguro en el detalle 2A01 (evidencia: 1046/1046 filas "normales genuinas" con CANT==CANT1 exacto, excluyendo anuladas). El proceso de mezcla genera naturalmente muy poco desperdicio — 0% en estos casos es plausible, no sospechoso.
- CANTE ≤ 0, sin nota de anulación → **Sin cálculo**.
- CANTE ≤ 0, con nota "ANULA" → **excluida del ponderado** (Sin cálculo, `motivo="anulada"`), NO 0% real.
- Consumido < Entregado → 0%.
- Sin filas 2A01 → **Sin cálculo**.
- **Validación de referencia obligatoria:** OP 436615 → 2,87 % exacto (3.672,40 − 3.570 = 102,40 kg; 102,40/3.570×100).

### 1.5 Regla FARMA — Kardex (2B, 2C01/02/03/07/34)

- Selección de tabla por `FECHA_T` de cabecera: mes actual → `Kardex`, mes anterior (año actual) → `KardexA`, año anterior → `Kardexhi`. Nombre de tabla validado contra un set fijo antes de interpolar en SQL (nunca viene de input de usuario).
- `FECHA_T` nula o fuera de rango de las 3 tablas → **Sin cálculo** ("no se pudo determinar la tabla").
- Detección de fila de desperdicio: campo `DES`, normalizado (strip), patrón anclado al inicio `"DES X"` o `"DS X"`.
- Si existe fila de desperdicio que parsea → `% = Σ(DES parseado) / Σ(CANT de esas filas) × 100`.
- Si NO existe ninguna fila con el patrón, pero `CANTE > 0` → **0% real** (`num=0, den=CANTE`) — **confirmado por negocio: ausencia del patrón significa que no hubo desperdicio, no que falte el dato**. Esta regla se aplica **sin distinción de fecha** (todo el historial), aunque se sabe que el período anterior a mediados de julio de 2026 no tiene captura real (dará 0,00% como artefacto documentado, no como señal confiable).
- `CANTE ≤ 0` y sin fila de desperdicio → **Sin cálculo**.
- **Nota conocida, no bloqueante:** la regla farma HOY NO implementa un gate de "ANULA" sobre la nota de cabecera (a diferencia de 1.2/1.4). Es un backlog conocido, no una regresión — no inventar este gate durante la migración salvo que se pida explícitamente.
- **Detalle Kardex mostrado en UI:** lista blanca — solo filas con código que empiece por "2A" o "2B", más la fila "2C" que efectivamente tenga el patrón de desperdicio. Códigos auxiliares (familia "6A"/"6B") y filas "2C" sin desperdicio se ocultan del detalle (esto es presentación, no afecta el cálculo).
- **Validación de referencia obligatoria:** OP 462854, `"DES X 373 UN X VARIOS"` → 373/8800×100 = 4,24 % exacto.

### 1.6 Clasificación Automático / Semi-automático (familia 2C, filtro — NO afecta cálculo)

| Producto | Proceso posible | Consumo que lo determina | Fuente de detección |
|---|---|---|---|
| 2C01 | Automático **y/o** Semi (único mixto) | 2A03 (Auto) / 2B01-02 (Semi) | 2A03 vía **op1**; 2B01/02 vía **Kardex** |
| 2C02, 2C03, 2C34 | Solo Semi | 2B01/2B02 | Kardex |
| 2C07 | Solo Automático | 2A10 | op1 |

Es un filtro de presentación exclusivamente — nunca debe alterar `num_ponderado`/`den_ponderado`.

### 1.7 Exclusión total — "PP FILM" (código 2A10)

Cualquier orden 2A10 cuyo nombre de producto contenga "FILM" se excluye **por completo** de toda vista, contador, Análisis, Resumen, Excel y PDF (confirmado: el proceso de refilado nunca genera consumo medible). Única excepción: la ruta de diagnóstico interno, que sí debe seguir mostrándolas para trazabilidad.

### 1.8 Persistencia propia (hoy en archivos, migra a PostgreSQL en esta migración)

- `usuarios.json` → usuarios y roles (admin/consulta), password con hash scrypt (werkzeug).
- `clientes.dat` (cifrado con Fernet, clave `CLIENTES_KEY`) → relación producto→cliente(s), agrupación "Opción B" (referencias compartidas = una fila conjunta, sin doble conteo).
- `usos.json` → mapeo de código de producto (2A10) a su uso final en bolsa, editable desde `/admin/usos`.

### 1.9 Casos de validación — checklist de regresión obligatoria

Cualquier fase que toque cálculo, persistencia de usuarios/clientes, o exportación debe confirmar estos resultados exactos antes de cerrarse:

- OP 436615 (2A02) → 2,87 %
- OP 462854 (farma) → 4,24 %
- OP 460947, 460953, 460962, 460989 (fallback CANT1→CANT, regla general) → 16,38 % / 23,17 % / 29,65 % / 9,76 %
- OP 461289, 461451, 461589 (0% real por nota sin desperdicio) → 0,0 %
- Las 8 órdenes ANULADA conocidas de 2A02 (445806, 446019, 446629, 446916, 447496, 452862, 456478, 461351) → excluidas del ponderado, NO 0% real
- Login de usuario admin y de rol consulta con sus credenciales actuales (la migración de hash no debe invalidar contraseñas existentes, o debe forzar un reseteo controlado — decidir explícitamente en la fase correspondiente, no dejar que se rompa por accidente)
- Export Excel y PDF de una consulta conocida → mismas columnas, mismos valores

---

## 2. Entornos y fuentes de datos

| Origen | Motor | Acceso | Notas |
|---|---|---|---|
| Factory | SQL Server (servidor externo) | Solo lectura, pyodbc, SQL parametrizado | Nunca vía ORM — permanece como consultas crudas |
| Tagslogic | SQL Server (mismo servidor que Factory, mismas credenciales) | Solo lectura, pyodbc, SQL parametrizado | Fuente nueva para el módulo de producción (fuera del alcance de cálculo de desperdicio); tratar igual que Factory: consulta cruda, nunca ORM |
| PostgreSQL (nueva) | PostgreSQL | Lectura/escritura, Django ORM | Usuarios, clientes, usos, y toda configuración/módulo nuevo propio de la app |

**Despliegue actual (Flask, para referencia de paridad, no tocar durante la migración salvo la fase de cutover):** Rocky Linux 9, servicio `appconsultas-nuevo.service`, Gunicorn en 127.0.0.1:8055, Nginx en el puerto 8090, variable de entorno `OPENSSL_CONF` apuntando a un `.cnf` específico **imprescindible** para que OpenSSL 3 acepte conectar a SQL Server 2012 — este requisito de entorno se traslada igual al despliegue Django, no es específico de Flask.

---

## FASE 0 — Extracción del núcleo de cálculo (framework-agnóstico)

**Objetivo:** aislar toda la lógica de la sección 1 (reglas de cálculo, parser de nota, clasificación, fallbacks) en un paquete Python puro, sin ningún import de Flask. Este paquete es el que va a reutilizar tanto la app Flask actual como la futura app Django, de modo que durante la transición ambas produzcan resultados idénticos porque llaman exactamente al mismo código.

**Alcance:**
- Extraer las funciones de cálculo (regla general, 2A02, farma), el parser de nota, los helpers de clasificación (ANULA, dimensión, token de desperdicio), y la selección de tabla Kardex por fecha.
- El paquete no debe conocer Flask, Jinja, ni HTTP — solo recibe datos (filas, cabeceras) y devuelve resultados (%, num/den ponderado, motivo/alerta).
- La app Flask actual debe seguir funcionando igual, ahora importando desde este paquete en vez de tener la lógica inline.

**Lo que NO puede cambiar:** ningún resultado de los casos de la sección 1.9. Esto es un refactor de ubicación de código, no de comportamiento.

**Gate de validación (obligatorio antes de pasar a Fase 1):**
- Suite de pruebas contra TODOS los casos de la sección 1.9, más los casos de parser de la sección 1.3, ejecutados contra el paquete extraído.
- La app Flask en producción sigue respondiendo igual (probar un rango real de consulta, comparar contra el comportamiento ya conocido).
- Reportar explícitamente: qué se movió, qué quedó igual, y el resultado de cada caso de validación (no solo "pasó", mostrar el valor obtenido).

---

## FASE 1 — Esqueleto Django + PostgreSQL (sin lógica de negocio todavía)

**Objetivo:** tener un proyecto Django funcional, con conexión a PostgreSQL, estructura de apps por dominio (no un solo app monolítico), y capacidad de conectarse en modo solo-lectura a Factory y Tagslogic vía SQL crudo — sin haber portado todavía ninguna vista real.

**Alcance:**
- Definir la estructura de apps por dominio (ej. lógica de cálculo, acceso a Factory/Tagslogic, órdenes/desperdicio, usuarios, clientes, y una app de infraestructura común) — la organización interna queda a criterio de quien ejecute, siguiendo las convenciones idiomáticas de Django, pero evitando recrear un único app gigante equivalente al `app.py` actual.
- Configurar PostgreSQL como base de datos Django estándar (con migraciones).
- Configurar el acceso a Factory y Tagslogic como conexiones de solo lectura fuera del ORM (mismo patrón pyodbc ya usado hoy), disponibles para cualquier app que las necesite.
- Reutilizar el paquete de la Fase 0 tal cual, sin modificarlo.
- Variables de entorno / settings para desarrollo, sin exponer credenciales.

**Lo que NO se hace en esta fase:** no portar login, no portar vistas de consulta, no portar templates. Es solo el esqueleto y las conexiones.

**Gate de validación:**
- El proyecto Django arranca localmente.
- Una vista mínima de prueba confirma que puede leer datos reales de Factory y de Tagslogic (solo lectura, una consulta simple cada una).
- Las migraciones de PostgreSQL corren limpio en una base vacía.
- El paquete de la Fase 0 es importable y sus pruebas siguen pasando dentro del proyecto Django.

---

## FASE 2 — Persistencia propia: usuarios, clientes, usos → PostgreSQL

**Objetivo:** modelar en Django ORM lo que hoy vive en `usuarios.json`, `clientes.dat` y `usos.json`, con un camino de migración de los datos existentes (no perder usuarios ni clientes actuales).

**Alcance:**
- Modelos Django para usuario/rol, cliente (incluyendo la relación producto→cliente(s) con agrupación "Opción B"), y uso de producto (2A10).
- Migración de datos: los usuarios, clientes y usos actualmente en archivos deben poder importarse a PostgreSQL sin pérdida.
- Decisión explícita sobre el hash de contraseña: los hashes scrypt existentes deben poder seguir autenticando, o se define un mecanismo de transición controlado (ej. reseteo forzado en primer login) — esto debe quedar documentado, no resuelto implícitamente.
- La relación cifrada de clientes (`Fernet`/`CLIENTES_KEY`) — decidir si se mantiene el cifrado a nivel de aplicación sobre el campo en PostgreSQL, o si el cifrado ya no es necesario dado que la base de datos tiene sus propios controles de acceso; esta es una decisión a documentar explícitamente con su justificación, no asumir.
- Django Admin puede usarse como base para lo que hoy son las rutas `/admin/usuarios`, `/admin/clientes`, `/admin/usos` — pero si se reemplazan por Django Admin, la apariencia visual debe seguir la identidad ya definida (o mantenerse como vistas propias si se prioriza la paridad visual exacta). Esta decisión debe declararse explícitamente antes de implementar.

**Lo que NO puede cambiar:** ningún usuario ni cliente existente debe perderse o quedar inaccesible. Los roles (admin/consulta) deben preservar exactamente los mismos permisos que hoy.

**Gate de validación:**
- Los usuarios actuales (listado real de `usuarios.json`) existen en PostgreSQL tras la migración, con el rol correcto.
- Los clientes actuales (con su agrupación "Opción B") existen en PostgreSQL, y una consulta de ejemplo por cliente da el mismo resultado que hoy.
- Los usos de 2A10 existentes se preservan.
- Confirmar explícitamente cómo quedó resuelto el tema del hash de contraseña y el cifrado de clientes, con la justificación.

---

## FASE 3 — Motor de cálculo y consulta de Órdenes de Producción (backend)

**Objetivo:** portar la lógica de consulta a Factory (filtros por producto/fecha/OP, detalle op1, detalle Kardex) y el cálculo de desperdicio (usando el paquete de la Fase 0) a vistas Django, sin todavía construir el frontend final — puede ser una vista de depuración que solo devuelva los datos calculados.

**Alcance:**
- Reproducir exactamente las mismas consultas parametrizadas a Factory que hoy existen (filtro por producto, por rango de fechas, por número(s) de OP).
- Reproducir el troceo por lotes en las consultas que lo requieren (límite de parámetros ODBC ya conocido — no reintroducir el error 500 que esto corrige).
- Aplicar el paquete de cálculo de la Fase 0 sobre los datos consultados, sin modificar su comportamiento.
- Incluir la clasificación Automático/Semi-automático y la lista blanca de detalle Kardex (sección 1.6 y 1.5).

**Lo que NO puede cambiar:** todos los casos de la sección 1.9, ejecutados ahora contra Django+Factory real, deben dar exactamente el mismo resultado que en Flask.

**Gate de validación:**
- Ejecutar los casos de la sección 1.9 contra la nueva vista Django, comparar valor por valor contra Flask (no solo "coincide", mostrar ambos números).
- Ejecutar una consulta de rango amplio (ej. 2C01, varios meses) para confirmar que el troceo por lotes sigue funcionando sin error 500.
- Confirmar que 2A02, regla general y farma dan resultados idénticos a Flask en un muestreo cruzado (mismo rango de fechas, mismo producto, comparar cada orden).

---

## FASE 4 — Frontend: plantillas, dashboard dinámico y exportación

**Objetivo:** portar las vistas visibles (Resultado, Análisis, Resumen), el dashboard de filtros en vivo (motor JS), y la exportación a Excel/PDF, preservando el diseño visual exacto.

**Alcance:**
- Migrar las plantillas HTML/CSS/JS actuales a Django Templates. El motor JS de agregación en vivo (que ya es independiente del backend) se traslada sin reescribirlo, solo asegurando que reciba los mismos datos en el mismo formato (`ORDENES_DATA` o equivalente).
- Preservar el diseño (design tokens, tipografía, escala de colores de desperdicio con los rangos vigentes: verde <5%, ámbar 5-10%, naranja ≥10%), los 4 contadores de estado, el ordenamiento de 3 clics en Análisis, los KPIs por producto con mínimo de 5 órdenes, los badges agrupados por color (incluyendo el filtro Automático/Semi-automático), y los modales de administración.
- Exportación a Excel (openpyxl) y PDF (WeasyPrint/ReportLab) con las mismas columnas y formato.

**Lo que NO puede cambiar:** el usuario final no debe notar diferencia visual ni de comportamiento. Ningún elemento de diseño, color, o interacción debe verse distinto sin que se haya decidido explícitamente cambiarlo (y de ser así, debe ser una decisión aparte, no un efecto colateral de la migración).

**Gate de validación:**
- Comparación visual lado a lado (capturas o revisión manual) de cada vista: Resultado, Análisis (3 sub-tabs), Resumen, pantallas de administración.
- El dashboard dinámico (filtros en vivo) se comporta igual: combinación de filtros, sort de 3 clics, badges, sin reconsultar la base de datos.
- Export Excel y PDF de un caso conocido, comparado contra el archivo que genera Flask hoy.

---

## FASE 5 — Autenticación, roles y permisos

**Objetivo:** portar el sistema de login y control de acceso por rol (admin/consulta) a Django Auth, preservando las reglas de acceso actuales.

**Alcance:**
- Rutas sensibles (gestión de usuarios, clientes, health-check si existe) protegidas por rol en el backend, no solo ocultando el enlace — igual que hoy.
- Cambio de contraseña obligatorio en primer ingreso, si esa regla sigue vigente.
- Resolución definitiva del tema de hash de contraseña planteado en la Fase 2.

**Gate de validación:**
- Un usuario con rol "consulta" no puede acceder a rutas de administración (probar explícitamente, no asumir).
- Un usuario admin conserva acceso completo.
- El flujo de cambio de contraseña obligatorio funciona igual que hoy.

---

## FASE 6 — Despliegue en paralelo y validación cruzada

**Objetivo:** desplegar la app Django en el mismo servidor, en un puerto nuevo, corriendo simultáneamente con la app Flask (que sigue siendo la que da servicio), siguiendo el mismo patrón ya usado exitosamente en el despliegue viejo→nuevo de este proyecto.

**Alcance:**
- Servicio systemd nuevo para la app Django (mismo patrón de `Environment=OPENSSL_CONF=...` ya documentado, imprescindible para conectar a SQL Server 2012).
- Nginx sirviendo la app Django en un puerto de prueba, sin tocar el `proxy_pass` que hoy apunta a Flask.
- Validación cruzada: correr las mismas consultas (mismos productos, mismos rangos de fecha) contra ambas apps y comparar resultados de forma sistemática, no solo los casos puntuales de la sección 1.9 — idealmente un barrido amplio (varios productos, varios meses) comparando cada orden calculada.
- Periodo de estabilidad antes de considerar el cutover (definir cuánto tiempo, según el criterio de quien opera el proyecto).

**Lo que NO se hace en esta fase:** no apagar ni deshabilitar la app Flask. Ambas conviven.

**Gate de validación:**
- Reporte de discrepancias del barrido cruzado: debe ser cero, o cada discrepancia debe explicarse y resolverse antes de continuar.
- La app Django corre estable en el puerto de prueba durante el periodo de observación acordado.

---

## FASE 7 — Cutover y retiro de Flask

**Objetivo:** cambiar el tráfico real a la app Django, y retirar la app Flask solo después de confirmar estabilidad.

**Alcance:**
- Cambiar el `proxy_pass` de Nginx de la app Flask a la app Django.
- Mantener la app Flask **detenida pero sin borrar** durante un periodo de respaldo (mismo criterio ya usado en el despliegue anterior de este proyecto).
- Comunicar el cambio a los usuarios solo si hay algo perceptible (no debería haberlo, dado el requisito de transparencia visual).

**Gate de validación:**
- Verificación en navegador desde la red interna, con un usuario real.
- Monitoreo de errores tras el cutover durante un periodo prudente antes de retirar Flask definitivamente.

---

## 3. Fuera de alcance de este plan (para después de la migración)

Los módulos nuevos mencionados como motivación (producción en tiempo real sobre Tagslogic, plano interactivo de planta, programación de producción, reportería avanzada) **no se construyen durante esta migración** — el objetivo de las Fases 0-7 es exclusivamente reproducir el comportamiento actual sobre la nueva base técnica. Una vez completado el cutover (Fase 7), estos módulos se planifican como fases nuevas, aparte, ya que la base modular lo va a permitir sin rehacer lo migrado.
