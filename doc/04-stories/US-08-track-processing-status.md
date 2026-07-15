# US-08 — Consultar el estado del procesamiento

**Como** técnico
**quiero** ver en qué estado está mi video (fase actual, % de progreso, errores)
**para** saber cuándo y cómo se completan los resultados.

**Depende de**: US-02 (necesita el `videoId`).

## Descripción

Endpoint REST que devuelve el estado actual del `Video` con información rica: fase del procesamiento, % de progreso, metadatos del video, estadísticas de detección, y timestamps. La UI hace **polling** cada N segundos con backoff exponencial mientras el video no esté en estado terminal.

El campo `progress` se actualiza desde el worker que parsea las líneas `PROGRESS: N` emitidas por el script Python en stdout. El campo `status` avanza por una serie de fases discretas, cada una con timing esperado conocido, para que la UI muestre contexto al usuario ("Detectando postes...", "Sincronizando con GPS...").

## Decisiones cerradas

| Tema | Decisión |
|------|----------|
| Transporte | **Polling**. WebSocket queda anotado como mejora futura (contrato JSON idéntico → migración trivial). |
| Frecuencia de polling | Backoff exponencial desde la UI: **1s → 2s → 5s → 10s**, capped. |
| Estados granulares | **5 fases** dentro de PROCESSING (ver enum abajo). Cada una con timing esperado. |
| Info adicional en response | JSON expandido: filename, videoMetadata, detectionStats, timestamps. |
| Cálculo de ETA | **Frontend**, fórmula `(elapsedMs / progress) × (100 - progress)`. Backend no calcula. |
| Sanitización del `error` | Worker mapea exit codes y stderr a mensajes amigables. Detalle técnico solo en logs server. |
| Cache HTTP del response | `Cache-Control: public, max-age=300` si terminal (COMPLETED/FAILED); `Cache-Control: no-store` si activo. |
| Detección de workers muertos | **Cron cada 5 min** en NestJS: marca FAILED los videos con `status = PROCESSING_*` y `startedProcessingAt > MAX_PROCESSING_MINUTES`. |
| Healthcheck del server | Endpoint adicional `GET /health` con estado de `redis`, `db`. 10 líneas. |
| Logging de polls | **Solo errores se loggean**. Polls exitosos generan ruido inútil. En `DEBUG_MODE` se loggean todos. |
| Rate limiting | **No para demo.** Anotado como TODO de producción (`@nestjs/throttler`). |
| `Video.id` inexistente | `404 Not Found` con mensaje "Video no encontrado". |
| Estado del procesamiento luego del COMPLETED/FAILED | Inmutable. No hay transición de vuelta. La única salida es `DELETE /videos/:id` (US-12). |

## Cambios en el schema

```prisma
enum VideoStatus {
  PENDING                  // En cola, esperando worker
  PROCESSING_DETECTION     // Script Python corriendo YOLO + BoT-SORT
  PROCESSING_GPS_SYNC      // Worker sincronizando frames con GPX
  PROCESSING_POSITION      // Worker calculando posición final de postes
  PROCESSING_PERSIST       // Worker persistiendo en BD
  COMPLETED                // Listo, hay resultados
  FAILED                   // Falló en cualquier fase
}

model Video {
  // ... campos existentes ...
  status                 VideoStatus  @default(PENDING)
  progress               Int          @default(0)
  errorMessage           String?      @db.Text
  startedProcessingAt    DateTime?    // se setea al salir de PENDING
  completedAt            DateTime?    // se setea al llegar a COMPLETED o FAILED

  @@index([status])
  @@index([status, startedProcessingAt])  // para el cron de stalled workers
}
```

## Contrato del endpoint

### Request
```
GET /videos/:id/status
```

### Response 200
```json
{
  "id": 42,
  "filename": "recorrido_calle14.mp4",
  "status": "PROCESSING_DETECTION",
  "progress": 67,
  "error": null,
  "uploadedAt": "2026-05-23T14:32:00Z",
  "startedProcessingAt": "2026-05-23T14:32:03Z",
  "completedAt": null,
  "videoMetadata": {
    "durationMs": 60000,
    "fps": 30,
    "width": 1920,
    "height": 1080
  },
  "detectionStats": {
    "polesDetected": null,
    "framesProcessed": 1206,
    "totalFrames": 1800
  },
  "resultUrl": null
}
```

### Response cuando COMPLETED
```json
{
  "id": 42,
  "status": "COMPLETED",
  "progress": 100,
  "completedAt": "2026-05-23T14:39:18Z",
  "detectionStats": {
    "polesDetected": 12,
    "framesProcessed": 1800,
    "totalFrames": 1800
  },
  "resultUrl": "/videos/42/poles"
}
```

### Response cuando FAILED
```json
{
  "id": 42,
  "status": "FAILED",
  "progress": 47,
  "error": "El video no se pudo abrir (formato no soportado o archivo corrupto)",
  "completedAt": "2026-05-23T14:33:45Z"
}
```

### Response 404
```json
{ "statusCode": 404, "message": "Video no encontrado" }
```

## Mapping de errores

El worker convierte exit codes y stderr en mensajes legibles:

