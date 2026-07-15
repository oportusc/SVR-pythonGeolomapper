# US-05 — Sincronizar detecciones con coordenadas GPS

**Como** sistema
**quiero** cruzar cada detección de poste con la posición GPS del vehículo en ese instante
**para** que cada detección tenga una coordenada geográfica.

**Depende de**: US-04.
**⚠️ Parcialmente bloqueada por US-01**: la aplicación del `syncOffsetMs` depende del plan de sincronización (A/B1/B2/C/D/E/F). El resto de la historia se puede implementar sin esa decisión, asumiendo offset = 0 por ahora.

## Descripción

El worker, después de obtener el `output.json` del script Python (con todas las detecciones de postes), parsea el archivo GPX subido junto con el video. Convierte cada `<trkpt>` del GPX en un `GpsPoint` y los persiste todos en la base de datos asociados al `Video`.

Después, para cada detección, calcula la posición del vehículo en ese instante usando **interpolación Catmull-Rom** entre los `GpsPoint` vecinos. El resultado se persiste como `cameraLatitude` y `cameraLongitude` en cada `Measurement`.

Todo el procesamiento del GPX se hace en el **worker de NestJS** (no en el script Python), manteniendo al script Python "puro" (solo CV).

## Decisiones cerradas

| Tema | Decisión |
|------|----------|
| Lenguaje del parser GPX | **NestJS / Node.js** (no Python). El script Python no toca GPS. |
| Librería de parseo GPX | **`gpxparser`** (npm). Minimal y suficiente. Migrable a `@tmcw/togeojson` si después necesitamos manipulación geo más sofisticada. |
| Persistencia de GpsPoint | **Todos los puntos del GPX se persisten**, incluso los marcados como outliers (para auditoría). |
| Interpolación | **Catmull-Rom** (curva suave, considera puntos vecinos). Maneja curvas y cambios de calle mejor que la lineal. |
| Cálculo de velocidad por punto | **Calculada al ingestar** usando fórmula de Haversine entre puntos consecutivos. Se persiste en `GpsPoint.speedKmh`. |
| Múltiples `<trk>` en el GPX | Se **concatenan todos los `<trkpt>` en orden temporal**. Las pausas quedan como huecos naturales en el offset. |
| Puntos fuera de orden temporal | Se **ordenan por timestamp** al ingestar (defensivo, raro pero posible). |
| GPX con < 2 puntos válidos | Se **rechaza en US-03** (validación previa) con `FAILED` y mensaje claro. |
| Manejo de outliers (saltos imposibles) | Los puntos cuya velocidad implícita supere `GPS_MAX_SPEED_KMH` (configurable) se marcan `isOutlier = true` y se **ignoran al interpolar**, pero se persisten. |
| Manejo de huecos en el GPX | Si hay un hueco > `GPS_GAP_WARNING_SECONDS` (configurable) entre dos puntos, se emite warning en el log. **No se descartan detecciones**; se interpolan igual con los puntos disponibles, pero quedan marcadas como `lowConfidenceSync = true` en `Measurement`. |
| Sincronización (offset entre relojes) | **Bloqueado por US-01**. Por ahora se asume `syncOffsetMs = 0` (Plan A implícito). |
| Detecciones fuera del rango cubierto por el GPX | Se descartan con log. No tiene sentido inventar una posición. |

## Schema de `GpsPoint`

```prisma
model GpsPoint {
  id         Int      @id @default(autoincrement())
  videoId    Int
  video      Video    @relation(fields: [videoId], references: [id], onDelete: Cascade)
  offsetMs   Int                       // ms desde el primer punto del GPX
  latitude   Float                     // grados, WGS84
  longitude  Float                     // grados, WGS84
  altitude   Float?                    // metros sobre nivel del mar (opcional)
  speedKmh   Float                     // calculada al ingestar
  isOutlier  Boolean  @default(false)  // true si supera GPS_MAX_SPEED_KMH

  @@index([videoId, offsetMs])
}
```

## Cambios en el schema de `Measurement`

Agregar:
```prisma
model Measurement {
  // ... campos existentes ...
  cameraLatitude     Float
  cameraLongitude    Float
  lowConfidenceSync  Boolean  @default(false)   // true si interpolado dentro de un hueco grande
}
```

## Criterios de aceptación

