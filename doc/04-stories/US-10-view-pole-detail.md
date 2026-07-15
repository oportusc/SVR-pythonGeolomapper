# US-10 — Ver el detalle de un poste

**Como** técnico
**quiero** ver toda la información de un poste seleccionado (foto, ubicación, mediciones, atributos, fragmento del video)
**para** decidir qué acción tomar sobre él.

**Depende de**: US-06 (posición), US-07 (frame de referencia), US-09 (sidebar layout).
**Habilita**: US-11 (editar atributos), US-15 (re-análisis a pedido).

## Descripción

Al seleccionar un poste (click en el marker del mapa o en un ítem de la lista del sidebar), el sidebar de US-09 cambia de "lista de postes" a "detalle del poste seleccionado". Muestra foto, ubicación, métricas de detección, atributos de infraestructura (editables — el guardado se cubre en US-11), y dos acciones especiales: **ver el frame original dentro del video** (con seek al momento exacto) y **agrandar la imagen** (lightbox).

En `UI_DEBUG_MODE` aparece una sección adicional con campos técnicos (posición sin offset, heading, dispersión, etc.) para auditoría.

El detalle es **un solo endpoint REST** (`GET /poles/:id`) que devuelve toda la info necesaria. Las imágenes y el video se sirven por endpoints separados.

## Decisiones cerradas

| Tema | Decisión |
|------|----------|
| Dónde se muestra | **Sidebar derecho** (definido en US-09). Reemplaza la lista. |
| Cómo se vuelve a la lista | Botón "← Volver" en la cabecera del sidebar **+ tecla Esc**. |
| Mini-mapa dentro del detalle | **No.** El mapa principal ya muestra el poste. En su lugar, un link a Google Maps. |
| Link a Google Maps | Generado en backend: `https://www.google.com/maps?q=<lat>,<lon>`. Abre en pestaña nueva. **No usamos API de Google, solo URL.** |
| `avgConfidence` y métricas derivadas | **Persistidas en `Pole`** (definido en US-06). El endpoint las lee directo, sin AVG/COUNT. |
| Lazy load de la imagen | Sí, `<img loading="lazy">`. Solo se descarga cuando el sidebar se abre. |
| Formato de coordenadas | Decimal con 6 decimales: `-33.456900, -70.648300`. |
| Placeholder si `referenceFramePath` es null | Ícono genérico + texto "Sin imagen disponible". |
| Formato del rango temporal | `HH:MM:SS` (ej. "00:00:12"). Calculado backend. |
| Edición de atributos | **Inline en el sidebar de detalle**. Checkboxes y textarea son interactivos. El PATCH lo cubre US-11. |
| Lightbox al click en la imagen | **Sí.** Modal simple con la imagen en tamaño original. |
| Botón "Ver frame en video original" | **Sí, incluido en demo.** Modal con `<video>` HTML5 que hace seek a `firstSeenMs`. Requiere endpoint nuevo `GET /videos/:id/file` con soporte de Range requests. |
| Botón "Re-analizar este poste" (US-15) | **Oculto en demo.** Se agrega cuando US-15 esté implementado. |
| Sección de debug | **Visible solo si `UI_DEBUG_MODE` activo** (toggle global de la UI, **no confundir con `DEBUG_MODE` del backend**). Incluye `rawMidLat/Lon`, `headingDegrees`, `positionStdDevMeters`, link a "Ver todas las mediciones". |
| Alias para el filename del video | Documentado como futuro. Por ahora se muestra el filename original. |

## Contrato del endpoint

```
GET /poles/:id
```

