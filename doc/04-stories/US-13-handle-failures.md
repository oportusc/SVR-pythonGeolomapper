# US-13 — Manejar errores del procesamiento

**Como** técnico
**quiero** ver un mensaje claro cuando algo falla, poder reintentar y reportar el problema a soporte
**para** no quedarme bloqueado y para que el equipo pueda diagnosticar.

**Depende de**: US-08 (cron de timeout, mapping exit codes), US-12 (mecanismo de eliminar para reintentar), US-10 (debug mode).

## Descripción

Esta historia consolida el manejo de errores en toda la aplicación. La mayoría de mecanismos ya están definidos en otras historias (cron de stalled, exit codes, debug mode, logs estructurados). Lo nuevo acá:

1. **Catálogo central de errores** con códigos, mensajes amigables y acciones sugeridas.
2. **Patrones UI** consistentes para mostrar errores en cada superficie (formulario, card de video, toast, modal).
3. **Mini-feature de "Reportar error"** con canales pluggables (Discord webhook, email SMTP) configurables vía env vars. WhatsApp queda documentado como futuro.
4. **Vista del log de procesamiento** en debug mode para auditar fallos.

## Lo que ya viene cerrado de otras historias

| Mecanismo | Definido en |
|-----------|-------------|
| Cron de timeout 20 min para jobs colgados | US-08 |
| Mapping de exit codes Python → mensajes amigables | US-08 |
| Status `FAILED` + `errorMessage` en `Video` | US-08 |
| Debug mode con info técnica extra en sidebar | US-10 |
| Logs estructurados JSON | US-04, US-08, US-11, US-12 |
| Sin reintento automático (BullMQ `attempts: 1`) | PLAN.md |
| Cleanup de frames al transicionar a FAILED | US-07 |
| "Eliminar y reintentar" como mecanismo de retry | US-12 |

## Decisiones cerradas

| Tema | Decisión |
|------|----------|
| Formato del error envelope | **Standard NestJS** `{ statusCode, message, error }`. Aplicado globalmente vía `ExceptionFilter`. |
| Catálogo central de códigos | Ver tabla abajo. Enum `ErrorCode` en el código + diccionario `code → { message, category }`. |
| Validación client-side antes de upload | Sí: extensión, tamaño, MIME. Evita roundtrip a backend. |
| Network errors (fetch falla) | Toast genérico "Error de conexión. Verificá tu internet" + botón "Reintentar". |
| Persistencia del `errorMessage` | Texto sanitizado en `Video.errorMessage`. Stack completo solo en `processing.log` del disco. |
| Código de error visible en UI | **Sí**, en pequeño/greyed out junto al mensaje amigable. Útil para soporte. |
| "Modo verbose" en UI | Cubierto por `UI_DEBUG_MODE` (US-10, toggle del browser). |
| Email/notificaciones automáticas | No automáticas. **Sí** vía botón "Reportar error" (ver abajo). |
| Métricas (tasa de fallo) | No demo. Salen gratis de los logs estructurados (Loki/Grafana futuro). |
| Loop detection | No demo. |
| Vista del log de procesamiento en debug | Sí, endpoint `GET /videos/:id/processing-log` que devuelve el contenido del archivo. Visible en sidebar cuando `UI_DEBUG_MODE` ON. |

## Catálogo de errores