- [ ] El parser de GPX (`gpxparser`) ingresa todos los `<trkpt>` de todos los `<trk>` del archivo.
- [ ] Los puntos se ordenan por timestamp antes de procesarse.
- [ ] Cada `GpsPoint` persiste con `videoId`, `offsetMs`, `latitude`, `longitude`, `altitude?`, `speedKmh`, `isOutlier`.
- [ ] `speedKmh` se calcula con Haversine sobre los dos puntos vecinos (en `GpsPoint[0]` la velocidad es 0).
- [ ] Puntos con `speedKmh > GPS_MAX_SPEED_KMH` se marcan `isOutlier = true` y se **excluyen** del set usado para interpolar.
- [ ] Para cada detección con `offsetMs = X`, se calculan `cameraLatitude` / `cameraLongitude` por **Catmull-Rom** usando los 4 puntos no-outlier más cercanos (2 antes, 2 después).
- [ ] Si la detección cae dentro de un hueco > `GPS_GAP_WARNING_SECONDS`, su `Measurement` queda con `lowConfidenceSync = true`.
- [ ] Si la detección cae fuera del rango temporal del GPX, se descarta con log.
- [ ] Toda la persistencia (`GpsPoint[]` + `Measurement[]` + `Pole[]`) ocurre en **una sola transacción** atómica.

## Variables de entorno

| Variable | Default | Descripción |
|----------|---------|-------------|
| `GPS_MAX_SPEED_KMH` | `150` | Velocidad implícita máxima entre dos puntos consecutivos del GPX. Si la supera, se marca outlier. **Ajustar en `DEBUG_MODE` según zona** (urbana 100, ruta 200). |
| `GPS_GAP_WARNING_SECONDS` | `10` | Si entre dos puntos consecutivos del GPX hay un gap mayor a este valor, se emite warning y las detecciones en ese rango quedan `lowConfidenceSync = true`. **Ajustar en `DEBUG_MODE` según calidad esperada del GPX**. |
| `SYNC_OFFSET_MS` | `0` | Offset manual entre el reloj del GPX y el reloj del video. Mientras US-01 no se cierre, queda en 0. Cuando se elija un plan de sync, este valor se calcula automáticamente o se ingresa manualmente. |

## TODO pendiente

- **🔒 Aplicación del `SYNC_OFFSET_MS`**: cómo se calcula o ingresa depende del plan elegido en US-01. La implementación actual lo lee del env como fallback, pero la fuente real cambiará según el plan.
- ¿Necesitamos un endpoint `GET /videos/:id/gps-track` para que el frontend dibuje el recorrido? Probablemente sí; se decide al refinar US-09 (mapa).
- ¿Catmull-Rom se implementa a mano (~20 líneas) o usamos librería? Para empezar, a mano; si crece, migrar a `catmull-rom-spline` (npm).
- ¿Validamos que la altitud sea razonable? (ej. < 7000m). Edge case raro, postergable.
- ¿Qué pasa si todos los `GpsPoint` quedan marcados outlier? Hipótesis: `FAILED` con mensaje "GPX corrupto o señal GPS de mala calidad".

## Notas de implementación

### Por qué Catmull-Rom y no lineal

En un recorrido real urbano hay curvas y cambios de calle. Con interpolación lineal, las posiciones interpoladas en una curva caen **fuera de la trayectoria real** (la cuerda en lugar del arco). Catmull-Rom suaviza ese error usando los puntos vecinos para construir una curva que pase por todos los puntos GPS conocidos.

Costo: ~20 líneas extra de código. Beneficio: posiciones más fieles en curvas.

### Por qué persistir outliers

Si un punto del GPX es ruido (salto imposible), borrarlo perdería información útil de debugging. Conservarlo con flag `isOutlier = true` permite:
- Inspeccionar el GPX original sin re-procesarlo.
- Cambiar el threshold en debug mode y re-evaluar sin re-ingestar.
- Mostrar en la UI (futuro) qué tan limpio fue el GPX subido.

### Por qué `lowConfidenceSync` en lugar de descartar

Cuando hay un hueco grande en el GPX, interpolar igual es **mejor que descartar la detección**: tenemos *alguna* idea de dónde estaba el auto, aunque sea imprecisa. El flag avisa al consumidor (frontend, análisis) que esa medición tiene menor confianza, y se puede filtrar o pintar distinto si hace falta.