| Exit code | Mensaje al cliente | Loggeo interno |
|-----------|-------------------|----------------|
| `2` | "El video no se pudo abrir (formato no soportado o archivo corrupto)" | stderr completo |
| `3` | "El modelo de IA no está disponible. Contactá a soporte" | stderr completo |
| `4` | "Error durante el procesamiento. Reintentá o contactá a soporte" | stderr completo |
| `timeout` | "El procesamiento superó el tiempo máximo. Reintentá con un video más corto" | log del worker |
| `stalled` (cron) | "El procesamiento se interrumpió. Eliminá y reintentá" | log del cron |
| otro | "Error inesperado. Contactá a soporte" | stderr completo |

## Fases y timing esperado (para que la UI muestre contexto)

| Fase | Duración típica | % del progress total | Texto sugerido para UI |
|------|-----------------|----------------------|------------------------|
| PENDING | <30s | — | "En cola..." |
| PROCESSING_DETECTION | 5-15 min | 0-90% | "Detectando postes en el video..." |
| PROCESSING_GPS_SYNC | <5s | 90-95% | "Sincronizando con GPS..." |
| PROCESSING_POSITION | <2s | 95-99% | "Calculando posición de los postes..." |
| PROCESSING_PERSIST | <1s | 99-100% | "Guardando resultados..." |
| COMPLETED | — | 100% | "Listo. Click para ver el mapa." |
| FAILED | — | — | Mensaje del campo `error` + botón "Eliminar y reintentar" |

## Criterios de aceptación

- [ ] Endpoint `GET /videos/:id/status` devuelve el JSON expandido completo.
- [ ] Si el `id` no existe → `404` con mensaje legible.
- [ ] `status` refleja el estado real en la BD (incluye las 5 fases granulares).
- [ ] `progress` se actualiza al menos cada `PROGRESS_REPORT_EVERY` frames procesados durante PROCESSING_DETECTION.
- [ ] Cuando `status = FAILED`, `error` contiene un mensaje amigable mapeado del exit code.
- [ ] Cuando `status = COMPLETED`, `progress = 100`, `completedAt` está poblado, `resultUrl` apunta al endpoint de postes.
- [ ] `startedProcessingAt` se setea exactamente cuando el worker toma el job y arranca con PROCESSING_DETECTION.
- [ ] Headers `Cache-Control` correctos según estado (`no-store` para activo, `max-age=300` para terminal).
- [ ] Cron `detectStalledVideos` corre cada 5 min y marca FAILED los videos colgados >`MAX_PROCESSING_MINUTES`.
- [ ] Endpoint `GET /health` devuelve `{ status, redis, db }` con códigos 200/503 según corresponda.
- [ ] Polling exitoso no se loggea (salvo en `DEBUG_MODE`).

## Variables de entorno

| Variable | Default | Descripción |
|----------|---------|-------------|
| `MAX_PROCESSING_MINUTES` | `20` | Si un video está `PROCESSING_*` más que esto, el cron lo marca FAILED. |
| `STALLED_CHECK_INTERVAL_MINUTES` | `5` | Frecuencia del cron que detecta jobs muertos. |
| `STATUS_CACHE_SECONDS` | `300` | Tiempo de cache HTTP del response cuando el estado es terminal. |
| `PROGRESS_REPORT_EVERY` | `30` | (ya estaba en US-04) Frames entre cada `PROGRESS: N`. |

## TODO / pendientes

- **Migración a WebSocket** (futuro): el contrato JSON queda idéntico, solo cambia el transporte. NestJS soporta nativamente con `@nestjs/websockets`.
- **Rate limiting** (futuro): agregar `@nestjs/throttler` cuando vaya a producción.
- **ETA "inteligente"** (futuro): cuando tengamos histórico de muchos videos procesados, mover el cálculo de ETA al backend usando promedio por tipo de video.
- **Métricas / observabilidad** (futuro): exportar las fases y duraciones a Prometheus / Loki para dashboards en Grafana.
- **Hook de notificación** (futuro): cuando COMPLETED/FAILED, disparar webhook configurable (Slack, email).

## Notas de implementación

### Por qué cron + no `stalledInterval` de BullMQ

BullMQ tiene su propio mecanismo de `stalledInterval` que detecta jobs sin actividad. **Es más sutil** porque detecta jobs que el worker tomó pero no marcó como progresando.

Sin embargo:
- El estado de "stalled" vive solo en Redis. La BD no se entera.
- Si el worker está vivo pero corriendo lento sin emitir `PROGRESS:`, BullMQ no lo declara stalled.

Un **cron explícito sobre la BD** (`startedProcessingAt > X min` AND `status LIKE 'PROCESSING_%'`) es más simple, más auditable, y la lógica vive donde la verdad vive (la BD). Costo: 1 query cada 5 minutos. Trivial.

### Cómo el frontend usa los timings esperados

Cada fase tiene un texto y una duración típica. La UI puede mostrar:

```
[█████████░░░░░░░░░░░] 47%
Detectando postes en el video... (suele tardar 5-15 minutos)
Tiempo restante estimado: ~6 minutos
```

El "Tiempo restante estimado" lo calcula el frontend con la fórmula `(elapsed / progress) × (100 - progress)`. El texto contextual se elige por la fase actual.

### Healthcheck

```
GET /health
→ 200 { "status": "ok", "redis": "up", "db": "up" }
→ 503 { "status": "degraded", "redis": "down", "db": "up" }
```

Útil para:
- Docker healthcheck en `docker-compose.yml`.
- UI puede verificar al cargar si hay servicios caídos.
- Monitoreo externo (uptime checkers, Kubernetes liveness/readiness).
