# US-12 — Eliminar un video y todos sus postes

**Como** técnico
**quiero** poder borrar un video (y todo lo que generó)
**para** poder re-subir el mismo archivo si algo salió mal, o limpiar pruebas.

**Depende de**: US-02.
**Relacionada**: US-13 (manejo de errores — eliminar es el mecanismo oficial de "reintento").

## Descripción

Endpoint `DELETE /videos/:id` que borra en cascada el `Video` y todo lo asociado en BD (`Pole`, `Measurement`, `GpsPoint`), y limpia el directorio del disco. **Libera el `fileHash`**, permitiendo re-subir el mismo archivo después.

Es el **único mecanismo de reintento** en demo: si un video queda `FAILED`, el usuario lo borra y lo vuelve a subir.

No se puede borrar un video en estado `PROCESSING_*` (devuelve `409`). Si quedó colgado, el cron de US-08 lo marca `FAILED` automáticamente después de `MAX_PROCESSING_MINUTES`, y ahí sí se puede borrar.

## Decisiones cerradas

| Tema | Decisión |
|------|----------|
| Endpoint | `DELETE /videos/:id` |
| Response éxito | `204 No Content` |
| Response si no existe | `404 Not Found` |
| Response si está `PROCESSING_*` | `409 Conflict` con mensaje "No se puede eliminar un video que está procesándose. Esperá a que termine o falle." |
| `?force=true` para PROCESSING | **No** en demo. Si está colgado, esperar al cron de US-08 (max 20 min). Anotado como mejora futura. |
| Orden de operaciones | **BD primero (cascada), disco después.** Si el disco falla → log warning, archivos huérfanos quedan para limpieza futura. |
| Storage layout | Todo lo de un video vive en `<STORAGE_PATH>/videos/<id>/` (video.mp4, track.gpx, frames/, processing.log, output.json). **Un solo `rm -rf videos/<id>/`** borra todo. |
| Borrado físico vs lógico | **Físico** (delete real). Soft delete = post-demo si se necesita auditoría. |
| BullMQ job en estado `PENDING` | Al hacer DELETE, dequeue del job además de borrar la BD. Evita que el worker tome un job huérfano. |
| Worker defensivo | Si toma un job y al leer el `Video` no existe → log warning, completar job como no-op. |
| Cleanup en disco si archivos ya no existen | Ignorar y loggear warning. No fallar. |
| Confirmación UI | **Simple confirm con info contextual**: muestra filename + fecha de subida (no requiere tipear). Ej.: "¿Eliminar `recorrido_calle14.mp4` subido el 23/05/2026 14:32? Esta acción no se puede deshacer." |
| Botón "Eliminar" — ubicación | En la **lista de videos** (header de cada card) **y** en el **header del map view** (US-09). |
| Loading state | Botón → "Eliminando..." (disabled) mientras el DELETE está en vuelo. |
| Concurrencia (dos usuarios borrando) | Last write wins. El segundo recibe 404. UI muestra "ya no existe, recargá". |
| Después de borrar (UI) | Redirect a `/videos` (lista) + toast "Video eliminado". |
| Frontend frente a 404 en otras fetches | Si la UI estaba viendo el detalle/mapa de un video recién borrado → toast + redirect a `/videos`. |
| Bulk delete / multi-select | No para demo. Documentado como futuro. |
| Undo | No para demo. Documentado como futuro. |
| Permisos / auth | **Sin auth en demo**: cualquiera puede borrar. Anotado para producción (rol "admin" o "owner"). |
| Response cuando disco falla pero BD ok | **Siempre `204`**. El usuario ya cumplió su intención. El fallo en disco se loggea para auditoría. |
| Log estructurado del delete | `{ event: "video.deleted", videoId: 42, polesDeleted: 12, gpsPointsDeleted: 60, filesRemoved: true, ts: "..." }`. |

## Contrato del endpoint

### Request
```
DELETE /videos/:id
```

### Response 204
Sin body. La operación se considera exitosa cuando la BD se borró, independiente del estado del disco.

### Response 404
```json
{ "statusCode": 404, "message": "Video no encontrado" }
```

### Response 409
```json
{
  "statusCode": 409,
  "message": "No se puede eliminar un video que está procesándose. Esperá a que termine o falle.",
  "currentStatus": "PROCESSING_DETECTION"
}
```

## Criterios de aceptación

