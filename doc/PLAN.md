# Pole Mapper — Plan del Proyecto

> Sistema de mapeo georreferenciado de postes de luz mediante visión por computadora, para planificación de instalaciones de electricidad y fibra óptica.

---

## 1. ¿Qué es esto?

Una herramienta que toma un **video grabado desde una cámara montada en un vehículo** + un **track GPS** (archivo GPX grabado en paralelo desde un celular), detecta automáticamente los postes de luz, y los muestra **georreferenciados en un mapa interactivo**. Cada poste detectado puede marcarse con atributos (tiene electricidad, planificado para fibra, notas técnicas) y reportar errores a soporte.

**Caso de uso real**: un técnico recorre una cuadra (o conjunto de cuadras) en vehículo, graba el recorrido con una cámara fija en el techo + GPX del celular, sube los archivos, y obtiene un mapa con la posición de cada poste para planificar el tendido.

---

## 2. ¿Por qué importa?

Hoy, mapear los postes de una zona requiere que un técnico vaya a la calle, tome notas a mano, las pase a una planilla y las geolocalice manualmente. Con este sistema, el mismo técnico **solo graba**: el resto es automático. Reduce horas de trabajo de campo y elimina el error de transcripción.

---

## 3. El flujo en una imagen

```mermaid
flowchart LR
    A[Tecnico graba<br/>video + GPX<br/>en la calle] --> B[Sube ambos<br/>archivos]
    B --> C[YOLO detecta<br/>postes en cada frame]
    C --> D[Sistema cruza<br/>cada frame con su<br/>posicion GPS]
    D --> E[Cada poste obtiene<br/>una lat/lon final<br/>+ lado izq/der]
    E --> F[Mapa con marcadores<br/>clicables + filtros]
    F --> G[Tecnico edita<br/>atributos por poste<br/>y reporta errores]
```

---

## 4. Hardware (Escenario B: cámara + celular)

La cámara y el celular son **dos dispositivos independientes**:

```
   ┌────────────────────────────┐
   │  Cámara montada en techo   │  ← graba video MP4
   │  (campo de visión: calle)  │
   └────────────────────────────┘
              │  (mismo vehículo, distintos relojes)
   ┌────────────────────────────┐
   │  Celular en la cabina      │  ← graba GPX (1 pto/seg)
   └────────────────────────────┘
```

Esto introduce el **problema del desfase entre relojes** que se documenta en [US-01](04-stories/US-01-capture-field-data.md). Para la demo arrancamos con **Plan A** (apretar ambos botones a la vez, asumiendo error de 4-16 m) y queda abierta la decisión final entre planes B1 (marker visual), C (audio sync), D (motion detection) o E (app custom). El roadmap incluye migrar a **cámara con GPS embebido (GoPro Hero 5+ o similar)** como solución definitiva.

---

## 5. Decisiones técnicas clave

| Decisión | Elección | Por qué |
|---|---|---|
| Lenguaje backend | **NestJS + TypeScript** | Modularidad, ecosistema maduro, integra con BullMQ y Prisma |
| Base de datos | **PostgreSQL 15+** (dev y prod) | Evita la fricción de migrar SQLite→Postgres |
| ORM | **Prisma** | Tipado fuerte, migraciones explícitas |
| Cola de jobs | **BullMQ + Redis** | Bull deprecated; BullMQ es el sucesor activo |
| Detección | **YOLOv8 fine-tuned** (clase única: `pole`) | COCO no tiene clase "poste" |
| Tracking | **BoT-SORT** | Tiene Camera Motion Compensation, mejor para cámara móvil |
| GPS | **Archivo GPX separado**, sincronizado por timestamp | Hardware: cámara + celular |
| Coordenadas | **WGS84 (lat/lon)**, sin proyección | El GPS del celular ya lo entrega así; Leaflet lo consume directo. SIRGAS/UTM no se necesita en demo |
| Interpolación GPS | **Catmull-Rom** | Suaviza curvas y cambios de calle mejor que lineal |
| Lateralidad del poste (izq/der) | **Heurística**: centroide del bbox + heading + offset de 3 m perpendicular | Postes a ambos lados de la calle quedan separados visualmente |
| Mapa frontend | **Leaflet + OpenStreetMap** | Gratis, sin API key, cobertura urbana de Chile excelente |
| Velocidad del vehículo | **Derivada del GPS** (Haversine entre puntos) | Más precisa que `SpeedEstimator`, no requiere calibración |
| Comunicación Node↔IA | `child_process.spawn` + JSON en disco | Simple, migrable a microservicio gRPC en producción |
| Frontend | **HTML + vanilla JS + Leaflet vía CDN** | Suficiente para demo, sin build system |
| Bug reporting | **Discord webhook** (primario) + **email SMTP** (secundario) | Cero setup, gratis. WhatsApp queda como futuro |
| Observabilidad | **Logs estructurados JSON** (formato Loki-compatible) | Migrable a Loki/Grafana sin cambios |