```json
{
  "id": 1,
  "videoId": 42,
  "videoFilename": "recorrido_calle14.mp4",
  "trackId": 7,

  "latitude": -33.4569,
  "longitude": -70.6483,
  "rawMidLatitude": -33.4569,
  "rawMidLongitude": -70.6480,
  "side": "RIGHT",
  "headingDegrees": 87.3,

  "measurementCount": 42,
  "avgConfidence": 0.81,
  "positionStdDevMeters": 1.4,
  "lowConfidencePosition": false,
  "firstFrameNum": 12,
  "lastFrameNum": 287,
  "firstSeenAt": "00:00:12",
  "lastSeenAt": "00:00:23",
  "firstSeenMs": 400,
  "lastSeenMs": 9567,

  "hasElectricity": true,
  "plannedForFiber": false,
  "installationNotes": null,

  "referenceFrameUrl": "/poles/1/reference-frame",
  "videoFileUrl": "/videos/42/file",
  "googleMapsUrl": "https://www.google.com/maps?q=-33.4569,-70.6483",

  "createdAt": "2026-05-23T14:39:00Z",
  "updatedAt": "2026-05-23T14:39:00Z"
}
```

**Notas del response**:
- `videoFilename` proviene de un JOIN con `Video`. Útil para contexto (de qué video viene este poste).
- `firstSeenAt` / `lastSeenAt` ya formateados en HH:MM:SS para evitar duplicar lógica en el frontend.
- `firstSeenMs` / `lastSeenMs` se incluyen igual porque el video player necesita el valor en ms para hacer seek.
- `videoFileUrl` apunta al endpoint que sirve el MP4 original.
- `googleMapsUrl` generado en backend (una línea).
- `rawMid*` y `headingDegrees` se envían siempre pero solo se muestran en debug.

## Endpoints nuevos que esta historia agrega

```
GET /videos/:id/file
→ MP4 binario con Content-Type: video/mp4
→ Soporta HTTP Range requests para seek/streaming
→ Cache-Control: public, max-age=3600 (videos no cambian)
```

**Por qué Range requests**: el `<video>` HTML5 envía `Range: bytes=N-M` para pedir solo el segmento necesario y poder hacer seek sin descargar el video completo. NestJS lo maneja con `res.sendFile()` y la opción `{ acceptRanges: true }` o con un controller manual que lee chunks.

## Layout del sidebar (esquema)

```
┌─────────────────────────────┐
│ ← Volver | [DEBUG] toggle    │
│ ═══════════════════════════  │
│ Poste #1                     │
│ Track 7 | recorrido_calle14  │
│                              │
│ ───  IMAGEN  ───             │
│ [foto del poste]  🔍 click   │
│ (click → lightbox)           │
│                              │
│ ───  UBICACIÓN  ───          │
│ Lat: -33.456900              │
│ Lon: -70.648300              │
│ Lado: 📍 Derecha             │
│ 🌐 Ver en Google Maps        │
│                              │
│ ───  DETECCIÓN  ───          │
│ Visto en 42 frames           │
│ Confidence promedio: 0.81    │
│ Detectado entre              │
│  00:00:12 y 00:00:23         │
│ 🎬 Ver en el video           │
│                              │
│ ───  INFRAESTRUCTURA  ───    │
│ ☑ Tiene electricidad         │
│ ☐ Planificado para fibra     │
│ Notas:                       │
│ [    textarea    ]           │
│ [ Guardar cambios ]   ← US-11│
│                              │
│ ── DEBUG (si activo) ──      │
│ Mediana sin offset:          │
│   -33.456900, -70.648000     │
│ Heading: 87.3°               │
│ Dispersión: 1.4 m            │
│ ⚠️ Baja confianza GPS         │
│ Ver mediciones (link)        │
└─────────────────────────────┘
```

## Criterios de aceptación

- [ ] Endpoint `GET /poles/:id` devuelve el JSON expandido.
- [ ] Si el `id` no existe → `404` con mensaje legible.
- [ ] El sidebar muestra al menos: imagen, lat/lon formateado, lado, métricas básicas, atributos editables.
- [ ] Click en imagen → lightbox con la imagen en tamaño original. Click fuera o Esc para cerrar.
- [ ] Click en "Ver en el video" → modal con `<video>` que hace seek a `firstSeenMs`. Esc cierra.
- [ ] El video se sirve por `GET /videos/:id/file` y soporta Range requests (verificable con `curl -H "Range: bytes=0-1000"`).
- [ ] Botón "← Volver" y tecla **Esc** cierran el detalle y vuelven a mostrar la lista.
- [ ] Si `referenceFramePath` es null → placeholder "Sin imagen disponible".
- [ ] La sección debug **solo aparece si el toggle `UI_DEBUG_MODE` está ON** (localStorage del browser, independiente del `DEBUG_MODE` del backend).
- [ ] Atributos editables se muestran con los valores actuales. La lógica de guardado es US-11.
- [ ] El sidebar es navegable sin necesidad de mouse (al menos Esc para cerrar).

