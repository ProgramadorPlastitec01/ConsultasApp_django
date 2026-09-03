# Material para cuando se monte el servicio nuevo en el servidor

**NO aplica a la etapa local.** Estos archivos son para cuando llegue la
Fase 6 del plan de migración (despliegue en paralelo en el servidor
172.16.2.240) — hoy esa fase está bloqueada porque no hay acceso de red al
servidor desde el entorno donde se preparó esto (ver `PENDIENTES.md`, B3).

Contenido:
- `appconsultas-django.service` — unidad systemd propuesta (usuario, puerto
  y ruta sin confirmar contra el servidor real — ver los comentarios
  "AJUSTAR"/"CONFIRMAR" dentro del archivo).
- `nginx-appconsultas-django-test.conf` — bloque Nginx para un puerto de
  prueba, sin tocar el `proxy_pass` que hoy sirve a Flask.
- `RUNBOOK_FASE6.md` — pasos completos, con los puntos pendientes de
  confirmar antes de ejecutar (PostgreSQL en el servidor, puertos libres,
  usuario del servicio, credenciales de producción).

No se necesita nada de esta carpeta para levantar el proyecto en local —
ver el `README.md` en la raíz de `consultas_fact_django/` para eso.
