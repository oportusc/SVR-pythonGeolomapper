# US-07 — Generar y guardar el frame de referencia de cada poste

**Como** técnico
**quiero** ver una foto del poste detectado
**para** poder identificarlo visualmente en campo o verificar que la detección es correcta.

**Depende de**: US-04 (lo genera el script Python en la misma pasada).
**Relacionada**: US-15 (re-análisis a pedido) — feature futura para reprocesar postes con mala foto.

## Descripción

Durante el procesamiento del video (en la misma pasada que YOLO + BoT-SORT), para cada `trackId` el script Python:

1. **Mantiene en memoria** el "mejor" frame visto hasta el momento.
2. Criterio del mejor: maximiza `confidence × área_bbox`. **Tiebreaker**: menor `frameNumber`.
3. Cada nueva detección actualiza la entrada si supera al mejor actual.
4. Al final del procesamiento, **recorta el bbox con un padding del 10%** y lo guarda como JPG.

El recorte se guarda en disco:
```
<STORAGE_PATH>/frames/video_<id>/pole_<trackId>.jpg
```

La ruta se incluye en el `output.json` y el worker la persiste como `Pole.referenceFramePath`.

Cuando la UI quiere mostrar la imagen, llama a:
```
GET /poles/:id/reference-frame  →  image/jpeg
```

## Decisiones cerradas

| Tema | Decisión |
|------|----------|
| Formato | **JPG quality 85**. WebP queda como mejora futura (~25% menos peso). |
| Padding alrededor del bbox | **10%** para dar contexto sin perder foco. Configurable. |
| Thumbnail aparte | **No.** Crops pesan ~10-40 KB; el browser hace resize con `<img width=...>`. La UI puede mostrar un preview de 4 con `slice(0,4)` en frontend. |
| Naming del archivo | `frames/video_<id>/pole_<trackId>.jpg`. Namespaceado por video → `trackId` único dentro del scope, sin necesidad de UUID. |
| Algoritmo de selección del mejor frame | **Opción A**: una sola pasada con dict `{trackId: best_frame_data}` en memoria. ~10 MB para 10 postes. |
| Clip del bbox a bordes de la imagen | **Sí.** Si el bbox se sale (poste cortado al borde), se clampa a los bordes válidos del frame. El crop queda más chico pero válido. |
| Cache HTTP del endpoint | `Cache-Control: public, max-age=31536000, immutable`. Los crops son inmutables, el browser cachea agresivamente. |
| Creación del directorio | El script Python hace `mkdir -p` del subfolder antes de escribir el primer JPG. |
| Cleanup al borrar `Pole` o `Video` | Hook `afterDelete` del servicio. Cuando se borra un `Video`, se borra **toda la carpeta** `frames/video_<id>/` de una. |
| Cleanup de JPGs huérfanos por job fallido | **El worker, al detectar `status = FAILED`, borra la carpeta `frames/video_<id>/`** si existe. Evita acumular basura entre reintentos. |
| Fallback ante error de crop | Cadena de fallbacks:<br>1. Intentar crop con padding 10%.<br>2. Si falla, intentar crop sin padding (estricto al bbox).<br>3. Si falla otra vez, `Pole.referenceFramePath = null`. UI muestra placeholder. |
| Frame completo además del crop | **No por ahora.** El re-análisis a pedido (US-15) puede traer mejoras a la imagen sin necesidad de guardar el frame completo siempre. |
| Disk full / error de escritura | Catch en el script → exit != 0 → worker marca `Video.status = FAILED` con mensaje claro. |
| Log de crops generados | El log de procesamiento (US-04) registra una línea por crop con `videoId`, `trackId`, `frameNumber`, `confidence`, `bboxArea`, `outputPath`. |

## Criterios de aceptación