---

## 6. Arquitectura general

```mermaid
flowchart LR
    User[Tecnico]
    UI[Frontend HTML + Leaflet]
    API[NestJS API]
    Q[BullMQ]
    R[(Redis)]
    W[Worker NestJS]
    PY[Script Python<br/>YOLO + BoT-SORT]
    DB[(PostgreSQL)]
    FS[/Storage local<br/>videos/id/*/]
    DISC[Discord webhook]
    SMTP[Email SMTP]

    User -->|HTTP| UI
    UI -->|REST| API
    API -->|enqueue| Q
    Q <-->|jobs| R
    Q -->|consume| W
    W -->|spawn| PY
    PY -->|JSON + JPGs<br/>+ processing.log| FS
    W -->|lee JSON<br/>sync GPX<br/>calcula posicion| DB
    API -->|read/write| DB
    API -->|serve video/JPG/log| FS
    API -.->|POST /bug-reports| DISC
    API -.->|POST /bug-reports| SMTP
```

**Punto clave**: el script Python **no sabe nada de GPS**. Solo hace visión por computadora. La sincronización entre frames y coordenadas la hace el worker de NestJS después.

---

## 7. ¿Cómo se sincronizan video y GPS?

```mermaid
flowchart LR
    A[Frame 45 del video<br/>offsetMs = 1500] --> C{Lookup por<br/>tiempo}
    B[Punto GPX en<br/>t = 1500 ms<br/>lat=-33.45 lon=-70.65] --> C
    C --> D[Frame 45 tiene<br/>posicion -33.45, -70.65]
    D --> E[YOLO detecto un poste<br/>en frame 45 -> ese poste<br/>esta ahi]
```

1. El video tiene **30 frames/seg**.
2. El GPX tiene **1 punto/seg** (precisión típica del celular).
3. Para cada frame se interpola la posición con **Catmull-Rom** entre los puntos GPX vecinos.
4. Si YOLO detecta un poste en ese frame, ese poste hereda la posición GPS.
5. Cada poste se ve en N frames consecutivos → tomamos la **mediana** de todas sus posiciones (robusta a outliers).
6. Se aplica un **offset lateral de ~3 m perpendicular a la dirección de marcha** según el bbox esté en la mitad izq/der del frame. Resultado: postes en ambos lados de la calle quedan separados en el mapa.

**Precisión esperada**: 3-5 m (con offset lateral). Sin offset: 5-10 m, postes "sobre la calle".

---

## 8. Estados del procesamiento de un video

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> PROCESSING_DETECTION: worker toma el job
    PROCESSING_DETECTION --> PROCESSING_GPS_SYNC: YOLO+tracker OK
    PROCESSING_GPS_SYNC --> PROCESSING_POSITION: sync OK
    PROCESSING_POSITION --> PROCESSING_PERSIST: posiciones OK
    PROCESSING_PERSIST --> COMPLETED: transacción OK
    PROCESSING_DETECTION --> FAILED: error en cualquier fase
    PROCESSING_GPS_SYNC --> FAILED
    PROCESSING_POSITION --> FAILED
    PROCESSING_PERSIST --> FAILED
    COMPLETED --> [*]: DELETE /videos/:id
    FAILED --> [*]: DELETE /videos/:id
    PENDING --> [*]: DELETE /videos/:id
