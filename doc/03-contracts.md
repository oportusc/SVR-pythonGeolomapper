# Contratos — Interfaces entre componentes

> Define los contratos estables entre los componentes del sistema. El más crítico es el contrato **Node ↔ Python**, porque desacopla el worker de NestJS del script de inferencia.

---

## 1. Contrato Node ↔ Python (script de detección)

### Por qué importa

El script Python (`track_poles.py`) corre como subprocess del worker NestJS. Si el contrato cambia, ambos lados se rompen. Definir un contrato estable permite:
- Iterar el script Python sin tocar el backend.
- Migrar el script a un microservicio gRPC en el futuro reusando el mismo formato.
- Testear cada lado por separado con mocks.

### Invocación

El worker llama al script con `child_process.spawn`. El comando es:

```bash
python -u track_poles.py \
  --video <input.mp4> \
  --output-json <output.json> \
  --frames-dir <frames/video_<id>/> \
  --log <processing.log> \
  --model <model.pt> \
  --tracker botsort|bytetrack \
  --confidence 0.5 \
  --frame-skip 1 \
  --inference-size 640 \
  --warmup-seconds 2 \
  --bbox-padding 0.10 \
  --jpeg-quality 85 \
  --progress-every 30 \
  [--debug]
```

#### Argumentos

| Arg | Tipo | Obligatorio | Default | Env var equivalente | Descripción |
|-----|------|-------------|---------|---------------------|-------------|
| `--video` | path | sí | — | — | Ruta al archivo MP4 de entrada. |
| `--output-json` | path | sí | — | — | Ruta donde escribir el JSON de resultados. |
| `--frames-dir` | path | sí | — | — | Carpeta donde escribir los JPGs recortados. Se crea si no existe. |
| `--log` | path | sí | — | — | Ruta del archivo de log estructurado JSON-per-line. |
| `--model` | path | sí | — | `MODEL_PATH` | Ruta al modelo YOLOv8 fine-tuned `.pt`. |
| `--tracker` | enum | no | `botsort` | `TRACKER` | `botsort` o `bytetrack`. |
| `--confidence` | float | no | `0.5` | `CONFIDENCE_THRESHOLD` | Mínimo para conservar detección. |
| `--frame-skip` | int | no | `1` | `FRAME_SKIP` | Procesar 1 de cada N frames. >1 degrada tracking. |
| `--inference-size` | int | no | `640` | `INFERENCE_SIZE` | Resolución de inferencia YOLO. |
| `--warmup-seconds` | int | no | `2` | `WARMUP_SECONDS` | Segundos iniciales a descartar (vehículo detenido). |
| `--bbox-padding` | float | no | `0.10` | `BBOX_PADDING_PERCENT` | Padding alrededor del bbox al recortar JPG. |
| `--jpeg-quality` | int | no | `85` | `JPEG_QUALITY` | Calidad del JPG (1-100). |
| `--progress-every` | int | no | `30` | `PROGRESS_REPORT_EVERY` | Frames entre cada emisión de `PROGRESS:`. |
| `--debug` | flag | no | false | `DEBUG_MODE` | Activa logging verboso y conserva archivos intermedios. |

#### Por qué `python -u`

Sin la flag `-u`, Python buffera stdout cuando no es una TTY (caso del subprocess). Las líneas `PROGRESS: N` quedan en el buffer y nunca llegan al worker hasta que el proceso termina. `-u` fuerza unbuffered.

Alternativa: `print(..., flush=True)` en cada `print`. Más frágil. Usamos `-u`.

---

### Salida en stdout

El script emite líneas estructuradas. Cualquier otra línea es ignorada por el worker.

```
PROGRESS: 0
PROGRESS: 30
PROGRESS: 60
...
PROGRESS: 100
```

- Formato: `PROGRESS: <int 0-100>\n`.
- Frecuencia: cada `--progress-every` frames procesados.
- El worker parsea cada línea con regex `^PROGRESS:\s*(\d+)$` y hace `UPDATE Video SET progress = N`.

---

### Salida en stderr

Errores y warnings van a stderr. El worker captura stderr completo y lo guarda en el log para diagnosis. Los **N últimos caracteres** se preservan en `Video.errorMessage` si el proceso falla, después de sanitización.

