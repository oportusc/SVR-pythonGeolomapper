# US-01 — Capturar video y track GPX en campo

**Como** técnico de campo
**quiero** grabar un video del recorrido con una cámara montada en el vehículo y un track GPS desde el celular
**para** que el sistema pueda procesarlos juntos y mapear los postes detectados.

## Descripción (pincelazo)

Esta historia **no es de código**, es de **procedimiento + hardware**. Define cómo el técnico debe capturar los datos antes de subirlos. Si esto se hace mal, el resto del pipeline produce basura georreferenciada.

### Cambio respecto a v0

Antes asumíamos que el celular grababa video y GPX simultáneamente. Eso no aplica: **la cámara es un dispositivo separado** (típicamente una cámara de acción tipo GoPro/Insta360, o similar) **montada en el vehículo** (probablemente en el techo). El celular queda en la cabina como dispositivo de GPS.

Esto introduce el problema de **sincronización entre dos relojes independientes**.

### Setup físico

```
   ┌────────────────────────────┐
   │  Cámara montada en techo   │  ← graba video MP4
   │  (campo de visión: calle)  │
   └────────────────────────────┘
              │  (mismo vehículo, distintos relojes)
   ┌────────────────────────────┐
   │  Celular en la cabina      │  ← graba GPX (1 pto/seg)
   └────────────────────────────┘
```

### Dos escenarios posibles

#### Escenario A — Cámara con GPS integrado (recomendado)

Cámaras tipo **GoPro Hero 5+**, **Insta360 One X+**, **DJI Osmo Action 4** tienen GPS interno. El archivo MP4 contiene un stream de metadatos (GPMF en GoPro) con la posición lat/lon a lo largo del tiempo. **Un solo archivo, un solo reloj, sin sincronización manual.**

**Implicancia técnica**: el sistema necesita una librería para parsear GPMF (`gpmf-parser` en Node, `gopro-overlay` en Python). En este caso, **no se sube GPX** — el GPS se extrae del propio MP4.

Pro:
- Sin sync manual.
- Un solo archivo para subir.
- Precisión y frecuencia de GPS típicamente buenas (5-18 Hz).

Con:
- Hardware específico (la cámara tiene que tener GPS).
- Parseo de GPMF agrega complejidad al backend.

#### Escenario B — Cámara sin GPS + celular con GPX (elegido para la demo)

Cámara de acción cualquiera + celular con app de GPX logger (Geo Tracker, GPSLogger, GPX Tracker). Dos archivos independientes con **dos relojes distintos**.

**Problema técnico central**: hay que sincronizar los relojes. Esto es lo que llamamos el **desfase** y tiene que resolverse antes de la demo. Ver la sección siguiente para los planes posibles.

### Decisión actual

- **Demo**: Escenario B con un plan de sincronización todavía por decidir.
- **Futuro**: migrar a Escenario A cuando se consiga cámara con GPS. La arquitectura ya lo soporta vía la interfaz `IGpsSource` (implementaciones `GpxFileGpsSource` ahora, `EmbeddedGpmfGpsSource` después).

---

## Desfase entre cámara y celular (problema abierto)

### El problema, en una frase

La cámara y el celular tienen relojes independientes. Si el operador no los arranca exactamente en el mismo instante, el sistema cruza datos mal: **un frame del video se asocia con una posición GPS que no le corresponde**.

A velocidad de tráfico urbano (~30 km/h ≈ 8 m/s):

```
1 segundo de desfase → ~8 metros de error en la posición del poste
3 segundos           → ~25 metros (poste aparece en la cuadra equivocada)
5 segundos           → ~40 metros
```

### Planes posibles (todos documentados, ninguno elegido todavía)

#### Plan A — Apretar los dos botones "a la vez"
El operador inicia GPX y cámara con la menor diferencia posible.
- **Precisión**: 0.5–2 s (~4–16 m).
- **Esfuerzo dev**: cero.
- **Pro**: nada que implementar.
- **Contra**: error real, dependiente del operador.

#### Plan B1 — Marker visual + ingreso manual del offset
El operador muestra un cronómetro grande en la pantalla del celular frente a la cámara durante 3 segundos antes de arrancar. Al procesar, abre la UI, ve el frame del cronómetro, ingresa el offset a mano.
- **Precisión**: <100 ms.
- **Esfuerzo dev**: bajo (campo `syncOffsetMs` en la UI + visor de frames del video).
- **Pro**: precisión alta, simple.
- **Contra**: requiere disciplina del operador + paso manual.

#### Plan B2 — Marker visual + OCR automático
Igual que B1, pero un OCR (Tesseract / EasyOCR) lee el timestamp del frame automáticamente.
- **Precisión**: <100 ms.
- **Esfuerzo dev**: medio (integrar OCR, manejar errores de lectura).
- **Pro**: precisión alta sin paso manual.
- **Contra**: overkill para una demo; OCR puede fallar con vibración o luz mala.