- [ ] DELETE devuelve `204` si existía y se borró.
- [ ] DELETE devuelve `404` si el `id` no existe.
- [ ] DELETE devuelve `409` si el `Video.status` empieza con `PROCESSING_`.
- [ ] La cascada de Prisma (`onDelete: Cascade`) borra `Pole`, `Measurement`, `GpsPoint`.
- [ ] Si el `Video` estaba en `PENDING`, el job de BullMQ se dequea para que no lo tome el worker.
- [ ] Worker es defensivo: si toma un job cuyo Video no existe → log warning, no falla.
- [ ] Hook `afterDelete` borra recursivamente la carpeta `<STORAGE_PATH>/videos/<id>/`.
- [ ] Si el borrado en disco falla, el endpoint igual devuelve `204` y loggea el fallo.
- [ ] Después de un DELETE exitoso, el mismo archivo (mismo SHA-256) se puede re-subir sin obtener `409`.
- [ ] La UI muestra confirmación con filename + fecha de subida antes de disparar el DELETE.
- [ ] La UI muestra "Eliminando..." mientras el DELETE está en vuelo.
- [ ] Después del DELETE, la UI redirecciona a `/videos` con un toast "Video eliminado".
- [ ] Si la UI estaba viendo un recurso del video recién borrado y aparece 404 → toast + redirect.
- [ ] Log estructurado registra cada DELETE con conteos.

## TODO / pendientes

- **`?force=true` para PROCESSING colgado**: si el cron de 20 min molesta en testing, agregar query param que permite forzar el delete, kill del child_process Python (vía PID guardado en el job) y limpieza del estado.
- **Bulk delete**: seleccionar múltiples videos en la lista y borrar de una. Futuro.
- **Undo (deshacer en N segundos)**: soft delete con TTL de 30s antes de borrar físicamente. Futuro.
- **Soft delete + tabla de auditoría**: cuando haya auth, mantener `deletedAt` en lugar de borrar físicamente. Permite recovery y trazabilidad.
- **Cleanup job de archivos huérfanos**: cron que detecta carpetas `videos/<id>/` sin `Video` correspondiente en BD y las borra. Cubre fallas de disco históricas.
- **Permisos por rol**: en producción, solo "admin" u "owner" del video puede borrar.

## Notas de implementación

### Por qué BD primero, disco después

Si invertimos el orden:
- Disco primero: si el delete de BD falla, queda un `Video` en BD apuntando a archivos que ya no existen. El usuario ve datos rotos.
- BD primero: si el disco falla, quedan archivos huérfanos en disco. Invisibles al usuario, limpiados por job futuro.

Los archivos huérfanos son un problema de housekeeping. Los datos huérfanos son un problema de UX.

### Por qué `<STORAGE_PATH>/videos/<id>/` como root del video

Tener todos los archivos de un video en una carpeta hace el cleanup trivial: un `rm -rf` y listo. Si los archivos estuvieran dispersos (`videos/<id>.mp4`, `gpx/<id>.gpx`, `frames/<id>/`), tendríamos que coordinar múltiples deletes con sus propios fallos.

Layout final:
```
<STORAGE_PATH>/
  videos/
    42/
      video.mp4
      track.gpx
      frames/
        pole_7.jpg
        pole_9.jpg
        ...
      processing.log
      output.json
```

### Por qué siempre 204 incluso si disco falla

La operación que le importa al usuario es "el video desaparece de mi vista". Eso se logra borrando la BD. Los archivos en disco son detalle de implementación.

Si devolviéramos 5xx cuando el disco falla:
- El usuario reintentaría el DELETE → 404 (porque BD ya no tiene el video).
- Confusión.

Devolver 204 + loggear es lo correcto. El cleanup job se ocupa del disco.

### Por qué dequeue del BullMQ job en PENDING

Sin dequeue:
- DELETE borra el `Video` de BD.
- Worker toma el job (`{ videoId: 42 }`).
- Worker hace `prisma.video.findUnique(42)` → null.
- Worker tiene que manejar este caso, loggear, terminar como no-op.

Con dequeue:
- DELETE borra el `Video` y remueve el job de BullMQ.
- Worker nunca lo toma.
- Menos ruido en logs, menos casos defensivos.

Ambas son válidas. Hacemos las dos: dequeue proactivo + worker defensivo. Defensa en profundidad.

### Por qué simple confirm con info contextual

Alternativas que descartamos:
- **Solo "OK / Cancel"**: muy fácil de apretar por accidente, no da contexto.
- **Tipear el filename**: lo que hace GitHub para borrar repos. Demasiado fricción para una demo donde se reintentos son frecuentes.

Nuestro mid-point: muestra filename + fecha de subida en el mensaje. El usuario ve concretamente qué va a borrar antes de confirmar. Sin tipeo extra.

Ejemplo:
```
¿Eliminar "recorrido_calle14.mp4" subido el 23/05/2026 14:32?
Esta acción no se puede deshacer.

[ Cancelar ]  [ Eliminar ]
```
