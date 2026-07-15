# US-14 — Dataset Bootstrap Pipeline (side-project)

**Como** equipo de desarrollo
**quiero** un pipeline semi-automático que descargue imágenes street-level de Chile y las pre-etiquete para entrenar YOLO
**para** no tener que etiquetar cientos de imágenes a mano y para que el modelo se especialice en postes chilenos.

**Relacionada**: US-04 (consumidora del modelo entrenado).
**Tipo**: side-project paralelo, no bloquea el desarrollo del backend.

## Descripción (pincelazo)

El backend de la demo necesita un modelo YOLO fine-tuned para la clase `pole`. Para entrenarlo necesitamos un dataset etiquetado. Etiquetar a mano cientos de imágenes es caro en tiempo. Este side-project automatiza la mayor parte.

### Estrategia en 3 fases

**Fase 1 — Arranque rápido (medio día)**
- Bajar dataset prelabeled de **Roboflow Universe** ("utility pole", "street light") o de **Open Images Dataset** (clases "Lamp", "Street light").
- Entrenar YOLOv8n en Google Colab gratis (~30-60 min).
- Modelo "v0" disponible para US-04. No perfecto, pero funcional.

**Fase 2 — Especialización chilena (3-5 días)**
- Pipeline que descarga imágenes street-level de Chile usando **Mapillary API** (gratis, cobertura razonable en Santiago, Valparaíso, Concepción).
- El modelo "v0" pre-etiqueta cada imagen.
- Vos revisás solo los casos dudosos (los de confianza media); confirmás o corregís.
- Re-entrenás con el dataset ampliado → modelo "v1" especializado en Chile.

**Fase 3 — Active learning continuo (ongoing)**
- Cuando aparezcan postes mal detectados en videos reales, se agregan al dataset.
- Re-entrenar cada N nuevas imágenes corrige el modelo iterativamente.
- Cubre la variedad de materiales (hormigón, madera, metal) y zonas geográficas.

### Diagrama

```mermaid
flowchart LR
    A[Mapillary API<br/>bbox de Chile] --> B[Descarga<br/>~500 imagenes]
    B --> C[Modelo v0<br/>pre-entrenado]
    C --> D[Pre-etiqueta<br/>candidatos]
    D --> E{Confianza}
    E -->|alta| F[Auto-aceptar]
    E -->|media| G[Revision<br/>humana]
    E -->|baja| H[Descartar]
    F --> I[Dataset<br/>etiquetado]
    G --> I
    I --> J[Fine-tune en<br/>Colab gratis]
    J --> K[Modelo v1+]
    K -.->|videos reales con fallos| D
```

## Componentes del side-project

| Componente | Tecnología | Notas |
|------------|------------|-------|
| Descarga de imágenes | Mapillary API (Python) | Gratis con API key, cuota razonable. |
| Pre-etiquetado | YOLOv8 + script Python | Usa el modelo actual para sugerir bboxes. |
| Revisión humana | LabelImg o Roboflow Annotate | Roboflow tiene UI web, gratis hasta cierto volumen. |
| Entrenamiento | Google Colab gratis | GPU T4 disponible sin pagar. |
| Versionado del dataset | DVC o solo carpetas + Git | Para demo, carpetas simples. |
| Output | `models/poles.pt` | Se commitea al repo del backend para que US-04 lo consuma. |

## Criterios de aceptación (alto nivel)

- [ ] Existe un repo separado `pole-mapper-dataset` con el pipeline.
- [ ] Un script descarga N imágenes de Mapillary dado un bbox geográfico.
- [ ] Un script aplica el modelo actual y emite candidatos en formato YOLO.
- [ ] Existe un proceso documentado de revisión (qué herramienta, cómo exportar).
- [ ] Existe un notebook de Colab que toma el dataset etiquetado y entrena YOLOv8n.
- [ ] El modelo resultante (`poles.pt`) se publica en el repo del backend.
- [ ] mAP@0.5 del modelo v1 ≥ 0.65 en validación (umbral mínimo para considerarlo útil).

## TODO / preguntas abiertas

- ¿Repo separado o subcarpeta del backend? Hipótesis: separado, para no contaminar el repo principal con datos grandes.
- ¿Almacenamiento del dataset crudo (imágenes sin etiquetar)? Google Drive personal o bucket gratis.
- ¿Política de licencia / uso de imágenes Mapillary? Verificar términos para uso interno de empresa.
- ¿Cómo medimos calidad del modelo? mAP es estándar; ¿definimos también métricas custom (ej.: "no perder más del 10% de postes a 50m")?
- ¿Cuántas imágenes apuntamos para Fase 2? Hipótesis: 500-1000 etiquetadas.
- ¿Mapillary tiene cobertura suficiente fuera de las capitales? Si no, plan B: capturar nosotros con drone o cámara en la calle.
- ¿Necesitamos diferenciar tipos de poste (hormigón vs madera vs metal) o todos son clase única `pole`? Hipótesis: clase única para v1, sub-clases en futuro si hace falta.
- ¿Active learning automático (modelo elige qué imágenes revisar) o manual? Para demo: manual.

## Prioridad

**Baja para el setup inicial** del backend. **Alta** cuando el backend ya funcione end-to-end y necesitemos mejorar la calidad de detección con datos chilenos reales.

El backend puede arrancar y probarse con el modelo de Fase 1 (Roboflow/Open Images). La Fase 2+ se trabaja cuando el flujo end-to-end ya está validado.