#### Plan C — Sincronización por audio (claqueta digital)
El celular emite un pitido distintivo (ej. 1 kHz por 200 ms) al arrancar el GPX. La cámara, que graba audio, captura el pitido. El worker detecta el pico en el audio con FFT y calcula el offset.
- **Precisión**: ~30 ms (1 frame a 30 fps).
- **Esfuerzo dev**: medio (~50 líneas de Python).
- **Pro**: cero esfuerzo del operador, precisión excelente, sin hardware nuevo.
- **Contra**: requiere que la cámara grabe audio y que el ambiente no sea ensordecedor. Al operador no le gusta mucho — descartado en una primera lectura, dejar como opción si los otros planes fallan.

#### Plan D — Detección automática de "inicio de movimiento"
Usar optical flow (OpenCV) en el video para detectar el primer frame con movimiento, y el primer punto del GPX con velocidad > 1 m/s. Alinear ambos instantes.
- **Precisión**: ~1 s (limitado por resolución temporal del GPX).
- **Esfuerzo dev**: medio (~20 líneas de OpenCV).
- **Pro**: totalmente automático, sin acción del operador.
- **Contra**: solo funciona si el vehículo arranca detenido; falla si el video empieza ya en movimiento.

#### Plan E — App custom en el celular que dispara ambos
App propia que al apretar "Start" arranca el GPX y manda comando vía WiFi a la cámara para arrancarla (API de GoPro / Sony / DJI).
- **Precisión**: <100 ms.
- **Esfuerzo dev**: alto (desarrollar app móvil).
- **Pro**: precisión alta sin acción extra del operador.
- **Contra**: fuera de scope para la demo.

#### Plan F — Migrar a cámara con GPS integrado (Escenario A)
El desfase desaparece porque ambos datos vienen del mismo dispositivo.
- **Precisión**: perfecta.
- **Esfuerzo dev**: medio (parser GPMF en el backend).
- **Pro**: solución definitiva.
- **Contra**: requiere comprar/conseguir hardware específico.

### Tabla comparativa

| Plan | Precisión | Esfuerzo dev | Esfuerzo operador | Apto demo |
|------|-----------|--------------|-------------------|-----------|
| A — Apretar a la vez | 4–16 m | 0 | bajo | ✅ provisional |
| B1 — Marker manual | <1 m | bajo | medio | ✅ |
| B2 — Marker + OCR | <1 m | medio | bajo | ⚠️ overkill |
| C — Audio sync | <1 m | medio | bajo | ⏸️ descartado (revisable) |
| D — Motion detect | ~8 m | medio | nulo | ⚠️ depende |
| E — App custom | <1 m | alto | bajo | ❌ fuera scope |
| F — Cámara con GPS | 0 | medio | nulo | 🔜 futuro |

### Decisión pendiente

⚠️ **Hay que elegir un plan antes de implementar US-02, US-03 y US-05.**

Sugerencia para discutir con el compañero: **A para los primeros end-to-end** mientras se arma todo + **B1 como solución final de la demo**, dejando D o C como fallback automático si B1 no se hace por algún motivo. F queda en la hoja de ruta.

## Criterios de aceptación (alto nivel)

- [ ] La cámara está montada de forma estable (vibración mínima) con vista clara hacia la calle (no al cielo, no al pavimento).
- [ ] El video cubre todo el recorrido sin cortes.
- [ ] **Escenario A**: el MP4 contiene metadatos GPMF (verificable con `ffprobe -i video.mp4`).
- [ ] **Escenario B**: el GPX arranca **antes** y termina **después** del video. Frecuencia >= 1 Hz.
- [ ] El video pesa < 200 MB y dura < 1 minuto (límites de la demo).
- [ ] Existe un procedimiento documentado paso a paso para que cualquier técnico pueda repetirlo.

## TODO / preguntas abiertas

- **⚠️ DECIDIR PLAN DE SINCRONIZACIÓN** (ver sección "Desfase entre cámara y celular"). Bloquea US-02, US-03 y US-05.
- ¿Qué cámara concreta vamos a usar? Influye en formato de video y si más adelante migramos a Escenario A (Plan F).
- ¿La cámara graba en el formato que YOLO acepta sin transcodificar? MP4 H.264 sí, MOV/HEVC podría requerir conversión.
- ¿Estabilización: la cámara la hace por hardware o queda como "tema del operador"?
- ¿Qué pasa si el GPX pierde señal bajo árboles densos o cerca de edificios altos (cañón urbano)? ¿Interpolamos o marcamos esos tramos como inválidos?
- ¿Procedimiento de fin de grabación: parar cámara, luego GPX, luego copiar archivos?
- ¿Manual / cheat sheet en PDF para el técnico, con el plan de sync elegido?
- ¿Qué app de GPX vamos a recomendar oficialmente? (Geo Tracker / GPSLogger / GPX Tracker)

## Impacto en otras historias

⚠️ Esta decisión afecta también a:

- **US-02 — Subir archivos**: en Escenario A se sube **un solo MP4** (sin GPX). En Escenario B se suben **dos archivos**. La firma del endpoint cambia.
- **US-03 — Validar y encolar**: la validación cambia (verificar GPMF embebido vs parsear GPX).
- **US-05 — Sincronizar con GPS**: en Escenario A, se extrae el GPS del MP4 directamente, no hay desfase de relojes. En Escenario B, hay que aplicar `syncOffsetMs`.

Hay que tocar esas tres historias después de cerrar esta.