| Código | Mensaje al usuario | Causa raíz | Acción sugerida |
|--------|--------------------|-----------|-----------------|
| `UPLOAD_FILE_TOO_LARGE` | "El video supera el tamaño máximo de 200 MB." | Validación de tamaño | Comprimir/recortar video |
| `UPLOAD_INVALID_FORMAT` | "Formato no soportado. Solo aceptamos MP4 (H.264)." | MIME / extensión inválida | Convertir a MP4 |
| `UPLOAD_DUPLICATE` | "Este video ya fue subido. Eliminá el anterior antes de reintentar." | Hash duplicado | "Ver video existente" o "Eliminar y reintentar" |
| `UPLOAD_MISSING_GPX` | "Falta el archivo GPX." | Multipart sin campo | Adjuntar GPX |
| `VALIDATION_VIDEO_UNREADABLE` | "El video no se pudo abrir (formato no soportado o archivo corrupto)." | ffprobe falla | Verificar archivo |
| `VALIDATION_GPX_INVALID` | "El archivo GPX no tiene formato válido." | XML parse falla | Verificar GPX |
| `VALIDATION_GPX_TOO_FEW_POINTS` | "El GPX tiene muy pocos puntos para sincronizar (mínimo 2)." | < 2 trkpt | Verificar app de GPS |
| `VALIDATION_GPX_NOT_COVERING_VIDEO` | "El GPX no cubre la duración del video." | start/end no cuadran | Arrancar GPX antes del video |
| `PROCESSING_MODEL_LOAD_FAILED` | "El modelo de IA no está disponible. Contactá a soporte." | Python no carga `.pt` | Reportar al admin |
| `PROCESSING_VIDEO_CORRUPT_MID` | "El video se cortó a mitad del procesamiento. Reintentá con otro archivo." | OpenCV falla mid-loop | Reintentar con otro video |
| `PROCESSING_OUT_OF_MEMORY` | "El procesamiento excedió la memoria disponible. Probá con un video más corto." | OOM | Recortar video |
| `PROCESSING_DISK_FULL` | "No hay espacio en disco." | ENOSPC | Contactar admin |
| `PROCESSING_TIMEOUT` | "El procesamiento superó el tiempo máximo (20 min). Reintentá." | Cron US-08 | Eliminar y reintentar |
| `PROCESSING_STALLED` | "El procesamiento se interrumpió inesperadamente. Reintentá." | Worker muerto | Eliminar y reintentar |
| `PERSIST_TRANSACTION_FAILED` | "Error al guardar los resultados. Reintentá." | Prisma TX rollback | Eliminar y reintentar |
| `INTERNAL_UNKNOWN` | "Error inesperado. Contactá a soporte." | Catch-all | Reportar con ID del video |

## Patrón UI por tipo de superficie

| Superficie | Patrón |
|------------|--------|
| Formulario de upload | Inline debajo del campo problemático. Sin redirect. |
| Card de video en lista | Badge rojo "FAILED" + mensaje truncado. Click → expande con detalle + botón "Eliminar y reintentar" + botón "Reportar error". |
| Operaciones del detalle (PATCH, DELETE, GET) | Toast superior derecho + botón "Reintentar". Estado local de UI se preserva. |
| Network error genérico | Toast con mensaje genérico + "Reintentar". |
| Error crítico (server down) | Banner persistente arriba de la página: "El servidor no responde. Reintentá en unos minutos." |

## Flow "Eliminar y reintentar"

```mermaid
flowchart LR
    A[Card FAILED] --> B[Click 'Eliminar y reintentar']
    B --> C{Confirm con<br/>filename + fecha}
    C -->|cancelar| A
    C -->|confirmar| D[DELETE /videos/:id]
    D -->|204| E[Toast 'Video eliminado']
    E --> F[Abre formulario upload limpio]
    F --> G[Usuario re-adjunta archivos]
    G --> H[Upload normal US-02]
```

Nota: el formulario **no se pre-llena** con los archivos viejos (limitación de seguridad del browser).

## Mini-feature: Reportar error

### Flow
1. En cada error mostrado en UI, aparece un botón **"Reportar error"**.
2. Click → abre modal con:
   - Contexto pre-llenado (no editable): código de error, mensaje, videoId, timestamp, user-agent.
   - Textarea editable: "Contanos qué estabas haciendo cuando pasó" (opcional).
   - Botón "Enviar reporte" / "Cancelar".
3. Submit → `POST /bug-reports` con el contexto y la descripción.
4. Backend envía a **todos los canales configurados** (Discord, email, futuros).
5. Modal cierra + toast "Reporte enviado, gracias".