```

Cada fase tiene timing esperado (ver [US-08](04-stories/US-08-track-processing-status.md)):
- `PENDING`: <30 s
- `PROCESSING_DETECTION`: 5-15 min (el grueso)
- `PROCESSING_GPS_SYNC`: <5 s
- `PROCESSING_POSITION`: <2 s
- `PROCESSING_PERSIST`: <1 s

Si un video se cuelga >20 min sin progreso, un cron lo marca `FAILED` automáticamente.

---

## 9. Modelo de datos (overview)

Detalle completo de cada entidad en su historia respectiva (referencias abajo).

```
Video                                          ← US-02, US-08, US-12
  ├── filename, filePath, fileHash (SHA-256 @unique)
  ├── durationMs, fps, width, height, tracker, recordedAt
  ├── status (enum VideoStatus 7 estados)
  ├── progress (0-100), errorMessage
  ├── uploadedAt, startedProcessingAt, completedAt
  └── tiene muchos:
      ├── GpsPoint   ← US-05  (cada punto del track GPX)
      │   ├── offsetMs, latitude, longitude, altitude, speedKmh
      │   └── isOutlier (true si supera GPS_MAX_SPEED_KMH)
      │
      └── Pole       ← US-06
          ├── trackId (único por video, no global)
          ├── latitude, longitude (con offset lateral aplicado)
          ├── rawMidLatitude, rawMidLongitude (mediana sin offset, debug)
          ├── side (PoleSide: LEFT | RIGHT | UNKNOWN)
          ├── headingDegrees (dirección del vehículo)
          ├── firstFrameNum, lastFrameNum
          ├── referenceFramePath (US-07)
          ├── measurementCount, avgConfidence, positionStdDevMeters
          ├── lowConfidencePosition
          ├── hasElectricity, plannedForFiber, installationNotes  ← US-11
          ├── createdAt, updatedAt
          └── tiene muchas:
              └── Measurement   ← US-04 (datos brutos) + US-05 (sync GPS)
                  ├── frameNumber, offsetMs, confidence
                  ├── bboxX1, bboxY1, bboxX2, bboxY2
                  ├── cameraLatitude, cameraLongitude
                  └── lowConfidenceSync (hueco grande en GPX)
