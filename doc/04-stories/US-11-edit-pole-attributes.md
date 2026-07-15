# US-11 — Editar atributos de infraestructura de un poste

**Como** técnico
**quiero** marcar si un poste tiene electricidad, si está planificado para fibra y agregar notas
**para** ir construyendo el inventario que sirva al equipo de instalación.

**Depende de**: US-10 (sidebar con los inputs editables).

## Descripción

Desde el sidebar de detalle del poste (definido en US-10), el técnico edita inline los tres atributos de infraestructura y guarda con un PATCH al backend. La UI hace **optimistic update con rollback** si falla, y los marcadores del mapa se re-evalúan contra los filtros activos (un marker puede aparecer o desaparecer según los filtros si el atributo afectado cambió).

Si el técnico hace algo que descarte cambios sin guardar (volver a la lista, abrir otro poste, cerrar pestaña), se muestra un dialog de confirmación. Para mayor protección contra pérdida accidental, también se intercepta `beforeunload` del browser.

Cualquier cambio se loggea en el server (sin tabla de auditoría todavía, solo log estructurado).

## Decisiones cerradas

| Tema | Decisión |
|------|----------|
| Endpoint | `PATCH /poles/:id/infrastructure` |
| Body | Los 3 campos opcionales (`hasElectricity`, `plannedForFiber`, `installationNotes`). PATCH semántico: solo actualiza los enviados. |
| Validación backend | DTO con `class-validator`: `@IsOptional() + @IsBoolean()` para booleanos; `@IsOptional() + @IsString() + @MaxLength(1000)` para notes. |
| Sanitización XSS | Strip de tags HTML en `installationNotes` antes de guardar. Defensa en profundidad. |
| Validación cruzada (electricidad + fibra) | **No.** Son atributos independientes. |
| Auditoría | Solo `updatedAt` (Prisma `@updatedAt`). Tabla de eventos = futuro (cuando exista auth). |
| Log estructurado de cambios | Sí, una línea por update: `{ event: "pole.updated", poleId: 1, changes: { hasElectricity: { from: false, to: true } } }`. |
| Response | Entidad **completa** actualizada (misma shape que `GET /poles/:id` de US-10). |
| Estrategia de actualización UI | **Optimistic update con rollback**: la UI actualiza inmediato; si el PATCH falla, revierte y muestra error. |
| Botón "Guardar cambios" | Deshabilitado hasta que haya un cambio real (dirty state). Mientras guarda: "Guardando..." (disabled). |
| Botón "Cancelar" | Aparece solo si hay dirty state. Revierte los inputs al estado original (último guardado). |
| Atajo de teclado | **Ctrl+S** (o Cmd+S en Mac) guarda. Implementado con event listener global del sidebar. Documentado en tooltip del botón "Guardar". |
| Dialog de cambios sin guardar | **Opción B**: dialog "Tenés cambios sin guardar. ¿Querés salir?" con "Descartar" / "Cancelar" cuando el usuario navega intencionalmente (← Volver, click en otro poste). |
| Protección extra al cerrar pestaña | `window.addEventListener('beforeunload', ...)` cuando hay dirty state. El browser muestra su confirmación nativa. |
| Race condition: poste borrado durante edición | PATCH devuelve `404`. UI muestra "Este poste ya no existe" y vuelve a la lista. |
| Concurrencia (dos usuarios editando) | Last write wins. Sin locking optimista. Riesgo bajo en demo, anotado para producción. |
| Sync con filtros del mapa | Después de guardar, si un filtro está activo, los marcadores se re-renderizan automáticamente. |

## Contrato del endpoint

### Request
```
PATCH /poles/:id/infrastructure
Content-Type: application/json

{
  "hasElectricity": true,
  "plannedForFiber": false,
  "installationNotes": "Poste en buen estado. Acceso desde vereda norte."
}
```

Los tres campos son **opcionales individualmente** (PATCH parcial):
```
{ "hasElectricity": true }
```
Es válido y solo actualiza ese campo.

### Response 200 (éxito)
Devuelve la entidad completa (misma shape que `GET /poles/:id`):
```json
{
  "id": 1,
  "videoId": 42,
  "trackId": 7,
  "hasElectricity": true,
  "plannedForFiber": false,
  "installationNotes": "Poste en buen estado. Acceso desde vereda norte.",
  "updatedAt": "2026-05-23T18:42:11Z",
  ... (resto de campos como en US-10)
}
```

### Response 400 (validación)
```json
{
  "statusCode": 400,
  "message": ["installationNotes must be shorter than or equal to 1000 characters"],
  "error": "Bad Request"
}
```

### Response 404 (poste no existe)
```json
{ "statusCode": 404, "message": "Poste no encontrado" }
```

## Criterios de aceptación

