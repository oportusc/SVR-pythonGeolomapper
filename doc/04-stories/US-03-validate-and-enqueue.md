# US-03 — Validar archivos y encolar procesamiento

**Como** sistema
**quiero** validar que el video y el GPX son procesables y encolar el trabajo
**para** procesarlos de forma asíncrona sin bloquear al usuario.

**Depende de**: US-02.
**Bloqueada parcialmente por US-01**: el margen de tolerancia GPX↔video depende del plan de sync. Se implementa con **Plan A provisional** (5 segundos de margen, asumiendo apretar ambos botones a la vez).

## Descripción

Inmediatamente después de que US-02 crea el `Video` en estado `PENDING`, esta historia hace **validaciones profundas** (que no se hicieron en el upload porque tardarían demasiado) y encola un job en BullMQ. La validación se ejecuta **async** después del response al cliente, así el usuario no espera.

Si la validación falla, el `Video.status` queda en `FAILED` con `errorMessage` y nunca se encola. El usuario lo ve por polling de US-08.

Si pasa, se llama a `queue.add('process-video', { videoId })` y el worker (US-04) eventualmente lo toma.

## Decisiones cerradas

| Tema | Decisión |
|------|----------|
| Cuándo se ejecuta | Async después del response de upload. Disparado por un servicio `VideoValidationService` invocado al final del handler. |
| Herramienta para metadatos del video | **`ffprobe`** (parte de ffmpeg). Extrae `durationMs`, `fps`, `width`, `height`, codec. |
| Librería para parsear GPX | **`gpxparser`** (npm), misma decisión que US-05. |
| Validaciones rápidas | 1) Video se puede abrir con `ffprobe`. 2) GPX es XML válido y tiene ≥2 puntos `<trkpt>` (US-05 requiere mínimo para interpolar). 3) Codec del video es H.264. 4) Resolución ≤ 1920×1080. 5) Cobertura temporal del GPX vs video. |
| Margen de tolerancia GPX vs video (Plan A) | El GPX debe cubrir la duración del video con un margen de `GPX_COVERAGE_MARGIN_SECONDS` (default `5 s`). Es decir: `gpxStart ≤ videoStart + 5s` y `gpxEnd ≥ videoEnd - 5s`. |
| Validación de fecha (GPX de otro día) | Si la diferencia entre `gpxStart` y la `uploadedAt` del video es > 30 días, emitir **warning en log** pero no fallar (puede ser legítimo: subida tardía). |
| Donde corre la validación | Servicio aparte (`VideoValidationService`), no en el controller. Invocado desde el handler de upload con `setImmediate` o como tarea del event loop. |
| BullMQ — configuración | `attempts: 1` (sin reintento automático), `removeOnComplete: true`, `removeOnFail: false` (conservar para debug). |
| BullMQ — donde corre el worker | **Mismo proceso de NestJS** en demo. Separable a worker dedicado en producción. |
| Códigos de error usados | `VALIDATION_VIDEO_UNREADABLE`, `VALIDATION_GPX_INVALID`, `VALIDATION_GPX_TOO_FEW_POINTS`, `VALIDATION_GPX_NOT_COVERING_VIDEO` (catálogo en US-13). |
| Persistir metadatos extraídos | Sí: actualizar `Video` con `durationMs`, `fps`, `width`, `height` al final de la validación. |

## Flujo

```mermaid
sequenceDiagram
    participant API as NestJS API
    participant VAL as VideoValidationService
    participant FF as ffprobe
    participant GPX as gpxparser
    participant DB as PostgreSQL
    participant Q as BullMQ

    API->>VAL: validate(videoId) [async, después del response]
    VAL->>FF: extract metadata (path)
    FF-->>VAL: { durationMs, fps, width, height, codec }
    alt video no se abre / codec no soportado
        VAL->>DB: UPDATE Video status=FAILED, errorMessage
    else metadata OK
        VAL->>GPX: parse(path)
        GPX-->>VAL: trkpts[]
        alt GPX inválido / muy pocos puntos
            VAL->>DB: UPDATE Video status=FAILED
        else GPX OK
            VAL->>VAL: check coverage gpx vs video
            alt no cubre con margen
                VAL->>DB: UPDATE Video status=FAILED
            else todo OK
                VAL->>DB: UPDATE Video durationMs, fps, width, height
                VAL->>Q: queue.add('process-video', { videoId })
            end
        end
    end
```

## Criterios de aceptación