```

Enums: `VideoStatus` (7 estados, US-08), `TrackerType` (BOTSORT|BYTETRACK, US-04), `PoleSide` (LEFT|RIGHT|UNKNOWN, US-06).

---

## 10. API REST — Inventario de endpoints

| Método | Endpoint | Historia | Descripción |
|--------|----------|----------|-------------|
| POST | `/videos/upload` | US-02 | Sube video + GPX (multipart). Devuelve `videoId`. |
| GET | `/videos` | US-09, US-12 | Lista de videos. Filtros: `?status=`. |
| GET | `/videos/:id/status` | US-08 | Estado del procesamiento + métricas. |
| GET | `/videos/:id/poles` | US-09 | Lista de postes del video con posiciones y atributos. |
| GET | `/videos/:id/gps-track` | US-09 | Track del recorrido para dibujar polyline. |
| GET | `/videos/:id/file` | US-10 | Archivo MP4 con soporte de Range requests. |
| GET | `/videos/:id/processing-log` | US-13 | Log del procesamiento (visible en debug mode). |
| DELETE | `/videos/:id` | US-12 | Borra video + cascada + archivos. |
| GET | `/poles/:id` | US-10 | Detalle completo del poste. |
| GET | `/poles/:id/reference-frame` | US-07 | JPG del recorte del poste. |
| PATCH | `/poles/:id/infrastructure` | US-11 | Edita atributos (hasElectricity, plannedForFiber, installationNotes). |
| POST | `/poles/:id/reanalyze` | US-15 (futuro) | Re-procesa un solo poste con parámetros más exigentes. |
| POST | `/bug-reports` | US-13 | Envía reporte a canales configurados (Discord/email). |
| GET | `/errors/catalog` | US-13 | Catálogo de códigos de error (i18n-ready). |
| GET | `/health` | US-08 | Healthcheck (Redis, DB). |

---

## 11. Variables de entorno (resumen)

Cada historia detalla sus variables. Acá el inventario consolidado por categoría:

**Infraestructura**
- `DATABASE_URL`, `REDIS_URL`, `STORAGE_PATH`

**Detección + tracker** (US-04)
- `MODEL_PATH`, `TRACKER`, `CONFIDENCE_THRESHOLD`, `FRAME_SKIP`, `WARMUP_SECONDS`, `INFERENCE_SIZE`, `PROGRESS_REPORT_EVERY`

**Procesamiento + timeout** (US-04, US-08)
- `MAX_PROCESSING_MINUTES`, `STALLED_CHECK_INTERVAL_MINUTES`, `DEBUG_MODE` (backend), `STATUS_CACHE_SECONDS`

**Sincronización GPS** (US-05)
- `GPS_MAX_SPEED_KMH`, `GPS_GAP_WARNING_SECONDS`, `SYNC_OFFSET_MS`

**Posición + lateralidad** (US-06)
- `MIN_MEASUREMENTS_PER_POLE`, `INCLUDE_LOW_CONFIDENCE_IN_MEDIAN`, `LOW_CONFIDENCE_POSITION_THRESHOLD`, `POSITION_STDDEV_WARN_METERS`, `ENABLE_LATERAL_OFFSET`, `LATERAL_OFFSET_METERS`, `LATERAL_AMBIGUITY_BAND`

**Frame de referencia** (US-07)
- `BBOX_PADDING_PERCENT`, `JPEG_QUALITY`, `IMAGE_FORMAT`

**Upload** (US-02)
- `MAX_UPLOAD_MB`

**Bug reporting** (US-13)
- `BUG_REPORT_DISCORD_WEBHOOK_URL`
- `BUG_REPORT_EMAIL_ENABLED`, `BUG_REPORT_EMAIL_TO`, `BUG_REPORT_EMAIL_FROM`
- `BUG_REPORT_SMTP_HOST`, `BUG_REPORT_SMTP_PORT`, `BUG_REPORT_SMTP_USER`, `BUG_REPORT_SMTP_PASS`
- `BUG_REPORT_WHATSAPP_*` (futuro, no implementado)

**Notas**:
- `DEBUG_MODE` (backend, env var) = comportamiento verbose del worker/script Python.
- `UI_DEBUG_MODE` (frontend, localStorage) = mostrar sección debug en la UI. Son **independientes**.

---

## 12. Lista de historias

Cada historia tiene su archivo en [`04-stories/`](04-stories/).

| ID | Título | Capa | Estado |
|---|---|---|---|
| [US-01](04-stories/US-01-capture-field-data.md) | Capturar video y track GPX en campo | Procedimiento | ✅ refinada (plan de sync pendiente) |
| [US-02](04-stories/US-02-upload-video-and-gpx.md) | Subir video + GPX al sistema | Backend / UI | ✅ refinada (Plan A provisional) |
| [US-03](04-stories/US-03-validate-and-enqueue.md) | Validar archivos y encolar procesamiento | Backend | ✅ refinada (Plan A provisional) |
| [US-04](04-stories/US-04-detect-poles.md) | Detectar postes en el video (YOLO + BoT-SORT) | IA / Worker | ✅ refinada |
| [US-05](04-stories/US-05-sync-frames-with-gps.md) | Sincronizar detecciones con coordenadas GPS | Worker | ✅ refinada |
| [US-06](04-stories/US-06-derive-pole-position.md) | Calcular posición final + lateralidad del poste | Worker | ✅ refinada |
| [US-07](04-stories/US-07-generate-reference-frame.md) | Generar frame de referencia por poste | Worker | ✅ refinada |
| [US-08](04-stories/US-08-track-processing-status.md) | Consultar estado del procesamiento | Backend / UI | ✅ refinada |
| [US-09](04-stories/US-09-view-poles-on-map.md) | Visualizar los postes en un mapa interactivo | UI | ✅ refinada |
| [US-10](04-stories/US-10-view-pole-detail.md) | Ver detalle de un poste (sidebar + video player) | UI | ✅ refinada |
| [US-11](04-stories/US-11-edit-pole-attributes.md) | Editar atributos de infraestructura | Backend / UI | ✅ refinada |
| [US-12](04-stories/US-12-delete-video.md) | Eliminar video + cascade + cleanup | Backend / UI | ✅ refinada |
| [US-13](04-stories/US-13-handle-failures.md) | Manejo de errores + bug reporting | Backend / UI | ✅ refinada |
| [US-14](04-stories/US-14-dataset-bootstrap-pipeline.md) | Dataset bootstrap pipeline | Side-project | 📦 pincelazo (post-demo) |
| [US-15](04-stories/US-15-on-demand-pole-reanalysis.md) | Re-análisis de un poste a pedido | Backend / UI | 📦 pincelazo (post-demo) |

---

## 13. Alcance — lo que queda **fuera** de la demo

- Autenticación / roles de usuario.
- Deduplicación entre videos (postes duplicados si pasás dos veces por la misma cuadra).
- Cancelación de jobs en ejecución (cron de 20 min los destraba como FAILED).
- Job de limpieza automática de archivos huérfanos.
- Múltiples workers distribuidos (requiere storage compartido).
- Mapas oficiales (IDE Chile, capas catastrales). Solo OpenStreetMap.
- Conversión a coordenadas oficiales (SIRGAS/UTM).
- Estimación avanzada de distancia al poste (bbox + altura + bearing). Usamos posición del vehículo + offset lateral.
- Notificaciones automáticas (email/push). Solo bug reports a pedido.
- Métricas/dashboards (Grafana). Logs estructurados están listos para Loki cuando se quiera.
- Mobile responsive completo (layout colapsable documentado pero no implementado).
- WhatsApp para bug reports (Discord + email cubren la demo).

---

## 14. Stack final

```
┌─────────────────────────────────────────────────────┐
│  Frontend: HTML + vanilla JS + Leaflet + OSM        │
├─────────────────────────────────────────────────────┤
│  Backend:  NestJS + TypeScript + Prisma             │
│  Queue:    BullMQ + Redis                           │
│  DB:       PostgreSQL 15+                           │
│  IA:       Python 3.10 + Ultralytics YOLOv8         │
│            + BoT-SORT + OpenCV + gpxparser          │
├─────────────────────────────────────────────────────┤
│  Storage local: filesystem (migrable a S3)          │
│  Infra: docker-compose (postgres, redis, nestjs)    │
│  Observability: logs JSON estructurados (Loki-ready)│
│  Bug reports: Discord webhook + email SMTP          │
└─────────────────────────────────────────────────────┘
```

---

## 15. Storage layout

```
<STORAGE_PATH>/
  videos/
    42/
      video.mp4
      track.gpx
      frames/
        pole_7.jpg
        pole_9.jpg
        ...
      processing.log
      output.json
  bug-reports.log    ← fallback si no hay canales configurados