## Variables / configuración

| Variable / Toggle | Tipo | Descripción |
|--------------------|------|-------------|
| `UI_DEBUG_MODE` (UI toggle) | Boolean en `localStorage` del browser | Activa la sección debug del sidebar. **No es una env var del backend** (el backend tiene su propio `DEBUG_MODE` con sentido distinto: verbosidad del script Python y conservar archivos intermedios). |

## TODO / pendientes

- **Botón "Re-analizar este poste"** → aparece cuando US-15 esté lista.
- **Botón "Eliminar este poste"** individual → fuera de scope demo (en demo se borra el video entero, US-12).
- **Lightbox con navegación entre postes (← →)** → mejora futura.
- **Bbox overlay sobre el video player** → mostrar el rectángulo del bbox sobre el video mientras reproduce. Complejo, post-demo.
- **Alias para video filename** → en demo se muestra el filename original. En el futuro: campo editable `Video.displayName`.
- **Atajos de teclado**: Esc (cerrar) implementado, flechas ↑↓ para navegar entre postes → post-demo.
- **Vista "tabla de mediciones"** → el link de debug podría abrir una tabla con todas las mediciones del poste (frame, confidence, bbox, GPS). Útil para deep debugging. Post-demo.

## Notas de implementación

### Por qué el video player necesita Range requests

El `<video>` HTML5 hace requests con header `Range: bytes=N-M` cuando el usuario hace seek. Sin soporte de Range:
- El browser descarga el archivo completo antes de poder hacer seek.
- Para un video de 200 MB, eso son varios segundos de espera y mucho ancho de banda.

Con Range:
- El browser pide solo el segmento que necesita reproducir.
- Seek instantáneo, ahorro de tráfico.

NestJS soporta esto con `res.sendFile(path, { acceptRanges: true })` o configurando `@nestjs/serve-static` correctamente.

### Por qué la edición es inline en este sidebar

Alternativa: abrir un modal de edición separado al hacer click en "Editar". Más botones, más clicks, peor UX.

Inline: los inputs son editables desde el momento que se abre el detalle. El botón "Guardar cambios" se habilita solo si hay cambios pendientes (dirty state). Es lo que hace cualquier panel de propiedades moderno (Figma, Notion, etc.).

El backend (PATCH) sigue siendo responsabilidad de US-11. Esta historia solo se ocupa de **mostrar** los valores actuales en controles editables.

### Sección debug: cómo aparece y desaparece

- En la cabecera del sidebar hay un toggle pequeño "[DEBUG]".
- Su estado se guarda en `localStorage` del browser (sobrevive recargas).
- Cuando está OFF: sección debug oculta, fields como `rawMid*` no se muestran.
- Cuando está ON: sección debug visible al final del sidebar, con info técnica.

El backend **siempre envía** los campos de debug en el JSON (`rawMidLatitude`, `headingDegrees`, etc.). El frontend decide si renderizarlos. Razón: evitar dos contratos de endpoint distintos.

### Edge case: video archivo inaccesible

Si el archivo MP4 fue borrado del disco (limpieza manual, error, etc.) pero el `Video` todavía existe en BD:
- `GET /videos/:id/file` → `404 Not Found`.
- En la UI, el botón "Ver en el video" hace fetch, recibe 404, muestra "Video original no disponible. ¿Se eliminó del servidor?".
- La imagen del poste y los datos siguen viéndose normalmente.

### Performance del endpoint

- Una query a `Pole` (PK lookup, instantáneo).
- Un JOIN con `Video` para obtener filename, fps, durationMs.
- Sin agregaciones (todo persistido).
- **Tiempo esperado**: <5ms.