- [ ] `VideoValidationService.validate(videoId)` se ejecuta async después del response de upload.
- [ ] `ffprobe` extrae `durationMs`, `fps`, `width`, `height`, `codec` del video.
- [ ] Si `ffprobe` falla → `Video.status = FAILED` con `VALIDATION_VIDEO_UNREADABLE`.
- [ ] Si el codec no es H.264 → `FAILED` con `UPLOAD_INVALID_FORMAT` (sí, este código se reusa).
- [ ] Si la resolución > 1920×1080 → `FAILED` con mensaje claro.
- [ ] `gpxparser` lee todos los `<trkpt>` del GPX.
- [ ] Si el GPX no parsea o tiene < 2 puntos → `FAILED` con `VALIDATION_GPX_TOO_FEW_POINTS` o `VALIDATION_GPX_INVALID`.
- [ ] Verificar cobertura temporal: `gpxStart ≤ videoStart + GPX_COVERAGE_MARGIN_SECONDS` y `gpxEnd ≥ videoEnd - GPX_COVERAGE_MARGIN_SECONDS`.
- [ ] Si no cubre → `FAILED` con `VALIDATION_GPX_NOT_COVERING_VIDEO`.
- [ ] Si la fecha del GPX vs `uploadedAt` difiere > 30 días → log warning, NO fallar.
- [ ] Metadatos del video se persisten en BD (`durationMs`, `fps`, `width`, `height`).
- [ ] Si todo OK → `queue.add('process-video', { videoId })`.
- [ ] `Video.status` queda `PENDING` (el worker lo cambia a `PROCESSING_DETECTION` cuando arranque, US-08).
- [ ] Job de BullMQ configurado con `attempts: 1`, `removeOnComplete: true`, `removeOnFail: false`.

## Variables de entorno

| Variable | Default | Descripción |
|----------|---------|-------------|
| `GPX_COVERAGE_MARGIN_SECONDS` | `5` | Margen aceptado entre el rango temporal del GPX y la duración del video. Plan A asume sync casi perfecta; planes B+ ajustan este margen. |
| `MAX_VIDEO_WIDTH` | `1920` | Resolución máxima permitida. |
| `MAX_VIDEO_HEIGHT` | `1080` | Resolución máxima permitida. |
| `ACCEPTED_VIDEO_CODECS` | `h264` | Lista separada por comas. Por ahora solo H.264. |

## TODO / pendientes

- **Validar checksum/integridad del MP4**: a veces el archivo sube parcial. `ffprobe` lo detecta indirectamente (no abre), pero un hash de chunks daría más certeza.
- **Soporte para múltiples codecs**: HEVC/H.265 podrían sumarse en el futuro con transcoding previo.
- **Validar que el GPX tenga timestamps en cada `<trkpt>`**: algunos GPX exportados sin tiempo no sirven. Falla útil de detectar acá.
- **Resumir validación en un solo paso vs varios**: actualmente cada validación es un await secuencial. Para videos grandes ffprobe puede tardar 1-2s. Aceptable. Si crece, optimizar.
- **Métricas de validación**: tasa de fallo por tipo. Futuro con Loki.

## Notas de implementación

### Por qué async después del response

Si validáramos sincrónicamente en el handler de upload:
- ffprobe tarda 1-2s para videos de 200 MB.
- El usuario espera ese tiempo extra después de la subida ya larga.
- Si el server reinicia durante la validación, el upload queda "en limbo".

Haciéndolo async:
- El usuario ve `PENDING` inmediato.
- Si la validación falla, el polling de US-08 le muestra `FAILED` en el siguiente refresh.
- Si el server reinicia, el `Video` queda en `PENDING` para siempre. El cron de US-08 (que detecta stalled) lo va a marcar `FAILED` después de 20 min.

### Margen de 5 segundos para Plan A

Plan A asume que el operador apreta ambos botones "a la vez", con error típico de 0.5-2s y máximo razonable de 5s. Con `GPX_COVERAGE_MARGIN_SECONDS = 5`:
- El GPX puede empezar hasta 5s después del video o terminar 5s antes.
- Si el desfase supera 5s, probablemente hubo un error del operador → mejor fallar y avisar.

Si se elige Plan B+ (marker visual, audio sync, etc.), este margen puede ajustarse o desactivarse porque el sync es preciso.

### Por qué la validación detallada NO está en el upload

Misma lógica que US-02: separar validación rápida (upload) de validación profunda (background) mejora UX y reduce ventanas de error.

### Re-validación

¿Qué pasa si quiero re-validar un video que falló? Mismo mecanismo que US-13: `DELETE /videos/:id` + re-subir. La validación se ejecuta de nuevo desde cero. Sin endpoint de "retry validation".
