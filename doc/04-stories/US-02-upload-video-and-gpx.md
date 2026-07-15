# US-02 — Subir video + GPX al sistema

**Como** técnico
**quiero** subir mi archivo de video y mi archivo GPX en una sola operación
**para** que el sistema los asocie y arranque el procesamiento.

**Depende de**: US-01 (procedimiento de captura).
**Bloqueada parcialmente por US-01**: la decisión final del plan de sincronización puede agregar campos al body (ej. `syncOffsetMs` manual). Esta historia se implementa con **Plan A provisional** (ambos arrancan al mismo tiempo).

## Descripción

El operador entra a la página web (o usa Postman/curl), selecciona los dos archivos en un formulario, y los sube en una sola operación `multipart/form-data`. El backend valida superficialmente (extensión, tamaño, MIME), calcula el SHA-256 del video, los guarda en disco bajo `<STORAGE_PATH>/videos/<id>/` y crea un registro `Video` con estado `PENDING`. La validación profunda (parsear GPX, abrir video con ffprobe) la hace US-03.

Si el hash del video ya existe → `409 Conflict` (mecanismo de prevención de duplicados; se libera con un `DELETE /videos/:id` de US-12).

## Decisiones cerradas

| Tema | Decisión |
|------|----------|
| Endpoint | `POST /videos/upload` |
| Content-Type | `multipart/form-data` |
| Campos del body | `video` (file MP4) + `gpx` (file GPX). **Sin `syncOffsetMs` por ahora** (asume Plan A). |
| Response éxito | `201 Created` con `{ videoId, status: "PENDING" }`. |
| Validaciones superficiales | Extensiones (`.mp4`, `.gpx`), MIME types (`video/mp4`, `application/gpx+xml` o `text/xml`), tamaño máx. del video. |
| Tamaño máximo del video | `MAX_UPLOAD_MB` (default `200`). El GPX típicamente <1 MB, no limitamos. |
| Hash de deduplicación | **SHA-256 solo del video** (el GPX puede variar entre subidas legítimas). Persistido en `Video.fileHash @unique`. |
| Storage layout | `<STORAGE_PATH>/videos/<id>/video.mp4` y `<STORAGE_PATH>/videos/<id>/track.gpx`. Definido en US-12. |
| Manejo de uploads grandes | **Streaming directo a disco** (usar Multer con `diskStorage` o `streamableFile`). Evita buffer en memoria para videos de 200 MB. |
| Race condition de hash duplicado | Capturar `P2002` (violación de `@unique`) en Prisma y mapear a `409`. Cubre el caso de dos uploads simultáneos. |
| Frontend: progress bar de subida | Sí. Usar `XMLHttpRequest.upload.onprogress` o `fetch` con `ReadableStream`. |
| Validación de contenido del GPX | **No acá** (sería duplicar lo que hace US-03). Esta etapa solo valida la "forma" (extensión, MIME, tamaño). |
| Sanitización de filename | Quitar paths relativos (`../`), caracteres no-ASCII problemáticos, mantener extensión. |
| Códigos de error usados | `UPLOAD_FILE_TOO_LARGE`, `UPLOAD_INVALID_FORMAT`, `UPLOAD_DUPLICATE`, `UPLOAD_MISSING_GPX` (ver catálogo en US-13). |

## Contrato del endpoint

### Request
```
POST /videos/upload
Content-Type: multipart/form-data; boundary=...

--boundary
Content-Disposition: form-data; name="video"; filename="recorrido_calle14.mp4"
Content-Type: video/mp4

<binary>
--boundary
Content-Disposition: form-data; name="gpx"; filename="track.gpx"
Content-Type: application/gpx+xml

<binary>
--boundary--
```

### Response 201
```json
{
  "videoId": 42,
  "status": "PENDING",
  "filename": "recorrido_calle14.mp4"
}
```

### Response 400 (validación)
```json
{
  "statusCode": 400,
  "errorCode": "UPLOAD_INVALID_FORMAT",
  "message": "Formato no soportado. Solo aceptamos MP4 (H.264)."
}
```

### Response 409 (duplicado)
```json
{
  "statusCode": 409,
  "errorCode": "UPLOAD_DUPLICATE",
  "message": "Este video ya fue subido. Eliminá el anterior antes de reintentar.",
  "existingVideoId": 38
}
```

## Schema afectado

`Video` ya está definido (ver US-08). Los campos relevantes para esta historia:

```prisma
model Video {
  id            Int         @id @default(autoincrement())
  filename      String      @db.VarChar(255)
  filePath      String      @db.VarChar(500)
  fileHash      String      @unique @db.Char(64)   // SHA-256 hex (64 chars)
  status        VideoStatus @default(PENDING)
  uploadedAt    DateTime    @default(now())
  // ...campos que se llenan en US-03 y siguientes
}
```

## Criterios de aceptación

- [ ] `POST /videos/upload` acepta los dos archivos en una sola request.
- [ ] Falta `video` o `gpx` → `400` con `UPLOAD_MISSING_GPX` o equivalente.
- [ ] Tamaño video > `MAX_UPLOAD_MB` → `400` con `UPLOAD_FILE_TOO_LARGE`.
- [ ] Extensión incorrecta (no `.mp4` o no `.gpx`) → `400` con `UPLOAD_INVALID_FORMAT`.
- [ ] MIME incorrecto → `400` con `UPLOAD_INVALID_FORMAT`.
- [ ] Filename se sanitiza antes de guardar.
- [ ] Hash SHA-256 del video se calcula y se persiste como `fileHash @unique`.
- [ ] Si ya existe `Video` con ese hash → `409 Conflict` con `existingVideoId` referenciando al original.
- [ ] Race condition (dos uploads paralelos del mismo archivo) → capturar `P2002` y devolver `409` limpio (no 500).
- [ ] Archivos quedan en `<STORAGE_PATH>/videos/<id>/video.mp4` y `<STORAGE_PATH>/videos/<id>/track.gpx`.
- [ ] `Video.status = PENDING` después del upload exitoso.
- [ ] Upload usa streaming (no buffer completo en memoria).
- [ ] Frontend muestra progress bar durante la subida.

## Variables de entorno

| Variable | Default | Descripción |
|----------|---------|-------------|
| `MAX_UPLOAD_MB` | `200` | Tamaño máximo del video. Si se supera → `400`. |
| `STORAGE_PATH` | `/data` | Raíz donde se guardan los videos. Cada video va a `<STORAGE_PATH>/videos/<id>/`. |

## TODO / pendientes

- **`syncOffsetMs` en el body**: si se elige Plan B1 (marker visual manual) en US-01, agregar este campo opcional al body para que el operador ingrese el offset desde la UI.
- **Soporte para más formatos de video**: por ahora solo MP4 H.264. MOV/AVI quedan documentados como futuro (requeriría transcoding previo).
- **Validación de duración antes de subir**: el frontend podría leer la duración del archivo localmente (con `<video>` HTML5) y rechazar antes de subir. Mejora UX en archivos grandes.
- **Resumable uploads** (tus en caso de subida cortada): protocolo `tus.io`. Útil en conexiones inestables. Futuro.

## Notas de implementación

### Por qué hash solo del video y no del GPX

El video es el archivo "pesado" y único. El GPX puede variar legítimamente entre subidas:
- Operador re-graba el GPX con otra app.
- Operador edita el GPX (ej. ajusta el offset manualmente).
- Mismo video, GPX distinto.

Si hasheáramos ambos, el operador no podría re-subir el video con un GPX corregido sin borrar el original primero.

### Por qué streaming directo a disco

Multer (la librería estándar de NestJS para uploads) tiene dos modos:
- **Memory storage**: el archivo entero queda en RAM antes de procesarse. Inviable para 200 MB (rompe el server con uploads concurrentes).
- **Disk storage**: el archivo se escribe a disco mientras se recibe. Solo necesita el tamaño del buffer (default 64 KB).

Usamos disk storage.

### Por qué `409` y no `200` con el id existente

Devolver `200 OK` con el `existingVideoId` daría al cliente la falsa idea de que su upload fue procesado. `409 Conflict` deja claro que no se creó nada nuevo.

Incluimos `existingVideoId` en el body para que el frontend pueda redirigir al video que ya existe.

### Por qué la validación profunda va a US-03

Validar con `ffprobe` o parsear el GPX **tarda** (sobre todo `ffprobe` en videos de 200 MB). Si lo hacemos sincrónicamente en este endpoint:
- El usuario queda esperando varios segundos.
- Si el server reinicia mientras valida, el upload se pierde.

Mejor: respondemos `201` rápido, encolamos el trabajo, US-03 hace las validaciones profundas en background. Si fallan, el `Video.status` queda `FAILED` y el usuario lo ve por polling.