### Endpoint

```
POST /bug-reports
{
  "errorCode": "PROCESSING_OUT_OF_MEMORY",
  "errorMessage": "El procesamiento excedió la memoria...",
  "videoId": 42,
  "userDescription": "Subí un video de 1 min y a los 5 min me dio este error",
  "userAgent": "Mozilla/5.0 ...",
  "timestamp": "2026-05-23T18:42:11Z"
}
→ 202 Accepted (fire-and-forget envío a canales)
```

### Canales pluggables

Arquitectura: interfaz `IBugReportChannel` con N implementaciones. Se llaman todas las habilitadas en paralelo.

```typescript
interface IBugReportChannel {
  isEnabled(): boolean;
  send(report: BugReport): Promise<void>;
}
```

**Implementación 1 — Discord webhook** (recomendada para demo)
- Trivial: POST a una URL con JSON formateado.
- Gratis, sin auth, sin SMTP.
- ~15 líneas de código.

**Implementación 2 — Email SMTP**
- Vía `nodemailer`.
- Requiere SMTP host (Gmail con app password, SendGrid free tier, etc.).
- ~30 líneas.

**Implementación 3 — WhatsApp Business API** (futuro)
- Complejo: requiere verificación, número aprobado, plantillas.
- Twilio es alternativa más simple pero **paga por mensaje**.
- Documentado, no implementado en demo.

### Variables de entorno

| Variable | Default | Descripción |
|----------|---------|-------------|
| `BUG_REPORT_DISCORD_WEBHOOK_URL` | (vacío) | Si está seteada, envía a Discord. Formato: `https://discord.com/api/webhooks/...` |
| `BUG_REPORT_EMAIL_ENABLED` | `false` | Si `true`, intenta enviar por email. |
| `BUG_REPORT_EMAIL_TO` | (vacío) | Destinatario de los reportes. |
| `BUG_REPORT_EMAIL_FROM` | `noreply@pole-mapper.local` | Remitente. |
| `BUG_REPORT_SMTP_HOST` | (vacío) | SMTP server. |
| `BUG_REPORT_SMTP_PORT` | `587` | SMTP port. |
| `BUG_REPORT_SMTP_USER` | (vacío) | Auth user (gmail address por ej.). |
| `BUG_REPORT_SMTP_PASS` | (vacío) | Auth password (app password para Gmail). |
| `BUG_REPORT_WHATSAPP_ENABLED` | `false` | **Futuro.** No implementado. |
| `BUG_REPORT_WHATSAPP_API_URL` | (vacío) | **Futuro.** |
| `BUG_REPORT_WHATSAPP_TOKEN` | (vacío) | **Futuro.** |

**Si ningún canal está habilitado**: el endpoint `POST /bug-reports` igual devuelve `202` y loggea el reporte en el server (`bug-reports.log`). Garantiza que la UI no falla y el reporte queda registrado al menos en archivos.

### Formato del mensaje a Discord

```
🐛 **Bug Report — Pole Mapper**

**Código**: `PROCESSING_OUT_OF_MEMORY`
**Mensaje**: El procesamiento excedió la memoria disponible.
**Video ID**: 42
**Timestamp**: 2026-05-23 18:42:11

**Descripción del usuario**:
> Subí un video de 1 min y a los 5 min me dio este error

**User Agent**: Mozilla/5.0 ...

[Ver video en sistema](http://localhost:3000/videos/42/map)
```

### Formato del email

Asunto: `[Pole Mapper Bug] PROCESSING_OUT_OF_MEMORY - Video 42`

Body: similar al de Discord pero en HTML.

## Criterios de aceptación

