# US-06 — Calcular la posición final de cada poste

**Como** sistema
**quiero** asignar a cada poste una única coordenada lat/lon estable
**para** poder mostrarlo como un marcador en el mapa.

**Depende de**: US-05.

## Descripción

Después de que US-05 sincronizó todas las detecciones con GPS, cada `trackId` tiene N mediciones, cada una con `cameraLatitude` / `cameraLongitude`. El cálculo de la posición del poste se hace en **dos pasos**:

### Paso 1 — Mediana de la posición del vehículo
Mediana componente-a-componente de las posiciones GPS del vehículo cuando vio al poste:
```
mid_lat = median(measurement.cameraLatitude  for m in pole.measurements)
mid_lon = median(measurement.cameraLongitude for m in pole.measurements)
```

**¿Por qué mediana y no promedio?** Robustez ante outliers: un punto GPS malo no mueve la mediana, pero sí mueve el promedio.

### Paso 2 — Offset de lateralidad (izquierda / derecha)
La mediana del paso 1 deja al poste **"en el medio de la calle"** en el mapa. Como los postes están en las veredas, aplicamos un offset perpendicular a la dirección de marcha hacia el lado correcto:

1. Determinamos el **lado del poste** mirando la posición horizontal del bbox en el frame:
   - Si el centroide x del bbox está en la **mitad izquierda** del frame → poste a la izquierda del vehículo.
   - Si está en la **mitad derecha** → poste a la derecha.
   - Por poste tomamos el **lado mayoritario** entre sus mediciones (más robusto que una sola).
2. Calculamos la **dirección de marcha del vehículo** (heading) a partir de los dos puntos GPS más cercanos en el tiempo (bearing del vector).
3. Calculamos el **vector perpendicular** a esa dirección hacia el lado correcto.
4. Offseteamos la posición `mid_lat`/`mid_lon` por `LATERAL_OFFSET_METERS` (default `3 m`) en ese vector perpendicular.

```
final_lat, final_lon = offset_meters(mid_lat, mid_lon, heading, side, LATERAL_OFFSET_METERS)
```

**Resultado**: postes a ambos lados de la calle aparecen **separados visualmente** en el mapa, cada uno cerca de su vereda real.

**Precisión esperada**: 3-5 m (mejor que sin el offset). La heurística falla cuando:
- El vehículo cambia de dirección dentro del período de detección (cruce, giro).
- El poste está en una esquina (puede dar ambiguo cuál vereda).
- El bbox queda casi al centro del frame (ambigüedad izq/der).

Estas fallas se loggean con warning.

Además de la posición, este paso calcula varias **métricas derivadas** que se persisten en `Pole` y que sirven para la UI, debugging y filtros.

## Decisiones cerradas

| Tema | Decisión |
|------|----------|
| Mínimo de mediciones por poste | **5** (configurable vía `MIN_MEASUREMENTS_PER_POLE`). Postes con menos se descartan como probables falsos positivos. |
| Cálculo de la mediana | Componente-a-componente: `median(lats)` y `median(lons)` por separado. Aproximación válida a escalas pequeñas (<20m de dispersión). |
| Mediciones `lowConfidenceSync` en la mediana | **Incluidas por defecto** (`INCLUDE_LOW_CONFIDENCE_IN_MEDIAN = true`). Configurable para testear ambos comportamientos. |
| Marca de poste con sync pobre | Si **>50%** de las mediciones de un poste tienen `lowConfidenceSync = true`, el poste se marca `lowConfidencePosition = true`. La UI lo pinta distinto. |
| Detecciones duplicadas en un mismo frame | Conservar la de **mayor `confidence`**. Loggear warning. |
| `firstFrameNum` / `lastFrameNum` | Calculados acá: `MIN(frameNumber)` y `MAX(frameNumber)` de las mediciones. |
| Validación post-cálculo | Si `positionStdDevMeters > 30 m`, **loggear warning** pero persistir igual. En `DEBUG_MODE`, exportar detalle del poste sospechoso. |
| Filtro de "postes lejanos" (cuadra paralela) | **No se implementa en demo.** Documentado como problema abierto. |
| Heurística de lateralidad (izq/der) | **Implementada.** Lado determinado por mayoría del centroide horizontal del bbox. Offset perpendicular de `LATERAL_OFFSET_METERS` (default `3 m`) hacia el lado del poste. Desactivable con `ENABLE_LATERAL_OFFSET = false` para comparar. |
| Cálculo del heading del vehículo | A partir de los **dos `GpsPoint` no-outlier más cercanos en el tiempo** a la mediana del poste. Bearing geodésico. |
| Ambigüedad izq/der (bbox cerca del centro) | Si el centroide x del bbox cae en la franja central del `LATERAL_AMBIGUITY_BAND` (default `0.1`, es decir 5% a cada lado del centro), esa medición **no vota** para el lado. Si todas las mediciones quedan en la franja → no se aplica offset (poste se queda en el centro de la calle) y se loggea warning. |
| Estimación avanzada de posición real del poste (bbox + altura + bearing) | **Fuera de scope demo.** Documentado como futuro. |
| Performance | 10 postes × 1800 mediciones = 18k cálculos. Trivial, <100ms en Node single-threaded. No es problema. |

