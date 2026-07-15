# Modelo de Datos — Schema Prisma Completo

> Source of truth del schema. Cada historia referencia este documento en vez de duplicar el modelo.

## Configuración base

```prisma
generator client {
  provider = "prisma-client-js"
}

datasource db {
  provider = "postgresql"
  url      = env("DATABASE_URL")
}
```

PostgreSQL 15+ desde el día uno (no SQLite). Justificación en [PLAN.md §5](PLAN.md#5-decisiones-técnicas-clave).

---

## Enums

### `VideoStatus`
Estados granulares del procesamiento de un video. Definidos en [US-08](04-stories/US-08-track-processing-status.md).

```prisma
enum VideoStatus {
  PENDING                  // En cola, esperando que el worker tome el job
  PROCESSING_DETECTION     // Script Python corriendo YOLO + BoT-SORT (70-85% del tiempo)
  PROCESSING_GPS_SYNC      // Worker sincronizando frames con GPX
  PROCESSING_POSITION      // Worker calculando posición final + lateralidad de cada poste
  PROCESSING_PERSIST       // Worker persistiendo en BD (transacción)
  COMPLETED                // Listo, hay resultados disponibles
  FAILED                   // Falló en cualquier fase (errorMessage tiene el detalle)
}
```

### `TrackerType`
Algoritmo de tracking usado. Definido en [US-04](04-stories/US-04-detect-poles.md).

```prisma
enum TrackerType {
  BOTSORT       // Default. Tiene Camera Motion Compensation, mejor para cámara móvil
  BYTETRACK     // Alternativo, sin CMC. Más rápido pero menos preciso con cámara en movimiento
}
```

### `PoleSide`
Lado de la calle donde está el poste. Definido en [US-06](04-stories/US-06-derive-pole-position.md).

```prisma
enum PoleSide {
  LEFT          // Poste a la izquierda del vehículo (votos mayoritarios del bbox)
  RIGHT         // Poste a la derecha
  UNKNOWN       // Ambigüedad (todos los bboxes en franja central) o ENABLE_LATERAL_OFFSET=false
}
```

---

## Entidad `Video`

Representa un video subido al sistema con su track GPX asociado. Es la entidad raíz del agregado.

```prisma
model Video {
  id                    Int          @id @default(autoincrement())
  filename              String       @db.VarChar(255)
  filePath              String       @db.VarChar(500)
  fileHash              String       @unique @db.Char(64)     // SHA-256 hex (64 chars)

  // Metadatos del video (extraídos por ffprobe en US-03)
  durationMs            Int
  fps                   Float
  width                 Int
  height                Int
  tracker               TrackerType  @default(BOTSORT)
  recordedAt            DateTime?                              // Opcional, no siempre disponible

  // Estado del procesamiento (manejado por US-08)
  status                VideoStatus  @default(PENDING)
  progress              Int          @default(0)               // 0..100
  errorMessage          String?      @db.Text                  // Mensaje sanitizado al usuario
  uploadedAt            DateTime     @default(now())
  startedProcessingAt   DateTime?                              // Se setea al salir de PENDING
  completedAt           DateTime?                              // Se setea al llegar a COMPLETED o FAILED

  // Relaciones
  gpsPoints             GpsPoint[]
  poles                 Pole[]

  @@index([status])
  @@index([uploadedAt])
  @@index([status, startedProcessingAt])  // Para el cron de stalled (US-08)
}
```

### Notas

- **`fileHash`** es el SHA-256 del archivo de video, no del GPX. Permite deduplicación. Liberación con `DELETE /videos/:id` (US-12).
- **`filePath`** apunta a `<STORAGE_PATH>/videos/<id>/video.mp4`. El GPX vive en la misma carpeta como `track.gpx`.
- **`progress`** se actualiza desde el worker parseando `PROGRESS: N` del stdout del script Python (US-04, US-08).
- **`tracker`** se persiste para auditar qué algoritmo se usó (cambiable por env var `TRACKER`).
- **Índices**: el compuesto `(status, startedProcessingAt)` acelera la query del cron que detecta stalled workers (busca `status LIKE 'PROCESSING_%' AND startedProcessingAt < NOW() - 20min`).

### Historias relacionadas
- [US-02](04-stories/US-02-upload-video-and-gpx.md): creación inicial con `PENDING`.
- [US-03](04-stories/US-03-validate-and-enqueue.md): llena metadatos (`durationMs`, `fps`, etc.).
- [US-08](04-stories/US-08-track-processing-status.md): manejo del status y progress.
- [US-12](04-stories/US-12-delete-video.md): cascade delete a `gpsPoints` y `poles`.

---

## Entidad `GpsPoint`

Un punto del track GPX. Hay ~60 por video de 1 minuto a 1 Hz. Se persisten **todos** (incluso outliers) para auditoría. Definida en [US-05](04-stories/US-05-sync-frames-with-gps.md).

```prisma
model GpsPoint {
  id          Int       @id @default(autoincrement())
  videoId     Int
  video       Video     @relation(fields: [videoId], references: [id], onDelete: Cascade)

  offsetMs    Int                                   // ms desde el primer punto del GPX
  latitude    Float                                 // grados, WGS84
  longitude   Float                                 // grados, WGS84
  altitude    Float?                                // metros sobre nivel del mar (opcional)
  speedKmh    Float                                 // calculada al ingestar (Haversine entre vecinos)
  isOutlier   Boolean   @default(false)             // true si supera GPS_MAX_SPEED_KMH

  @@index([videoId, offsetMs])
}
```

### Notas

- **`offsetMs = 0`** corresponde al primer `<trkpt>` del archivo GPX (no al primer frame del video; ese desfase lo maneja `SYNC_OFFSET_MS` cuando aplique).
- **`altitude`** es opcional porque no todos los GPX la traen.
- **`speedKmh`** se calcula al ingestar (no se persiste como null para calcular después).
- **`isOutlier`** los puntos malos se persisten pero se ignoran al interpolar. Permite re-evaluar con otro threshold sin re-ingestar.
- **Índice compuesto**: `(videoId, offsetMs)` permite la query "dame los puntos del video 42 ordenados por tiempo" en `O(log n)`.

### Historias relacionadas
- [US-05](04-stories/US-05-sync-frames-with-gps.md): ingestión y persistencia, cálculo de velocidad y outliers.
- [US-09](04-stories/US-09-view-poles-on-map.md): consumo para dibujar polyline y outliers.

---

## Entidad `Pole`

Un poste físico detectado en el video. Tiene posición georreferenciada, métricas de calidad y atributos editables. Definida en [US-06](04-stories/US-06-derive-pole-position.md) y [US-07](04-stories/US-07-generate-reference-frame.md).

```prisma
model Pole {
  id                       Int           @id @default(autoincrement())
  videoId                  Int
  video                    Video         @relation(fields: [videoId], references: [id], onDelete: Cascade)
  trackId                  Int                                       // único por video (no global)

  // Posición final (con offset lateral aplicado si está habilitado)
  latitude                 Float
  longitude                Float

  // Posición sin offset (mediana cruda, para debug/comparación)
  rawMidLatitude           Float
  rawMidLongitude          Float

  // Lateralidad y heading (heurística de US-06)
  side                     PoleSide
  headingDegrees           Float?                                    // dirección de marcha del vehículo

  // Rango temporal de detección
  firstFrameNum            Int
  lastFrameNum             Int

  // Frame de referencia (US-07)
  referenceFramePath       String?       @db.VarChar(500)            // ruta al JPG; null si fallback final falló

  // Métricas derivadas (persistidas para evitar AGG en cada query)
  measurementCount         Int                                       // cantidad de mediciones que produjeron el poste
  avgConfidence            Float                                     // promedio del confidence de YOLO
  positionStdDevMeters     Float                                     // dispersión de las mediciones respecto a la mediana
  lowConfidencePosition    Boolean       @default(false)             // true si >50% mediciones fueron lowConfidenceSync

  // Atributos de infraestructura (editables por US-11)
  hasElectricity           Boolean       @default(false)
  plannedForFiber          Boolean       @default(false)
  installationNotes        String?       @db.VarChar(1000)

  // Timestamps
  createdAt                DateTime      @default(now())
  updatedAt                DateTime      @updatedAt

  // Relaciones
  measurements             Measurement[]

  @@unique([videoId, trackId])
  @@index([videoId])
}
```

### Notas

- **`trackId`** es único **dentro del video**, no global. La constraint compuesta `@@unique([videoId, trackId])` lo garantiza. Reinicia a 1 en cada nuevo procesamiento.
- **`latitude/longitude` vs `rawMidLatitude/Longitude`**: el primero es la posición final que pinta el mapa (con offset lateral si `ENABLE_LATERAL_OFFSET=true`). El segundo es la mediana cruda. Persistir ambos permite togglear en la UI sin re-procesar.
- **`side`**: si `ENABLE_LATERAL_OFFSET=false` o todos los bboxes quedaron en franja central → `UNKNOWN`.
- **`referenceFramePath`** puede ser `null` si la cadena de fallbacks de US-07 falló (intentar con padding, sin padding, null). UI muestra placeholder.
- **Métricas derivadas persistidas**: evitan COUNT/AVG en cada lectura del listado. Calculadas una vez al procesar el video.
- **`installationNotes`** límite de 1000 chars. Sanitizado de HTML en US-11.

### Historias relacionadas
- [US-06](04-stories/US-06-derive-pole-position.md): creación con todas las métricas, lateralidad, posición.
- [US-07](04-stories/US-07-generate-reference-frame.md): `referenceFramePath`.
- [US-09](04-stories/US-09-view-poles-on-map.md), [US-10](04-stories/US-10-view-pole-detail.md): consumo.
- [US-11](04-stories/US-11-edit-pole-attributes.md): edición de `hasElectricity`, `plannedForFiber`, `installationNotes`.

---

## Entidad `Measurement`

Una detección individual de un poste en un frame específico. Hay ~1800 por video de 1 min × N postes visibles. Definida en [US-04](04-stories/US-04-detect-poles.md) (datos brutos) y enriquecida en [US-05](04-stories/US-05-sync-frames-with-gps.md) (sync GPS).

```prisma
model Measurement {
  id                  Int      @id @default(autoincrement())
  poleId              Int
  pole                Pole     @relation(fields: [poleId], references: [id], onDelete: Cascade)

  // Datos brutos de la detección (US-04)
  frameNumber         Int                              // índice del frame, base 0
  offsetMs            Int                              // tiempo del frame en ms (obtenido vía OpenCV CAP_PROP_POS_MSEC, no calculado por frame/fps)
  confidence          Float                            // 0..1, confidence de YOLO
  bboxX1              Float                            // píxeles
  bboxY1              Float
  bboxX2              Float
  bboxY2              Float

  // Posición GPS interpolada (US-05)
  cameraLatitude      Float
  cameraLongitude     Float
  lowConfidenceSync   Boolean                          // true si interpolado dentro de un hueco grande del GPX

  @@index([poleId])
  @@index([poleId, frameNumber])
}
```

### Notas

- **`offsetMs`**: se obtiene del propio video con `cap.get(cv2.CAP_PROP_POS_MSEC)`, no se calcula con `frameNumber / fps`. Esto es **obligatorio** para soportar Variable Frame Rate (VFR) — videos donde los frames no están equiespaciados.
- **`lowConfidenceSync`**: marcado si la detección cayó en un hueco del GPX > `GPS_GAP_WARNING_SECONDS`. Se incluye igual en la mediana del Pole pero indica menor confianza.
- **Volumen**: ~1800 frames × ~10 postes visibles ≈ 18.000 rows por video. Postgres lo maneja sin problema, pero está flageado para repensar antes de producción (ver TODO de US-06).
- **Bbox como 4 columnas float**: alternativa: `Json` field. Decidimos columnas separadas para queries más rápidas (no requieren parseo JSON).
- **Sin `speedKmh`**: la velocidad se deriva del GPS (en `GpsPoint`), no se mide por detección.

### Historias relacionadas
- [US-04](04-stories/US-04-detect-poles.md): datos brutos.
- [US-05](04-stories/US-05-sync-frames-with-gps.md): enriquecimiento con `cameraLatitude/Longitude` + `lowConfidenceSync`.
- [US-06](04-stories/US-06-derive-pole-position.md): consumido para calcular mediana del Pole.

---

## Diagrama de relaciones

```mermaid
erDiagram
    Video ||--o{ GpsPoint : "tiene muchos"
    Video ||--o{ Pole : "tiene muchos"
    Pole ||--o{ Measurement : "tiene muchas"

    Video {
        int id PK
        string filename
        string filePath
        string fileHash UK
        int durationMs
        float fps
        int width
        int height
        TrackerType tracker
        VideoStatus status
        int progress
        string errorMessage
        datetime uploadedAt
        datetime startedProcessingAt
        datetime completedAt
    }

    GpsPoint {
        int id PK
        int videoId FK
        int offsetMs
        float latitude
        float longitude
        float altitude
        float speedKmh
        bool isOutlier
    }

    Pole {
        int id PK
        int videoId FK
        int trackId
        float latitude
        float longitude
        float rawMidLatitude
        float rawMidLongitude
        PoleSide side
        float headingDegrees
        int firstFrameNum
        int lastFrameNum
        string referenceFramePath
        int measurementCount
        float avgConfidence
        float positionStdDevMeters
        bool lowConfidencePosition
        bool hasElectricity
        bool plannedForFiber
        string installationNotes
        datetime createdAt
        datetime updatedAt
    }

    Measurement {
        int id PK
        int poleId FK
        int frameNumber
        int offsetMs
        float confidence
        float bboxX1
        float bboxY1
        float bboxX2
        float bboxY2
        float cameraLatitude
        float cameraLongitude
        bool lowConfidenceSync
    }
```

---

## Cascada de borrado

Definida vía `onDelete: Cascade` en todas las relaciones:

```
DELETE Video
  ├── elimina todos sus GpsPoint
  └── elimina todos sus Pole
        └── elimina todas sus Measurement
```

Una sola query `DELETE FROM Video WHERE id = X` dispara la cascada completa. PostgreSQL lo maneja a nivel BD.

**Importante**: el cleanup de archivos en disco (video.mp4, track.gpx, frames/, processing.log) lo dispara el hook `afterDelete` del servicio (US-12), no la BD.

---

## Índices — resumen

| Tabla | Índice | Para qué |
|-------|--------|----------|
| Video | `(status)` | filtrar lista por estado |
| Video | `(uploadedAt)` | ordenar lista por fecha |
| Video | `(status, startedProcessingAt)` | cron de stalled (US-08) |
| Video | `(fileHash)` UNIQUE | deduplicación |
| GpsPoint | `(videoId, offsetMs)` | recorrido ordenado por tiempo |
| Pole | `(videoId)` | postes de un video |
| Pole | `(videoId, trackId)` UNIQUE | unicidad por video |
| Measurement | `(poleId)` | mediciones de un poste |
| Measurement | `(poleId, frameNumber)` | mediciones ordenadas por frame |

---

## Migraciones — consideraciones

### Estrategia
- **Prisma Migrate** desde el día uno. Archivos versionados en `prisma/migrations/`.
- Cada cambio del schema → `npx prisma migrate dev --name <descripción>`.
- En CI/producción → `npx prisma migrate deploy`.

### Migración inicial (todo de una)
Para arrancar, una sola migración crea las 4 tablas + 3 enums + índices.

### Cambios típicos esperados durante desarrollo
- Agregar campo opcional a `Pole` (ej. `displayName`, `category`): seguro, sin downtime.
- Agregar enum value a `VideoStatus`: requiere `BEGIN; ALTER TYPE ... ADD VALUE ...; COMMIT;` (Postgres no permite ADD VALUE en transacción si después se usa en la misma migración).
- Cambiar tipo de columna: peligroso, considerar nullable temporal + backfill + drop original.

### Backups antes de migrar
- Demo: trivial (`pg_dump`).
- Producción: snapshot del volumen antes de cada `migrate deploy`.

---

## Volumen estimado y dimensionamiento

### Por video de 1 minuto a 1080p/30fps con 10 postes promedio

| Tabla | Filas | Tamaño aprox. |
|-------|-------|----------------|
| Video | 1 | ~1 KB |
| GpsPoint | ~60 | ~6 KB |
| Pole | ~10 | ~5 KB |
| Measurement | ~18.000 | ~3 MB |
| Total BD | — | **~3 MB / video** |
| Archivos disco | — | ~200 MB video + ~200 KB GPX + ~500 KB JPGs + ~500 KB logs = **~201 MB** |

### Capacidad para 100 videos por mes
- BD: 300 MB / mes → manejable con Postgres en cualquier hosting.
- Disco: 20 GB / mes → necesita rotación / TTL en producción.

### Optimizaciones futuras (post-demo)
- **`PERSIST_EVERY_N_FRAMES`** (env var, ya documentada): reducir filas de `Measurement` muestreando, sin afectar tracking.
- **Particionado** de `Measurement` por `videoId`: si crece a millones de rows.
- **TimescaleDB** para `Measurement`: si se quiere análisis temporal eficiente.

---

## Schema completo (copiar a `schema.prisma`)

```prisma
generator client {
  provider = "prisma-client-js"
}

datasource db {
  provider = "postgresql"
  url      = env("DATABASE_URL")
}

enum VideoStatus {
  PENDING
  PROCESSING_DETECTION
  PROCESSING_GPS_SYNC
  PROCESSING_POSITION
  PROCESSING_PERSIST
  COMPLETED
  FAILED
}

enum TrackerType {
  BOTSORT
  BYTETRACK
}

enum PoleSide {
  LEFT
  RIGHT
  UNKNOWN
}

model Video {
  id                    Int          @id @default(autoincrement())
  filename              String       @db.VarChar(255)
  filePath              String       @db.VarChar(500)
  fileHash              String       @unique @db.Char(64)
  durationMs            Int
  fps                   Float
  width                 Int
  height                Int
  tracker               TrackerType  @default(BOTSORT)
  recordedAt            DateTime?
  status                VideoStatus  @default(PENDING)
  progress              Int          @default(0)
  errorMessage          String?      @db.Text
  uploadedAt            DateTime     @default(now())
  startedProcessingAt   DateTime?
  completedAt           DateTime?

  gpsPoints             GpsPoint[]
  poles                 Pole[]

  @@index([status])
  @@index([uploadedAt])
  @@index([status, startedProcessingAt])
}

model GpsPoint {
  id          Int       @id @default(autoincrement())
  videoId     Int
  video       Video     @relation(fields: [videoId], references: [id], onDelete: Cascade)
  offsetMs    Int
  latitude    Float
  longitude   Float
  altitude    Float?
  speedKmh    Float
  isOutlier   Boolean   @default(false)

  @@index([videoId, offsetMs])
}

model Pole {
  id                       Int           @id @default(autoincrement())
  videoId                  Int
  video                    Video         @relation(fields: [videoId], references: [id], onDelete: Cascade)
  trackId                  Int
  latitude                 Float
  longitude                Float
  rawMidLatitude           Float
  rawMidLongitude          Float
  side                     PoleSide
  headingDegrees           Float?
  firstFrameNum            Int
  lastFrameNum             Int
  referenceFramePath       String?       @db.VarChar(500)
  measurementCount         Int
  avgConfidence            Float
  positionStdDevMeters     Float
  lowConfidencePosition    Boolean       @default(false)
  hasElectricity           Boolean       @default(false)
  plannedForFiber          Boolean       @default(false)
  installationNotes        String?       @db.VarChar(1000)
  createdAt                DateTime      @default(now())
  updatedAt                DateTime      @updatedAt

  measurements             Measurement[]

  @@unique([videoId, trackId])
  @@index([videoId])
}

model Measurement {
  id                  Int      @id @default(autoincrement())
  poleId              Int
  pole                Pole     @relation(fields: [poleId], references: [id], onDelete: Cascade)
  frameNumber         Int
  offsetMs            Int
  confidence          Float
  bboxX1              Float
  bboxY1              Float
  bboxX2              Float
  bboxY2              Float
  cameraLatitude      Float
  cameraLongitude     Float
  lowConfidenceSync   Boolean

  @@index([poleId])
  @@index([poleId, frameNumber])
}
```

Listo para copiar a `prisma/schema.prisma` y correr `npx prisma migrate dev --name init`.