- [ ] Cada falla deja `Video.status = FAILED` con `errorMessage` legible.
- [ ] El código de error aparece en la UI (greyed out junto al mensaje).
- [ ] El catálogo de errores está implementado como enum + diccionario.
- [ ] El `ExceptionFilter` global devuelve respuestas con shape consistente.
- [ ] Validación client-side antes de upload (extensión, size, MIME).
- [ ] Network errors muestran toast con "Reintentar".
- [ ] Botón "Reportar error" aparece en cada error mostrado.
- [ ] Modal de reporte permite agregar descripción opcional.
- [ ] `POST /bug-reports` envía a todos los canales habilitados en paralelo.
- [ ] Discord webhook funciona con formato Markdown rico.
- [ ] Email SMTP funciona si está configurado.
- [ ] WhatsApp queda con env vars + stub, no implementado.
- [ ] Endpoint devuelve `202` siempre (fire-and-forget); si ningún canal está activo, loggea en archivo.
- [ ] Endpoint `GET /videos/:id/processing-log` devuelve el log del procesamiento (visible en debug mode).
- [ ] Cron de US-08 marca FAILED jobs sin progreso > 20 min.

## TODO / pendientes

- **WhatsApp Business API**: documentado con env vars pero no implementado. Cuando se haga, implementar `WhatsAppBugReportChannel`.
- **Loop detection**: detectar si el mismo usuario sube el mismo archivo 3+ veces y falla → mensaje especial ("Parece haber un problema persistente").
- **Métricas en Grafana**: dashboard de tasa de fallos por código, futuro con Loki.
- **Persistencia de bug reports en BD**: tabla `BugReport` para auditar. Futuro con auth.
- **Adjuntar processing.log al bug report**: si el video falló durante PROCESSING, el log relevante se podría adjuntar (subir como attachment a Discord, attachment al email). Mejora.
- **Rate limit del bug report**: prevenir spam. Futuro.

## Notas de implementación

### Por qué fire-and-forget en `/bug-reports`

Si el endpoint esperara a confirmar el envío a Discord/email/etc., el usuario tendría que esperar la latencia de cada canal (a veces lenta). Peor: si Discord tarda 30s en responder, el usuario ve un spinner sin sentido.

Solución: el endpoint responde `202 Accepted` inmediato. El envío real es async. Si algún canal falla, queda en logs del server. El usuario igual ve "Reporte enviado" (porque la **intención** se cumplió: registrar el problema).

### Por qué loggear a archivo si no hay canales activos

En demo es probable que no haya Discord ni SMTP configurados. Pero el botón "Reportar error" igual tiene que funcionar (no podemos esconderlo si no hay canales: la UI no sabe).

Solución: si no hay canales, escribimos a `bug-reports.log` un JSON estructurado por reporte. El admin después los lee.

```json
{"event":"bug.reported","errorCode":"PROCESSING_OUT_OF_MEMORY","videoId":42,"userDescription":"...","ts":"..."}
```

### Por qué Discord como primer canal recomendado

- **Setup más simple posible**: crear un webhook en un canal de Discord toma 30 segundos. No requiere cuenta de servicio, OAuth, ni nada.
- **Gratis sin límite práctico**.
- **Formato rico**: markdown, embeds, colores, mentions.
- **Notificaciones nativas**: el equipo ya tiene Discord abierto. El bug llega como notificación.

Email es la segunda opción más usable. SMTP de Gmail con app password funciona en 5 minutos.

### Por qué el código de error visible en UI

Cuando un usuario reporta un bug, escribe descripciones imprecisas ("no anda"). Si en la pantalla aparece `PROCESSING_OUT_OF_MEMORY` (greyed out, monospace), el usuario puede copiarlo o leerlo por teléfono. Soporte sabe inmediatamente de qué tipo de error es sin hacer triage.

Es exactamente el patrón que usan Stripe, Sentry, GitHub, etc.

### El catálogo central como source of truth

El enum + diccionario vive en un solo archivo del backend (`src/errors/catalog.ts`). El frontend lo recibe vía endpoint `GET /errors/catalog` al cargar la app (cacheado). Garantiza que código + mensaje + acción están sincronizados.

Beneficio: traducir a otros idiomas es trivial (el diccionario se vuelve un mapa `código → { es, en, pt }`).