## Métricas derivadas que se persisten en `Pole`

```prisma
enum PoleSide {
  LEFT
  RIGHT
  UNKNOWN
}

model Pole {
  // ... campos ya existentes ...
  latitude                Float        // posición final (mediana + offset lateral si aplica)
  longitude               Float        // posición final (mediana + offset lateral si aplica)
  rawMidLatitude          Float        // mediana de cameraLatitude sin offset (debug/comparación)
  rawMidLongitude         Float        // mediana de cameraLongitude sin offset (debug/comparación)
  side                    PoleSide     // LEFT | RIGHT | UNKNOWN
  headingDegrees          Float?       // dirección de marcha cuando se vio al poste (debug)
  measurementCount        Int          // N mediciones que produjeron el poste
  avgConfidence           Float        // promedio de confidence de YOLO
  positionStdDevMeters    Float        // dispersión: dist. promedio de cada medición a la mediana
  lowConfidencePosition   Boolean      // true si >50% de mediciones eran lowConfidenceSync
  firstFrameNum           Int
  lastFrameNum            Int
}
```

**Por qué cada una**:
- `latitude` / `longitude` → posición final que se usa para pintar en el mapa (con offset lateral si está activo).
- `rawMidLatitude` / `rawMidLongitude` → posición sin offset, persistida para poder **comparar en el mapa "con offset vs sin offset"** y debuggear sin re-procesar.
- `side` → de qué lado de la calle quedó. `UNKNOWN` si la heurística no pudo determinarlo o si `ENABLE_LATERAL_OFFSET = false`.
- `headingDegrees` → para debug: dirección de marcha del vehículo en el momento de la detección.
- `measurementCount` → UI ("detectado en 42 frames") sin COUNT en cada query.
- `avgConfidence` → calidad de detección. UI + debug.
- `positionStdDevMeters` → calidad de localización. <2m bien, >30m sospechoso.
- `lowConfidencePosition` → flag único para UI/filtros.

## Criterios de aceptación

- [ ] Por cada `trackId` único en el `output.json` (con ≥ `MIN_MEASUREMENTS_PER_POLE` mediciones), se crea un `Pole`.
- [ ] Si un `trackId` tiene < `MIN_MEASUREMENTS_PER_POLE`, se descarta sin crear `Pole` ni `Measurement`s asociados.
- [ ] La creación de `Pole[]` + `Measurement[]` ocurre en la misma transacción que `GpsPoint[]` (US-05).
- [ ] Detecciones duplicadas en el mismo frame para el mismo `trackId` se deduplican conservando la de mayor `confidence`.
- [ ] La mediana se calcula con `INCLUDE_LOW_CONFIDENCE_IN_MEDIAN` respetado.
- [ ] `lowConfidencePosition = true` cuando ratio de `lowConfidenceSync` > 0.5.
- [ ] Todas las métricas derivadas (`measurementCount`, `avgConfidence`, `positionStdDevMeters`, `lowConfidencePosition`) se calculan y persisten.
- [ ] Si `ENABLE_LATERAL_OFFSET = true`:
  - [ ] Para cada poste se calcula el lado mayoritario (LEFT/RIGHT/UNKNOWN) mirando el centroide x de los bboxes.
  - [ ] Se calcula el heading del vehículo desde los dos `GpsPoint` no-outlier más cercanos.
  - [ ] Se aplica offset perpendicular de `LATERAL_OFFSET_METERS` hacia el lado del poste.
  - [ ] Si todas las mediciones quedan en la franja de ambigüedad → `side = UNKNOWN`, no se aplica offset, warning en log.
- [ ] Si `ENABLE_LATERAL_OFFSET = false`: `latitude/longitude = rawMid*`, `side = UNKNOWN`.
- [ ] `rawMidLatitude/Longitude` y `headingDegrees` siempre se persisten (para debug).
- [ ] Si `positionStdDevMeters > 30 m`, se emite warning en el log con el `videoId` y `trackId`.

## Variables de entorno

| Variable | Default | Descripción |
|----------|---------|-------------|
| `MIN_MEASUREMENTS_PER_POLE` | `5` | Mediciones mínimas para considerar un poste válido. Postes con menos se descartan. |
| `INCLUDE_LOW_CONFIDENCE_IN_MEDIAN` | `true` | Si las mediciones `lowConfidenceSync` cuentan al calcular la mediana de posición. |
| `LOW_CONFIDENCE_POSITION_THRESHOLD` | `0.5` | Ratio de mediciones `lowConfidenceSync` por encima del cual el `Pole` se marca `lowConfidencePosition = true`. |
| `POSITION_STDDEV_WARN_METERS` | `30` | Umbral de dispersión para emitir warning. |
| `ENABLE_LATERAL_OFFSET` | `true` | Si se aplica el offset perpendicular hacia el lado de la calle. Desactivar para comparar contra el comportamiento "todos los postes en el medio". |
| `LATERAL_OFFSET_METERS` | `3` | Distancia perpendicular a la dirección de marcha (típicamente: medio ancho de calle + vereda). |
| `LATERAL_AMBIGUITY_BAND` | `0.1` | Franja central del frame (10% = 5% a cada lado del centro) donde el bbox no vota por un lado. Bbox en esa zona es "ambiguo". |

