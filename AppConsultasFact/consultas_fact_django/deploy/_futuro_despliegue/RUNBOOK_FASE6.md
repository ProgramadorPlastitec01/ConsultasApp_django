# Runbook — Fase 6: despliegue en paralelo (Django, puerto de prueba)

> No pude ejecutar esta fase yo mismo: el servidor de producción
> (172.16.2.240) no es alcanzable desde la máquina de desarrollo donde corrí
> las Fases 0-5 (sin ping, puerto 22 cerrado — a diferencia de Factory,
> 172.16.2.116, que sí es alcanzable). Este documento deja todo preparado
> para que usted (u otra sesión con acceso SSH real al servidor) lo ejecute.

---

## 0. Antes de empezar — confirmar estos 4 puntos (no verificados, sin acceso al servidor)

1. **¿PostgreSQL está instalado en el servidor Rocky Linux 9?** Si no,
   instalarlo primero (`dnf install postgresql-server postgresql-contrib`,
   `postgresql-setup --initdb`, `systemctl enable --now postgresql`).
2. **¿Los puertos 8056 (Gunicorn Django) y 8091 (Nginx test) están libres?**
   Verificar con `ss -tlnp | grep -E '8056|8091'` antes de usarlos — si están
   ocupados, ajustar `appconsultas-django.service` y el bloque Nginx.
3. **¿Con qué usuario correr el servicio?** Se dejó `User=root` en el
   `.service` por defecto (igual que `appconsultas-nuevo.service` hoy) — si
   ya existe o se quiere crear un usuario de servicio dedicado (mejora
   pendiente en CLAUDE.md), usarlo aquí desde el principio.
4. **Credenciales de PostgreSQL de producción**, distintas a las de
   desarrollo (igual criterio que las credenciales de Factory — ver
   CLAUDE.md, sección Despliegue). No reutilizar la contraseña del
   `POSTGRES_PASSWORD` de desarrollo local.

---

## 1. Preparar el checkout en el servidor

El proyecto Django vive en el MISMO repo que Flask
(`consultas_fact_django/`, ver `PENDIENTES.md` decisión D1) — si el repo ya
está clonado en `/opt/ModuloConsultas/ModuloConsutlasFactory/AppConsultasFact`
(la ruta del Flask nuevo, según CLAUDE.md), solo hace falta actualizarlo:

```bash
cd /opt/ModuloConsultas/ModuloConsutlasFactory/AppConsultasFact
git pull
```

## 2. Entorno virtual dedicado para Django

```bash
cd /opt/ModuloConsultas/ModuloConsutlasFactory/AppConsultasFact/consultas_fact_django
python3 -m venv env
env/bin/pip install --upgrade pip
env/bin/pip install -r ../requirements-django.txt
```

## 3. Base de datos PostgreSQL de producción

Crear un rol de mínimo privilegio (NO usar el superusuario `postgres` para
la app — mismo criterio que se siguió en desarrollo, ver PENDIENTES.md B1):

```sql
CREATE ROLE consultas_fact WITH LOGIN PASSWORD '<generar-una-nueva>';
CREATE DATABASE consultas_fact OWNER consultas_fact;
```

## 4. Variables de entorno

Agregar al `.env` de producción (el mismo `.env` que ya usa Flask, en la
raíz del repo — ver PENDIENTES.md D3) las variables nuevas. Usar
`.env.example` como referencia de cuáles son:

```
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=consultas_fact
POSTGRES_USER=consultas_fact
POSTGRES_PASSWORD=<la contraseña generada en el paso 3>

DJANGO_SECRET_KEY=<generar con: python3 -c "import secrets; print(secrets.token_hex(32))">
DJANGO_DEBUG=False
DJANGO_ALLOWED_HOSTS=172.16.2.240,localhost,127.0.0.1

# Ya deberían existir (compartidas con Flask): DB_HOST, DB_PORT, DB_NAME,
# DB_USER, DB_PASSWORD, CLIENTES_KEY.
```

**`DJANGO_DEBUG=False` es obligatorio en producción** (CLAUDE.md: "`debug`
SIEMPRE desactivado en producción" — aplica igual a Django).

## 5. Migraciones y datos iniciales

```bash
cd /opt/ModuloConsultas/ModuloConsutlasFactory/AppConsultasFact/consultas_fact_django
env/bin/python manage.py migrate
env/bin/python manage.py importar_usuarios
env/bin/python manage.py importar_clientes
env/bin/python manage.py importar_usos
env/bin/python manage.py smoke_test
```

`smoke_test` debe terminar en **"Todo OK"** (calculo_desperdicio, Factory,
Postgres — Tagslogic queda "diferido a propósito", ver PENDIENTES.md B2).

## 6. Static files

Con `DEBUG=False`, Django ya no sirve `/static/` — lo hace Nginx
directamente (ver el bloque `location /static/` en
`nginx-appconsultas-django-test.conf`). No hace falta `collectstatic`: la
configuración apunta directo a `static/` en la raíz del repo (el mismo que
ya usa Flask, ver `STATICFILES_DIRS` en `settings.py`), no a una copia.

## 7. Servicio systemd

```bash
cp deploy/appconsultas-django.service /etc/systemd/system/
# AJUSTAR User=, el puerto del ExecStart y la ruta si difieren del paso 0.
systemctl daemon-reload
systemctl enable --now appconsultas-django.service
systemctl status appconsultas-django.service
journalctl -u appconsultas-django.service -n 50 --no-pager
```

## 8. Nginx (puerto de prueba, NO toca el proxy_pass de Flask)

```bash
cp deploy/nginx-appconsultas-django-test.conf /etc/nginx/conf.d/
# AJUSTAR el puerto (8091) y las rutas si difieren del paso 0.
nginx -t && systemctl reload nginx
```

## 9. Validación cruzada amplia (gate de la Fase 6, ver PLAN_MIGRACION_DJANGO.md)

Desde el propio servidor (o cualquier máquina con red hacia él):

```bash
curl http://127.0.0.1:8091/salud/          # o :8056 directo a Gunicorn
curl http://127.0.0.1:8091/health          # requiere login+rol admin, dará redirect/403 sin sesión -- es lo esperado
```

Luego, un **barrido amplio** comparando Flask (puerto 8090, el que da
servicio real) contra Django (puerto 8091, prueba): varios productos, varios
meses, cada orden calculada — mismo enfoque que ya se usó en local en las
Fases 3-4 (`tests/`, scripts de comparación), pero ahora contra el Factory
de producción real y ambos servidores corriendo en paralelo. El plan pide
que las discrepancias sean **cero**, o cada una explicada y resuelta antes
de seguir.

## 10. Periodo de estabilidad

Dejar Django corriendo en el puerto de prueba un tiempo antes de considerar
el cutover (Fase 7) — el plan deja la duración a criterio de quien opera el
proyecto. Sin apagar `appconsultas-nuevo.service` (Flask) en ningún momento
de esta fase.

## 11. Antes de dar la Fase 6 por cerrada — resolver D13 (PENDIENTES.md)

Confirmar que, durante todo este período, nadie usó el admin de Django
(usuarios/clientes/usos) para trabajo real — si alguien lo hizo, esos datos
NO están en `usuarios.json`/`clientes.dat`/`usos.json` y Flask no los verá.
Si se necesita, re-correr los 3 comandos `importar_*` (paso 5) para
resincronizar antes de la Fase 7.