- [ ] PATCH con body parcial actualiza solo los campos enviados.
- [ ] `installationNotes` máx. 1000 caracteres → sobrepasarlo devuelve `400`.
- [ ] `installationNotes` se sanea de tags HTML antes de persistir.
- [ ] Devuelve la entidad completa actualizada.
- [ ] La UI hace optimistic update: el cambio aparece inmediato sin esperar al server.
- [ ] Si el PATCH falla, la UI revierte el cambio y muestra mensaje de error.
- [ ] El botón "Guardar cambios" está deshabilitado hasta que haya un cambio real.
- [ ] Aparece botón "Cancelar" cuando hay dirty state y revierte al estado original.
- [ ] **Ctrl+S** (Cmd+S en Mac) dispara el guardado cuando hay dirty state.
- [ ] Si el usuario intenta navegar (← Volver, click en otro poste, cerrar el detalle) con cambios sin guardar → dialog de confirmación.
- [ ] Si el usuario intenta cerrar la pestaña/recargar con cambios sin guardar → `beforeunload` dispara confirmación nativa del browser.
- [ ] Si el poste fue eliminado durante la edición → mensaje "Este poste ya no existe" + vuelve a la lista.
- [ ] El log del server registra cada update con `poleId` y los campos modificados (formato estructurado JSON).
- [ ] Después de guardar, los marcadores del mapa se re-renderizan contra los filtros activos.

## TODO / pendientes

- **Persistencia local (localStorage) para no perder cambios accidentales**: cuando el usuario tipea, autosave a `localStorage` cada N segundos. Al reabrir la página, restaurar y preguntar "Encontramos cambios sin guardar de la última sesión, ¿restaurar?". **Documentado como mejora futura.** En demo alcanza con los dos dialogs (intencional + beforeunload).
- **Tabla de auditoría** (`PoleAuditLog`): para producción cuando haya auth (`who edited what when`).
- **Locking optimista** (versionado de la entidad): para evitar last-write-wins en concurrencia. Producción.
- **Rate limiting** del endpoint: prevenir abuso. Producción (`@nestjs/throttler`).
- **Atajos extra de teclado**: Esc para cancelar dirty state. Tab navigation entre inputs. Post-demo.
- **Diff visual antes de guardar**: mostrar "X cambios pendientes" en un badge sobre el botón Guardar. Nice to have.

## Notas de implementación

### Por qué optimistic update con rollback

Alternativa: hacer fetch después del PATCH para reflejar el cambio. Lento.

Con optimistic:
1. Usuario toca el checkbox `hasElectricity`.
2. La UI actualiza el estado local **al instante** (visualmente check).
3. PATCH se envía en background.
4. Si la response es 200, no se hace nada (el estado local ya coincide).
5. Si la response es error (4xx, 5xx, network), se **revierte** el estado local + se muestra error.

Resultado: la UI se siente "instantánea" en el caso feliz (>99% del tiempo).

### Por qué dos capas de protección contra pérdida de cambios

- **Dialog propio** (intencional): cubre cuando el usuario hace click en algo de la app (volver, otro poste, etc.). Buen control sobre el mensaje y los botones.
- **`beforeunload` nativo** (accidental): cubre cuando el usuario cierra la pestaña, recarga (F5), navega a otra URL. Es el único hook que el browser nos permite ahí.

Sin `beforeunload`, un F5 accidental borra todo lo escrito. Con él, el browser pregunta antes de irse (sin custom mensaje desde 2017 por seguridad, pero lo pregunta).

**Mejora futura (localStorage)**: si el usuario ignora el `beforeunload` (le da Salir), perdemos los cambios. LocalStorage los recuperaría al volver. Pero abre un cajón de complejidad (qué hacer si el server tiene otra versión, qué hacer si abren la misma página en dos pestañas). Para demo: suficiente con los dos dialogs.

### Por qué loggear cambios desde ya (sin tabla de auditoría)

Tener una tabla `PoleAuditLog` con quién/cuándo/qué requiere:
- Auth (saber quién es "quién").
- Esquema de la tabla.
- UI para verla.
- Política de retención.

Es demasiado para demo. Pero **loggear en stdout en formato estructurado** es gratis:
```json
{ "event": "pole.updated", "poleId": 1, "changes": { "hasElectricity": { "from": false, "to": true } }, "ts": "2026-05-23T18:42:11Z" }
```

Eso queda en el log del server. Si en producción se quiere auditoría, ya tenemos los eventos para alimentar Loki/Grafana o exportar a una tabla.

### Sync con filtros: ejemplo concreto

Estado inicial:
- Filtro activo: "Solo con electricidad" (checked).
- Poste #1 (sin electricidad): NO se muestra en el mapa.
- Poste #2 (con electricidad): SÍ se muestra.

Usuario abre detalle de Poste #1, marca `hasElectricity = true`, guarda.

Después del PATCH:
- Re-evaluar el filtro: Poste #1 ahora cumple → aparece en el mapa.
- Si el filtro fuera "Solo SIN electricidad": Poste #1 dejaría de cumplir → desaparece del mapa.

El frontend mantiene la lista completa de postes en memoria; los filtros son funciones de filtrado puras sobre esa lista. Re-renderizar es instantáneo.