- [ ] Cada `Pole` con ≥ `MIN_MEASUREMENTS_PER_POLE` mediciones tiene `referenceFramePath` poblado (o `null` si todos los fallbacks fallaron).
- [ ] El JPG es un **recorte del bbox + 10% padding**, clamped a bordes de imagen.
- [ ] Calidad JPG: `JPEG_QUALITY` (default `85`), configurable.
- [ ] Tamaño nativo del recorte (sin upscale ni downscale).
- [ ] El endpoint `GET /poles/:id/reference-frame` sirve el archivo con `Content-Type: image/jpeg` y header de caché agresivo.
- [ ] Si el archivo no existe en disco (corrupto, borrado, fallback `null`) → `404`.
- [ ] El script Python ejecuta la selección del mejor frame en **una sola pasada** sobre el video.
- [ ] Borrar un `Video` borra la carpeta completa `frames/video_<id>/`.
- [ ] Job en estado `FAILED` dispara limpieza automática de la carpeta de frames de ese video.
- [ ] Cadena de fallbacks ante errores de crop respetada (10% padding → sin padding → null).

## Variables de entorno

| Variable | Default | Descripción |
|----------|---------|-------------|
| `BBOX_PADDING_PERCENT` | `0.10` | Padding alrededor del bbox al recortar. Configurable. |
| `JPEG_QUALITY` | `85` | Calidad del JPG (1-100). 85 = balance estándar. |
| `IMAGE_FORMAT` | `jpg` | Formato del archivo. Por ahora solo `jpg`. `webp` queda anotado como futuro. |

## TODO / problemas abiertos

- **Mejorar imágenes con mala calidad**: ver **US-15** (re-análisis a pedido).
- **Generar thumbnails** si el volumen de postes por video crece mucho. Demo: no aplica.
- **Migración a WebP**: ahorra ~25% de storage. Postergada — JPG es universal y suficiente.
- **¿Marcar visualmente el bbox dentro del recorte** (rectángulo de color sobre el poste)? Nice to have. No para demo.
- **Frame completo en `DEBUG_MODE`**: hoy no se guarda. Si en debug nos hace falta el contexto, evaluamos agregarlo.

## Notas de implementación

### Estructura del dict en memoria (Opción A)

```python
best_frames = {}  # trackId -> { 'frameNumber': int, 'score': float, 'bbox': [x1,y1,x2,y2], 'image': np.array }

# Durante el procesamiento:
for frame in video:
    detections = yolo(frame)
    for det in detections:
        score = det.confidence * bbox_area(det.bbox)
        if det.trackId not in best_frames or score > best_frames[det.trackId]['score']:
            best_frames[det.trackId] = {
                'frameNumber': frame.number,
                'score': score,
                'bbox': det.bbox,
                'image': crop_with_padding(frame, det.bbox, 0.10)  # ya recortado
            }

# Al final:
for trackId, data in best_frames.items():
    path = f"{STORAGE_PATH}/frames/video_{video_id}/pole_{trackId}.jpg"
    cv2.imwrite(path, data['image'], [cv2.IMWRITE_JPEG_QUALITY, 85])
```

Costo memoria: ~10 postes × ~1 MB por crop ya recortado = ~10 MB. Despreciable.

### Cadena de fallbacks ante error de crop

```python
def safe_crop(frame, bbox, padding):
    try:
        return crop_with_padding(frame, bbox, padding)
    except CropError:
        try:
            return crop_with_padding(frame, bbox, 0.0)  # sin padding
        except CropError:
            return None  # se reflejará como referenceFramePath = null

# El worker, al persistir, ve `null` y deja la columna en null. UI muestra placeholder.
```

### Por qué cleanup automático en FAILED

Si un job falla a mitad, puede haber dejado:
- Algunos JPGs ya escritos.
- Un `output.json` parcial o ausente.

Esos archivos quedarían huérfanos: ningún `Pole` los referencia y el siguiente re-intento (después de `DELETE /videos/:id` + re-subida) escribiría en la misma carpeta. Mezclar JPGs viejos con nuevos es una receta para confusión.

**Solución**: al transicionar `Video.status` a `FAILED`, el worker borra la carpeta `frames/video_<id>/`. Garantiza que cada intento arranca limpio.
