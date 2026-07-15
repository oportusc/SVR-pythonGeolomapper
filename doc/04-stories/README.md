# Historias de Usuario — Índice

> Las historias del 1 al 13 ya están **refinadas** (decisiones cerradas, criterios de aceptación, env vars, edge cases). US-14 y US-15 son post-demo, todavía en pincelazo.

## Convenciones

- Cada historia tiene formato: **título**, *como X quiero Y para Z*, descripción, decisiones cerradas, criterios de aceptación, variables de entorno, TODOs y notas de implementación.
- Las dependencias entre historias se marcan con `Depende de: US-XX`.
- Algunas historias están **bloqueadas parcialmente** por la decisión final del plan de sincronización (US-01). Se implementan con **Plan A provisional** (apretar ambos botones a la vez) y se ajustan cuando el plan final se cierre.

## Lista

| ID | Título | Capa | Estado |
|---|---|---|---|
| [US-01](US-01-capture-field-data.md) | Capturar video y track GPX en campo | Procedimiento | ✅ refinada (plan de sync abierto) |
| [US-02](US-02-upload-video-and-gpx.md) | Subir video + GPX al sistema | Backend / UI | ✅ refinada (Plan A provisional) |
| [US-03](US-03-validate-and-enqueue.md) | Validar archivos y encolar procesamiento | Backend | ✅ refinada (Plan A provisional) |
| [US-04](US-04-detect-poles.md) | Detectar postes en el video (YOLO + BoT-SORT) | IA / Worker | ✅ refinada |
| [US-05](US-05-sync-frames-with-gps.md) | Sincronizar detecciones con coordenadas GPS | Worker | ✅ refinada |
| [US-06](US-06-derive-pole-position.md) | Calcular posición final + lateralidad del poste | Worker | ✅ refinada |
| [US-07](US-07-generate-reference-frame.md) | Generar y guardar frame de referencia por poste | Worker | ✅ refinada |
| [US-08](US-08-track-processing-status.md) | Consultar el estado del procesamiento | Backend / UI | ✅ refinada |
| [US-09](US-09-view-poles-on-map.md) | Visualizar los postes en un mapa interactivo | UI | ✅ refinada |
| [US-10](US-10-view-pole-detail.md) | Ver el detalle de un poste (sidebar + video player) | UI | ✅ refinada |
| [US-11](US-11-edit-pole-attributes.md) | Editar atributos de infraestructura | Backend / UI | ✅ refinada |
| [US-12](US-12-delete-video.md) | Eliminar video + cascade + cleanup | Backend / UI | ✅ refinada |
| [US-13](US-13-handle-failures.md) | Manejo de errores + bug reporting (Discord/email) | Backend / UI | ✅ refinada |
| [US-14](US-14-dataset-bootstrap-pipeline.md) | Dataset bootstrap pipeline | Side-project | 📦 pincelazo (post-demo) |
| [US-15](US-15-on-demand-pole-reanalysis.md) | Re-análisis de un poste a pedido | Backend / UI | 📦 pincelazo (post-demo) |

## Orden sugerido de implementación

```
US-01 (procedimiento, no código)
  ↓
US-02 → US-03 → US-08 (pipeline de subida + status)
  ↓
US-04 → US-05 → US-06 → US-07 (worker completo end-to-end)
  ↓
US-09 → US-10 → US-11 (UI principal)
  ↓
US-12 → US-13 (eliminar + manejo de errores)
  ↓
US-14 en paralelo (dataset, side-project)
US-15 post-demo (re-análisis a pedido)
```

## Bloqueante actual

⚠️ **US-01 — decisión del plan de sincronización (A/B1/B2/C/D/E/F)**.

US-02, US-03 y US-05 están implementables con **Plan A provisional** (asume sync casi perfecta, error 4-16 m, sin campos extra al upload). Cuando se decida el plan definitivo, ajustar:
- US-02: agregar campo `syncOffsetMs` opcional en el body si aplica.
- US-03: cambiar `GPX_COVERAGE_MARGIN_SECONDS` según precisión esperada.
- US-05: usar el `syncOffsetMs` real (manual, OCR, audio, motion detect, etc.).
