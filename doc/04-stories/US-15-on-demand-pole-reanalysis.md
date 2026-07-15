# US-15 — Re-análisis de un poste a pedido

**Como** técnico
**quiero** poder pedir un re-análisis de un poste cuya foto o detección haya quedado de baja calidad
**para** mejorar la imagen y/o la posición sin tener que re-procesar todo el video.

**Relacionada**: US-07 (genera el referenceFrame en el procesamiento normal), US-06 (calcula la posición).
**Prioridad**: post-demo. No bloquea ningún flujo principal.

## Descripción (pincelazo)

En el procesamiento inicial (US-04 → US-07), cada poste obtiene su mejor frame en una sola pasada del video. Eso es rápido pero a veces produce una foto sub-óptima (poste tapado parcialmente, mal iluminado, en una zona borrosa).

Esta historia agrega un endpoint que permite **re-procesar UN solo poste** con configuración más exigente:

```
POST /poles/:id/reanalyze
Body opcional: {
  "minConfidence": 0.7,        // sube el umbral
  "preferCentered": true,      // prefiere frames con bbox cerca del centro
  "padding": 0.20              // padding del crop más generoso
}
→ 202 Accepted, encola un job de reanálisis
```

El worker dispara un nuevo trabajo que:
1. Abre el video original.
2. Recorre solo los frames entre `pole.firstFrameNum` y `pole.lastFrameNum` (mucho menos que el video completo).
3. Aplica los criterios pedidos al elegir el mejor frame.
4. Genera un nuevo crop con `padding` distinto si se pidió.
5. Reemplaza `pole.referenceFramePath` y opcionalmente recalcula `pole.avgConfidence`.

## Criterios de aceptación (alto nivel)

- [ ] Endpoint `POST /poles/:id/reanalyze` encola un job y devuelve `202` con `{ jobId }`.
- [ ] Endpoint `GET /poles/:id/reanalysis-status` devuelve el progreso.
- [ ] El nuevo job procesa **solo el rango de frames** del poste (eficiente).
- [ ] Si tiene éxito, se actualiza `Pole.referenceFramePath` y métricas asociadas. El JPG viejo se reemplaza.
- [ ] Si falla, el poste queda como estaba (no se pierde el frame original).
- [ ] La UI muestra un botón "Re-analizar" en el detalle del poste cuando `avgConfidence < UMBRAL` o por elección manual del usuario.

## TODO / preguntas abiertas

- ¿El usuario puede pasar parámetros (umbral, padding, etc.) o solo dispara con defaults más exigentes?
- ¿Vale la pena re-correr YOLO con resolución más alta (ej. 1280×1280 en lugar de 640) para mejorar la detección del mismo poste?
- ¿Persistimos historial de re-análisis o solo el último?
- ¿Y si el re-análisis devuelve **otra cosa** (otro poste, ningún poste)? Hipótesis: si no encuentra el mismo `trackId`, falla sin tocar nada.
- ¿Limit de re-análisis por poste? (evitar abuso)
- Performance: re-análisis de un poste = procesar ~200 frames. Debería tomar < 30s.

## Prioridad

**Post-demo.** Se trabaja cuando:
- La demo funcione end-to-end.
- Hayamos visto en práctica que algunas fotos salen mal y este feature genera valor real.
- Tengamos métricas de calidad de los crops para decidir el umbral de "auto-sugerir re-análisis".

## Notas

El diseño de US-07 (Opción A: una sola pasada con mejor frame en memoria) **no impide** esta feature. La pasada inicial es rápida y razonable; el re-análisis es un paso extra opcional para casos puntuales. La arquitectura no necesita cambios estructurales — solo un nuevo job type en BullMQ y un par de endpoints.