Formato libre, pero recomendado:
```
[ERROR] Could not load model from /models/poles.pt: ...
[WARN] Frame 1342 has corrupt data, skipping
```

---

### Archivo `output.json` (resultado)

Escrito al finalizar con `exit 0`. El worker lo lee y persiste en BD.

```json
{
  "schemaVersion": "1.0",
  "videoMetadata": {
    "durationMs": 60000,
    "fps": 30.0,
    "width": 1920,
    "height": 1080,
    "totalFrames": 1800,
    "processedFrames": 1800
  },
  "processingMetadata": {
    "modelPath": "/models/poles.pt",
    "tracker": "botsort",
    "confidenceThreshold": 0.5,
    "frameSkip": 1,
    "inferenceSize": 640,
    "warmupSeconds": 2,
    "elapsedMs": 312500
  },
  "poles": [
    {
      "trackId": 1,
      "firstFrameNum": 12,
      "lastFrameNum": 287,
      "referenceFramePath": "frames/video_42/pole_1.jpg",
      "referenceFrameFrameNum": 142,
      "referenceFrameConfidence": 0.91,
      "measurements": [
        {
          "frameNumber": 12,
          "offsetMs": 400,
          "confidence": 0.87,
          "bbox": [320.5, 410.2, 388.7, 950.1]
        },
        {
          "frameNumber": 13,
          "offsetMs": 433,
          "confidence": 0.89,
          "bbox": [322.0, 409.8, 390.1, 951.4]
        }
      ]
    }
  ]
}
```

#### Notas sobre el formato

- **`schemaVersion`**: permite evolución del contrato. Si en el futuro cambia el formato, el worker puede soportar múltiples versiones o rechazar.
- **`videoMetadata`**: copia los metadatos extraídos por el script para auditoría (no se confía solo en ffprobe del worker).
- **`processingMetadata`**: registra qué parámetros se usaron en la corrida. Útil para reproducibilidad y debug.
- **`poles[]`**: cada poste con su track ID, rango de frames donde se vio, referencia al frame elegido para mostrar (con stats), y todas las mediciones.
- **`measurements[].offsetMs`**: tiempo real del frame, obtenido vía `cap.get(cv2.CAP_PROP_POS_MSEC)` (soporta VFR). **NUNCA** calculado como `frameNumber / fps`.
- **`bbox`**: array `[x1, y1, x2, y2]` en píxeles. No objeto para minimizar tamaño del JSON.
- **No incluye GPS**: el script Python no toca GPS. Todo lo geográfico lo hace el worker en US-05.
- **No incluye `cameraLatitude/Longitude` ni `lowConfidenceSync`**: esos campos los agrega el worker al persistir.

---

### Exit codes

| Código | Significado | Acción del worker | Código de error mapeado |
|--------|-------------|-------------------|--------------------------|
| `0` | Éxito, `output.json` válido | Leer JSON, sincronizar GPS, persistir | — |
| `1` | Error de argumentos del script | Falla, `INTERNAL_UNKNOWN` | `INTERNAL_UNKNOWN` |
| `2` | Video ilegible / corrupto | Falla con mensaje claro | `PROCESSING_VIDEO_CORRUPT_MID` |
| `3` | Modelo no se pudo cargar | Falla con mensaje claro | `PROCESSING_MODEL_LOAD_FAILED` |
| `4` | Error de runtime de inferencia (OOM, etc.) | Falla con mensaje claro (parsea stderr para distinguir OOM) | `PROCESSING_OUT_OF_MEMORY` o genérico |
| otros | Inesperado | Falla con mensaje genérico | `INTERNAL_UNKNOWN` |
| no termina en 20 min | Hang | Worker hace `process.kill(SIGTERM)` | `PROCESSING_TIMEOUT` |
| muere sin exit | Worker o Python crashea | Job sin `update` → cron lo marca FAILED | `PROCESSING_STALLED` |

Mapping completo en [US-13 §Catálogo de errores](04-stories/US-13-handle-failures.md).

---

### Log estructurado (`processing.log`)

Una línea JSON por evento. Listo para ingesta por Loki/Promtail sin transformación.

