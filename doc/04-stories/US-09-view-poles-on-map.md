# US-09 — Visualizar los postes en un mapa interactivo

**Como** técnico / planificador
**quiero** ver todos los postes detectados como marcadores en un mapa, con filtros y detalle al hacer click
**para** entender la distribución espacial y planificar instalaciones.

**Depende de**: US-06 (postes con lat/lon), US-05 (gps points para polyline).
**Habilita**: US-10 (detalle del poste), US-11 (editar atributos).

## Descripción

Página web servida por NestJS como HTML estático, con URL `/videos/:id/map`. Carga **Leaflet vanilla** (vía CDN) con tiles de **OpenStreetMap** sin API key.

**Layout split 70/30**: mapa a la izquierda ocupando 70% del viewport, sidebar a la derecha con filtros, lista de postes y panel de detalle. Bidireccional: hover en la lista resalta el marcador, click centra el mapa y abre el detalle.

Todos los marcadores tienen el mismo color (sin codificación visual de atributos). La diferenciación se hace con **filtros** desde el sidebar (checkbox "Solo con electricidad", "Solo planificados para fibra", etc.). Tres toggles adicionales controlan la visualización: recorrido del vehículo, comparación con/sin offset lateral, y outliers de GPS (debug).

```mermaid
flowchart LR
    A[Frontend HTML] -->|GET /videos/:id/poles| B[NestJS]
    A -->|GET /videos/:id/gps-track| B
    A -->|GET /poles/:id/reference-frame| B
    B --> C[(PostgreSQL)]
    A -->|render| D[Leaflet + OSM tiles]
```

## Decisiones cerradas

| Tema | Decisión |
|------|----------|
| Librería de mapa | **Leaflet vanilla** vía CDN. Sin React-Leaflet ni wrappers. |
| Tiles | **OpenStreetMap directo** (sin API key). Documentado: en producción migrar a Stadia/CartoDB por carga. |
| Centrado inicial | `map.fitBounds([...polePositions], { padding: [20, 20] })`. Muestra todos los postes con margen. |
| Layout | **Split 70/30**: mapa izq, sidebar der. Opción "mapa fullscreen + overlay" queda anotada para evaluar post-demo. |
| Codificación visual de marcadores | **Opción C**: todos los marcadores del mismo color. Diferenciación por filtros + leyenda. |
| Filtros | Sí: checkboxes en sidebar (`hasElectricity`, `plannedForFiber`, `lowConfidencePosition`). |
| Toggle "con / sin offset lateral" | Sí, en sidebar. Default: con offset. Permite comparar visualmente sobre el mismo mapa. |
| Toggle "recorrido del vehículo" (polyline) | Sí, en sidebar. Default: ON. Color sutil (gris claro, opacidad 0.6). |
| Toggle "outliers de GPS" (puntos descartados) | Sí, en sidebar. Default: OFF. Para debug. Se pintan como X rojas. |
| Click en marker | Abre el detalle en el **sidebar derecho** (no popup mini). |
| Hover sincronizado | Bidireccional: hover en lista → highlight marker. Click en marker → highlight ítem en lista + abre detalle. |
| Postes sin lat/lon | No se muestran. Ya fueron descartados en US-06. |
| Clusters | No para demo (~20 postes). Anotado: en producción usar `Leaflet.markercluster`. |
| Marcadores | Pin estándar de Leaflet con color uniforme (ej. rojo). Marker "activo" (clickeado): pin más grande o con borde resaltado. |
| Mobile / responsive | Documentado pero no implementado. Layout B colapsa a C (mapa arriba, lista abajo) en mobile. |
| Loading state | Spinner simple mientras carga `/videos/:id/poles`. |
| Empty state | "No se detectaron postes en este video" + botón "Volver a videos". |
| URL | `/videos/:id/map`. |

## Endpoints requeridos

### Existentes (de otras historias)
- `GET /videos/:id/poles` — lista de postes con sus datos básicos y posiciones.
- `GET /poles/:id` — detalle de un poste.
- `GET /poles/:id/reference-frame` — JPG del recorte.
- `PATCH /poles/:id/infrastructure` — editar atributos (US-11).

### Nuevo (que esta historia agrega)
```
GET /videos/:id/gps-track
→ {
    "videoId": 42,
    "trackPoints": [
      [-33.4569, -70.6483],
      [-33.4570, -70.6485],
      ...
    ],
    "outliers": [
      [-33.4571, -70.6499]
    ]
  }
```
- `trackPoints`: array ordenado de `[lat, lon]` de todos los `GpsPoint` no-outlier, en orden temporal (`offsetMs ASC`).
- `outliers`: array de `[lat, lon]` de los `GpsPoint` marcados `isOutlier = true`. Se usa solo si el toggle de outliers está ON.

## Contrato del response del listado de postes

Actualización al endpoint `GET /videos/:id/poles` para incluir los campos que la UI necesita:

```json
[
  {
    "id": 1,
    "trackId": 7,
    "latitude": -33.4569,
    "longitude": -70.6483,
    "rawMidLatitude": -33.4569,
    "rawMidLongitude": -70.6480,
    "side": "RIGHT",
    "hasElectricity": true,
    "plannedForFiber": false,
    "lowConfidencePosition": false,
    "installationNotes": null,
    "measurementCount": 42,
    "avgConfidence": 0.81,
    "referenceFrameUrl": "/poles/1/reference-frame"
  }
]
```

`rawMidLatitude/Longitude` se incluyen para que el toggle "sin offset lateral" pueda re-pintar los marcadores sin re-fetchear.

