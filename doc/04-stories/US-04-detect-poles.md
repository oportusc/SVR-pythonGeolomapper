# US-04 — Detectar postes en el video (YOLO + BoT-SORT)

**Como** sistema
**quiero** ejecutar el modelo de IA sobre el video y obtener todas las detecciones de postes con sus IDs de tracking
**para** poder asignar a cada poste físico una identidad estable a lo largo del video.

**Depende de**: US-03.
**Relacionada**: US-14 (dataset bootstrap pipeline).

## Descripción

El worker, al tomar el job, hace `child_process.spawn('python', ['-u', 'track_poles.py', ...args])`. El script Python:

1. Abre el video con OpenCV.
2. Itera frame por frame.
3. Corre YOLOv8 fine-tuned para detectar la clase `pole`.
4. Pasa las detecciones a BoT-SORT (incluido en Ultralytics) que les asigna `trackId` consistente.
5. Emite `PROGRESS: <0-100>` a stdout cada N frames.
6. Al terminar, escribe un `output.json` con todas las detecciones (sin GPS — eso es US-05).

El worker espera el exit del script. Si `exit == 0`, lee el JSON. Si no, marca el video como `FAILED`.

## Decisiones cerradas

| Tema | Decisión |
|------|----------|
| Resolución de inferencia | **640×640** (default Ultralytics). Si pierde postes lejanos, subimos a 960. |
| `FRAME_SKIP` | Parametrizable vía env var. Default `1` (procesar todos). |
| Deploy del script Python | **Mismo contenedor** que NestJS. Imagen multi-stage Node + Python. |
| Versionado del modelo `.pt` | **Committeado al repo** en `models/poles.pt` (~6 MB, sin Git LFS). Cuando supere 50 MB, migramos a GitHub Releases. |
| Versión Ultralytics | Pinear `ultralytics==8.2.x` en `requirements.txt`. |
| Descarte de frames iniciales | Descartar los **primeros 2 segundos** del video (vehículo detenido). Esto también cubre el warm-up del tracker. |
| Timeout del proceso Python | **20 minutos** hard limit en el `spawn`. Si excede → kill + `FAILED`. |
| Manejo de fps variable (VFR) | Usar `cap.get(cv2.CAP_PROP_POS_MSEC)` de OpenCV para `offsetMs`, **nunca** calcular por `frame / fps`. |
| Caso "video sin postes" | `Video.status = COMPLETED` con 0 postes. UI muestra "No se detectaron postes en este video". |
| Debug mode | Env var `DEBUG_MODE=true`: no borra archivos intermedios, logs verbosos del script, conserva el video original. |
| Logging | Script Python escribe logs estructurados (JSON por línea) a `<storage>/videos/<id>/processing.log`. **Compatible con Loki/Grafana en producción** sin tocar el código del script. |

## Criterios de aceptación

- [ ] El script Python se invoca con `python -u` (unbuffered) para que `PROGRESS:` no se pierda en buffers de pipe.
- [ ] Cada detección emite: `trackId`, `bbox`, `confidence`, `frameNumber`, `offsetMs` (obtenido vía OpenCV, no calculado).
- [ ] Detecciones con `confidence < CONFIDENCE_THRESHOLD` (default `0.5`) se descartan.
- [ ] Tracker por defecto: **BoT-SORT**. Configurable a ByteTrack vía env var `TRACKER`.
- [ ] Los primeros 2 segundos del video se descartan (configurable vía `WARMUP_SECONDS`, default `2`).
- [ ] `trackId` único por video, reinicia a 1 en cada ejecución del script.
- [ ] Exit code 0 = éxito + `output.json` válido. Códigos != 0 = error con stderr legible.
- [ ] El worker mata el proceso Python si supera 20 min de ejecución.
- [ ] El log estructurado se escribe línea a línea (no JSON gigante al final).

## Variables de entorno

| Variable | Default | Descripción |
|----------|---------|-------------|
| `CONFIDENCE_THRESHOLD` | `0.5` | Mínimo para conservar detección. |
| `TRACKER` | `botsort` | `botsort` o `bytetrack`. |
| `FRAME_SKIP` | `1` | Procesar 1 de cada N frames. >1 degrada tracking. |
| `WARMUP_SECONDS` | `2` | Segundos iniciales a descartar (vehículo detenido). |
| `INFERENCE_SIZE` | `640` | Resolución a la que YOLO procesa cada frame. |
| `MAX_PROCESSING_MINUTES` | `20` | Timeout duro del worker para el proceso Python. |
| `DEBUG_MODE` | `false` | Modo verboso, no limpia archivos intermedios. |
| `MODEL_PATH` | `./models/poles.pt` | Ruta al modelo fine-tuned. |
| `PROGRESS_REPORT_EVERY` | `30` | Frames entre cada `PROGRESS:` a stdout. |

## TODO / pendientes

- Definir formato exacto del `output.json` → ver `03-contracts.md` (a redactar).
- Dataset y entrenamiento del modelo → **US-14**.
- Smoke test: video conocido + ground truth para validar el modelo antes de mergear nuevas versiones (fuera de demo, anotado).
- ¿Necesitamos guardar también el frame completo (no solo recorte) para debug? Solo si `DEBUG_MODE=true`.
- ¿Cómo manejar postes solapados en perspectiva (dos postes alineados en el eje de la cámara)? Confiamos en BoT-SORT por ahora; documentar como limitación si falla.

## Notas de observabilidad (futuro)

Los logs del script Python se escriben como JSON estructurado para que en producción se puedan ingestar con **Loki + Grafana** sin tocar el código. Ejemplo de línea de log:

```json
{"ts":"2026-05-23T14:32:15Z","level":"info","frame":342,"detections":3,"avgConfidence":0.81,"elapsedMs":18}
```

En la demo se leen con `tail -f` o cualquier editor. En producción se montan en Loki vía agente (Promtail) sin cambios en el script.