```

Cada video tiene una carpeta autocontenida. Borrar = `rm -rf videos/<id>/`.

---

## 16. Próximos pasos

1. **Cerrar US-01**: decidir plan de sincronización definitivo (entre A, B1, B2, C, D, E o F) con tu compañero.
2. **`02-data-model.md`**: consolidar el schema Prisma completo en un solo archivo navegable.
3. **`03-contracts.md`**: documentar el contrato JSON Node↔Python en detalle.
4. **`docker-compose.yml`**: armar la infra mínima (postgres, redis, nestjs).
5. **US-14 en paralelo**: arrancar el pipeline de dataset (puede correr semanas antes que el backend esté listo).
6. **MVP end-to-end** con un video de prueba.

---

## 17. Para tu compañero (resumen ejecutivo)

Si vas a presentar esto en 5 minutos:

1. **El problema**: mapear postes a mano es lento y error-prone.
2. **La solución**: cámara en vehículo + GPX del celu → mapa con postes detectados automáticamente.
3. **Cómo funciona**: YOLO detecta, BoT-SORT trackea, GPS posiciona, mediana + offset lateral estabiliza.
4. **Por qué se puede hacer en una demo**: stack estándar, tracking ya existe, mapa gratis, sin cuotas.
5. **Qué queda para después**: cámara con GPS embebido, dedup entre videos, fine-tuning específico de Chile, integración con datos oficiales.

---

*Documento maestro. Los detalles viven en las historias. Léelo de arriba a abajo.*