## Layout (esquema)

```
┌──────────────────────────────────┬─────────────────────┐
│                                  │ Video #42           │
│                                  │ recorrido_calle14.mp4│
│                                  │ ───────────────────  │
│                                  │ Filtros              │
│         🗺️  MAPA (Leaflet)       │ ☑ Con electricidad  │
│                                  │ ☐ Planificado fibra │
│         📍       📍              │ ☐ Solo baja confianza│
│           📍                     │ ───────────────────  │
│      📍                          │ Visualización        │
│                       📍         │ ☑ Recorrido (GPX)   │
│                                  │ ☑ Con offset lateral │
│   ────── recorrido ──────        │ ☐ Outliers GPS      │
│                                  │ ───────────────────  │
│                                  │ Postes (12)          │
│                                  │ ▸ #1  TRACK 7        │
│                                  │ ▸ #2  TRACK 9 ✓⚡     │
│                                  │ ▸ #3  TRACK 12 ⚠️    │
│                                  │ ...                  │
└──────────────────────────────────┴─────────────────────┘
                                   (cuando hay click en marker
                                    el detalle reemplaza la lista)
```

## Criterios de aceptación

- [ ] La página se carga en `/videos/:id/map`.
- [ ] Si `videoId` no existe → mensaje de error con link "Volver a videos".
- [ ] Si el video tiene 0 postes → empty state con botón "Volver".
- [ ] Leaflet carga con tiles de OSM (sin API key).
- [ ] El mapa se centra automáticamente con `fitBounds` sobre todos los postes visibles.
- [ ] Cada poste con `latitude` / `longitude` se dibuja como marker uniforme (mismo color, mismo ícono).
- [ ] Los marcadores reaccionan al filtro (aparecen/desaparecen sin recargar).
- [ ] Toggle "Recorrido": dibuja/oculta una polyline con los `gps-track` puntos.
- [ ] Toggle "Con offset lateral": alterna entre `latitude/longitude` (final) y `rawMidLatitude/rawMidLongitude` (sin offset).
- [ ] Toggle "Outliers GPS": muestra/oculta los outliers como X rojas.
- [ ] Hover en un ítem de la lista resalta el marker correspondiente en el mapa.
- [ ] Click en un marker centra el mapa, resalta el ítem en la lista y abre el detalle en el sidebar.
- [ ] El detalle del poste muestra el frame de referencia, atributos, métricas (`measurementCount`, `avgConfidence`, `side`).
- [ ] Endpoint `GET /videos/:id/gps-track` devuelve el JSON especificado.
- [ ] Sin internet → la página se renderiza pero el mapa muestra error de tiles (no rompe).

## TODO / pendientes

- **Layout alternativo (overlay fullscreen)**: evaluar post-demo si el sidebar split limita demasiado el mapa.
- **Clusters (`Leaflet.markercluster`)**: cuando crezca a >100 postes por video.
- **Migrar tiles a Stadia / CartoDB**: en producción, OSM no soporta volúmenes altos.
- **Mobile responsive**: colapsar layout B → C (mapa arriba, lista abajo).
- **Permalinks por poste**: `/videos/:id/map?pole=N` para compartir un poste específico.
- **Búsqueda en la lista**: por trackId o por número.
- **Ordenamiento de la lista**: por trackId, por confidence, por distancia al inicio.
- **Heatmap / clusters de electricidad**: visualizaciones agregadas (futuro).
- **Imprimir mapa**: exportar PDF o PNG.

## Notas de implementación

### Por qué todos los marcadores del mismo color

La codificación visual de atributos múltiples (color + borde + opacidad) se vuelve ilegible rápidamente. Mejor:
- **Marker = "hay un poste acá"**, nada más.
- **Filtros = "qué postes quiero ver"**.
- **Detalle (sidebar) = "qué propiedades tiene este poste"**.

Es el patrón que usan Google Maps, OpenStreetMap y la mayoría de visores GIS.

### Cómo funciona el toggle "con / sin offset lateral"

En memoria del frontend tenemos todos los postes con sus dos pares de coordenadas (`latitude/longitude` final con offset, y `rawMidLatitude/rawMidLongitude` sin offset).

Al togglear, el handler:
1. Borra todos los markers del mapa.
2. Los re-crea usando el par de coordenadas correspondiente.
3. Mantiene los filtros activos.

Sin llamada al backend. Operación instantánea.

### Por qué endpoint separado para gps-track

Podríamos meterlo en `GET /videos/:id` o en el response de `/poles`. Pero:
- Es opcional: si el usuario no activa el toggle, no se pide.
- Puede ser grande (60 puntos para 1 min de video; más en videos más largos).
- Permite cache HTTP independiente (los GpsPoints son inmutables después de COMPLETED).

### Detalle expandido vs popup mini

Decidimos solo **detalle en sidebar** (sin popup mini al hover/click). Razones:
- Más espacio para mostrar info útil (frame, métricas, atributos editables).
- Menos elementos UI superpuestos.
- Trabaja bien con el flow de edición de US-11 (los checkboxes ya están en el sidebar, no hace falta abrir un modal).

El hover sigue dando feedback (highlight visual) pero no abre nada.

### Outliers en debug

Por defecto OFF. Cuando ON, los outliers aparecen como X rojas en el mapa. Útil para:
- Detectar si el GPX tiene problemas sistemáticos (todas las outliers en una zona = problema de cobertura).
- Validar que el umbral `GPS_MAX_SPEED_KMH` está bien tuneado.
- Auditar antes de publicar resultados.

En producción se puede ocultar este toggle según el rol del usuario.