```jsonl
{"ts":"2026-05-23T14:32:03.123Z","level":"info","event":"start","videoPath":"/data/videos/42/video.mp4","modelPath":"/models/poles.pt"}
{"ts":"2026-05-23T14:32:04.456Z","level":"info","event":"model_loaded","elapsedMs":1333}
{"ts":"2026-05-23T14:32:04.789Z","level":"info","event":"frame","frame":0,"detections":0,"elapsedMs":33}
{"ts":"2026-05-23T14:32:05.821Z","level":"info","event":"frame","frame":30,"detections":2,"avgConfidence":0.78,"elapsedMs":31}
{"ts":"2026-05-23T14:32:06.452Z","level":"warn","event":"low_confidence_detection","frame":52,"trackId":3,"confidence":0.51}
{"ts":"2026-05-23T14:35:18.000Z","level":"info","event":"reference_frame_saved","trackId":1,"frame":142,"path":"frames/video_42/pole_1.jpg"}
{"ts":"2026-05-23T14:37:23.000Z","level":"info","event":"end","totalFrames":1800,"polesDetected":12,"totalElapsedMs":312000}
```

Campos comunes:
- `ts`: ISO 8601 UTC.
- `level`: `debug` | `info` | `warn` | `error`.
- `event`: tipo de evento (controlado).
- otros: específicos del evento.

En `--debug` además de los `info`/`warn` se incluyen `debug` events por cada detección de cada frame (mucho más volumen).

---

## 2. Contrato Worker ↔ Base de datos

### Transacción única para persistencia

Todo el resultado de un video se persiste en **una sola transacción Prisma**. Garantiza atomicidad: o se persisten todos los datos o ninguno.

```typescript
await prisma.$transaction(async (tx) => {
  // 1. GpsPoint[] (desde el GPX parseado)
  await tx.gpsPoint.createMany({ data: gpsPoints });

  // 2. Pole[] (calculados en US-06)
  for (const pole of poles) {
    const createdPole = await tx.pole.create({ data: pole });

    // 3. Measurement[] de este Pole (sincronizadas con GPS en US-05)
    await tx.measurement.createMany({
      data: pole.measurements.map(m => ({ ...m, poleId: createdPole.id }))
    });
  }

  // 4. Actualizar el Video a COMPLETED
  await tx.video.update({
    where: { id: videoId },
    data: { status: 'COMPLETED', progress: 100, completedAt: new Date() }
  });
});
```

Si cualquier operación falla, el rollback deja la BD limpia (el `Video` queda en `PROCESSING_PERSIST` momentáneamente, y el catch del worker lo marca `FAILED` con `PERSIST_TRANSACTION_FAILED`).

---

## 3. Contrato Frontend ↔ Backend (REST)

### Convenciones generales

- **Versionado**: por ahora no hay prefijo `/v1/`. Cuando se necesite, se agrega.
- **JSON en todas las respuestas** (excepto descargas binarias: `reference-frame`, `video file`).
- **Error envelope estándar NestJS**:
  ```json
  {
    "statusCode": 400,
    "errorCode": "VALIDATION_GPX_INVALID",
    "message": "El archivo GPX no tiene formato válido.",
    "error": "Bad Request"
  }
  ```
- **Cache headers**:
  - Recursos inmutables (frames, video files): `Cache-Control: public, max-age=31536000, immutable`.
  - Estados terminales (COMPLETED/FAILED): `Cache-Control: public, max-age=300`.
  - Estados activos (PENDING/PROCESSING_*): `Cache-Control: no-store`.
- **Headers de paginación**: no usados (volúmenes chicos por demo).