## TODO / problemas abiertos

- **🔍 Postes "lejanos" (vistos desde cuadra paralela)**: cuando manejás por Calle A y YOLO detecta un poste de Calle B, ese poste se mapea a una posición de Calle A (equivocada). No tenemos manera barata de filtrarlo sin estimación de distancia. **Acción**: investigar a fondo después de tener el end-to-end funcionando y ver qué tan visible es el problema en el video de prueba real.
- **📐 Mediana geométrica vs mediana por componentes**: usamos la versión por componentes (simple). La mediana geométrica real (centro que minimiza la suma de distancias) requiere librería `geometric-median` o iteración de Weiszfeld. **Diferencia esperada**: submétrica a las escalas que manejamos. Migrar solo si en la práctica vemos sesgos.
- **🗃️ Modelo de storage de mediciones**: actualmente cada detección en cada frame es **una row en `Measurement`** (~18k rows por video de 1 min). Para demo, Postgres lo maneja sin problema. **Pero hay que repensar antes de producción**: ¿row por medición sigue siendo lo correcto, o conviene un formato más compacto (array de bboxes por poste, snapshots cada N frames, etc.)? **Acción**: discutir cuando el demo funcione end-to-end y se vea el volumen real.
- **🔮 Posición avanzada (futuro)**: estimar la posición real del poste con:
  - Distancia desde la cámara: derivada del tamaño del bbox en píxeles + altura promedio del poste (~8 m).
  - Bearing: dirección del vehículo (del GPX) + ángulo horizontal del poste en el frame.
  - Triangulación a partir de múltiples frames.
  
  Mejoraría precisión a 2-3 m. Costo: ~100 líneas + calibración de cámara. **Fuera de scope demo**, agendado para iteración post-demo.

## Notas de implementación

### Por qué incluir `lowConfidenceSync` en la mediana por defecto

Excluir mediciones reduce muestras y empeora la mediana. La mediana es robusta a outliers: si una medición está "mal sincronizada" pero el resto está bien, la mediana se queda donde corresponde. Mejor incluir todo y marcar el poste como sospechoso si la mayoría son de baja confianza.

### Por qué descartar postes con pocas mediciones

A 30 fps, un poste real visible 1 segundo = 30 mediciones. Si un `trackId` aparece solo en 3-4 frames, hay tres posibilidades:
1. Falso positivo de YOLO (sombra, otro objeto).
2. ID switch del tracker (era otro poste con otro ID que se confundió).
3. Poste real visto muy brevemente (perspectiva extrema, oclusión).

Las tres son razones para no confiar. Descartarlos es más seguro que mostrarlos como ruido en el mapa.

### Cómo se calcula `positionStdDevMeters`

```
1. Calcular la mediana (lat, lon).
2. Para cada medición, calcular distancia Haversine entre su (cameraLat, cameraLon) y la mediana.
3. positionStdDevMeters = sqrt(mean(distance²))
```

Es básicamente el RMSE de las posiciones respecto a la mediana. Da una idea de "qué tan apretadas" están las mediciones alrededor del centro.

### Cómo funciona la heurística de lateralidad

**Determinación del lado**:
- Para cada medición de un poste, mirar el centroide x del bbox.
- Si está en el `LEFT` half del frame → vota LEFT.
- Si está en el `RIGHT` half → vota RIGHT.
- Si está en la franja central (`LATERAL_AMBIGUITY_BAND`) → no vota.
- Lado del poste = mayoría de votos. Si hay empate o no hay votos → `UNKNOWN`.

**Cálculo del heading**:
- Tomar los dos `GpsPoint` no-outlier más cercanos en el tiempo a la mediana del poste.
- `headingDegrees = bearing(gps_anterior → gps_posterior)`.
- Bearing geodésico estándar (azimuth en grados, 0° = norte, 90° = este).

**Aplicación del offset**:
- Vector perpendicular al heading hacia el lado correcto:
  - LEFT: heading - 90°
  - RIGHT: heading + 90°
- Convertir `LATERAL_OFFSET_METERS` a delta lat/lon usando la fórmula de destino geodésico.
- Sumar a la mediana.

**Por qué persistir `rawMid*` además del final**:
Si después dudás de la heurística, podés:
- Comparar visualmente en el mapa "con offset vs sin offset" sin re-procesar.
- Recalcular el offset con otro `LATERAL_OFFSET_METERS` (ej. 4 m si la calle es ancha) sin tocar el script Python ni el worker.
- Auditar casos sospechosos donde el lado quedó mal.