### Inventario de endpoints
Ver [PLAN.md §10](PLAN.md#10-api-rest--inventario-de-endpoints) y la historia respectiva para el contrato detallado de cada uno.

---

## 4. Contrato Frontend ↔ Browser storage (`localStorage`)

### `UI_DEBUG_MODE`

Toggle que activa la sección debug del sidebar (ver [US-10](04-stories/US-10-view-pole-detail.md)).

```typescript
localStorage.setItem('UI_DEBUG_MODE', 'true');
const isDebug = localStorage.getItem('UI_DEBUG_MODE') === 'true';
```

**Independiente del `DEBUG_MODE` del backend** (env var con sentido distinto).

### Cambios sin guardar en `Pole.infrastructure` (futuro)

[US-11](04-stories/US-11-edit-pole-attributes.md) deja documentado como TODO el autosave a localStorage para no perder cambios accidentales:

```typescript
localStorage.setItem(`pole-draft-${poleId}`, JSON.stringify({
  hasElectricity, plannedForFiber, installationNotes, ts: Date.now()
}));
```

Al cargar un poste, chequear si hay draft pendiente y ofrecer restaurar. **No implementado en demo.**

---

## 5. Contrato Backend ↔ Canales de bug reporting

Definido en [US-13](04-stories/US-13-handle-failures.md).

### Interfaz `IBugReportChannel`

```typescript
interface BugReport {
  errorCode: string;
  errorMessage: string;
  videoId?: number;
  userDescription?: string;
  userAgent?: string;
  timestamp: Date;
  link?: string;  // URL al recurso afectado
}

interface IBugReportChannel {
  isEnabled(): boolean;
  send(report: BugReport): Promise<void>;
}
```

### Implementaciones

| Channel | Implementación | Status |
|---------|----------------|--------|
| `DiscordWebhookChannel` | POST a `BUG_REPORT_DISCORD_WEBHOOK_URL` con embed Markdown | demo |
| `EmailSmtpChannel` | nodemailer con `BUG_REPORT_SMTP_*` | demo (opcional) |
| `WhatsAppChannel` | Twilio o WhatsApp Business API | futuro |
| `FileLogChannel` | Append a `bug-reports.log` | fallback siempre activo |

El servicio `BugReporterService` itera todas las implementaciones, llama a `isEnabled()`, y para las que devuelven `true` ejecuta `send()` en paralelo. Errores individuales se loggean pero no se propagan (fire-and-forget).

---

## 6. Contrato BullMQ — job `process-video`

### Definición del job

```typescript
queue.add('process-video', { videoId: number });
```

Body simple: solo el `videoId`. Todo lo demás lo lee el worker de la BD.

### Configuración

```typescript
{
  attempts: 1,                   // sin reintento automático (US-03)
  removeOnComplete: true,        // limpia jobs exitosos
  removeOnFail: false,           // conserva jobs fallidos para debug
  timeout: 20 * 60 * 1000,       // 20 min, alineado con MAX_PROCESSING_MINUTES
}
```

### Handler del worker

```typescript
@Processor('process-video')
class VideoProcessor {
  async process(job: Job<{ videoId: number }>) {
    const { videoId } = job.data;
    const video = await this.prisma.video.findUnique({ where: { id: videoId } });

    if (!video) {
      // Video borrado mientras el job estaba en cola (US-12 dequeue + defensive worker)
      this.logger.warn({ event: 'video.missing', videoId });
      return;
    }

    // ... pipeline US-04 → US-05 → US-06 → US-07 → persistencia
  }
}
```

---

## 7. Resumen de archivos por video en disco

Layout consolidado en `<STORAGE_PATH>/videos/<id>/`:

| Archivo | Producido por | Consumido por | Borrado por |
|---------|---------------|---------------|-------------|
| `video.mp4` | US-02 | script Python (US-04), endpoint `/videos/:id/file` (US-10) | cascade DELETE (US-12) |
| `track.gpx` | US-02 | worker para parsear (US-05) | cascade DELETE (US-12) |
| `frames/pole_<trackId>.jpg` | script Python (US-07) | endpoint `/poles/:id/reference-frame` (US-07, US-10) | cascade DELETE (US-12) |
| `processing.log` | script Python (US-04, US-13) | endpoint `/videos/:id/processing-log` (US-13) | cascade DELETE (US-12) |
| `output.json` | script Python (US-04) | worker para leer resultados | cascade DELETE (US-12) |

---

## 8. Versionado del contrato

### Política

- **Cambios compatibles** (agregar campos opcionales, agregar enum values): no requieren bump.
- **Cambios incompatibles** (renombrar campos, cambiar tipos): bump `schemaVersion` en `output.json` y el worker valida.

### Histórico

| Versión | Fecha | Cambios |
|---------|-------|---------|
| `1.0` | 2026-05 | Versión inicial. Documentada en este archivo. |

---

*Cualquier cambio en estos contratos debe ser discutido y reflejado acá antes de tocar código.*
