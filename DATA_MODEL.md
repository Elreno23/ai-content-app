# DATA_MODEL.md — Modelo de datos y estado del mundo

> Describe las 15 tablas reales (migraciones 0001-0012) y las reglas del estado
> narrativo. Fuente de verdad del esquema: `Base.metadata` + migraciones Alembic;
> la coherencia entre ambos está vigilada por `tests/test_migration_coherence.py`.

---

## 1. PostgreSQL como fuente de verdad [EXISTE]

- El LLM nunca lee ni escribe la base de datos: el contexto lo construye
  `ContextBuilder` y toda mutación pasa por servicios y repositorios.
- **Las propuestas del LLM no se persisten** (DEC-049/050): ni las de series
  ni las de planificaciones de temporada — el frontend las retiene y solo lo
  aprobado entra en la BD (creación de serie + biblia + catálogo, o plan de
  temporada con su arco, en una transacción). El plan aprobado de una
  temporada es su arco en `seasons.arc` (DEC-053); OPEN-15 disuelta por
  diseño.
- Los repositorios hacen `flush` sin commit; el commit es del servicio
  (una sesión = una transacción de negocio, rollback total ante fallo).
- DEC-052: las propuestas de eventos se validan en develop (sin persistir)
  y los eventos oficiales se materializan solo al aprobar la narrativa; el
  snapshot y el resumen rodante se derivan de esos eventos.
- La validación backend (`propose_validate`) es la única puerta de entrada al
  estado del mundo.

## 2. Tablas reales (migraciones 0001-0012) [EXISTE]

### 2.1 Estructura narrativa
- **`series`**: biblia (JSONB, **write-once** — DEC-048/R1.5: se fija al crear
  la serie, manualmente o vía propuesta aprobada, y no se edita),
  `max_chapters_per_season` nullable — null significa límite por defecto 20
  (DEC-045; la aplicación del límite llega con PL-B1). **La serie es
  completamente inmutable tras su creación** (DEC-051): name/bible/
  max_chapters sin operación de actualización (sin PATCH).
- **`seasons`**: numeración única por serie; FK CASCADE; `arc` JSONB
  nullable (PL-B1/DEC-053: arco aprobado {premise, climax, resolution};
  NULL = sin plan, puerta del desarrollo).
- **`chapters`**: numeración única por temporada; `summary`
  (persistida en develop — DEC-021; sin logline desde DEC-052); **dos ejes de estado** con CHECK:
  `narrative_status IN (planned, drafting, narrative_complete,
  narrative_approved)` e `visual_status IN (not_started, visualizing,
  visual_complete)`; índice sobre el eje narrativo.
- **`scenes`**: numeración por capítulo; `summary`; `location_id` FK nullable a
  `locations` (ON DELETE SET NULL) — resuelta en DEC-040.
- **`beats`**: numeración por escena; `content` NOT NULL; enlaces N:M con
  personajes vía `beat_characters` (migración 0008, DEC-040).

### 2.2 Producción audiovisual
- **`shots`**: por beat (UNIQUE(beat_id, number)); `description`; `prompt_text`
  nullable hasta el despacho.
- **`generations`**: intentos por shot (UNIQUE(shot_id, attempt_number), nunca
  se sobrescriben); `status` con CHECK (queued/rendering/done/failed/rejected/
  approved); `prompt_text` + `workflow_snapshot` + `params` (incluye seed —
  reproducibilidad); `prompt_id` = identificador de **ejecución** de ComfyUI
  (no confundir con el seed); `outputs` JSONB (rutas en `backend/generated/`,
  gitignored); `error_detail`, `finished_at`.

### 2.3 Estado del mundo
- **`characters`** / **`locations`**: UNIQUE funcional case-insensitive
  `(series_id, lower(name))`; `appearance_prompt`/`visual_prompt`
  (`visual_refs` JSONB preparado, mecanismo no implementado — OPEN-04).
- **`relationships`**: par ordenado (`CHECK character_a_id < character_b_id`),
  única por serie.
- **`events`**: append-only (sin update/delete en el servicio); `type` con
  convención abierta VERBO_OBJETO; FK opcional a `locations`; enlaces
  N:M con personajes vía `event_characters`.
- **`world_state_snapshots`**: único por capítulo, payload JSONB congelado.
- **`rolling_summaries`**: único por temporada, encadenado (§4).

## 3. `propose_validate` [EXISTE]

El LLM **propone** acontecimientos estructurados (dentro de la respuesta del
capítulo — `chapter.schema.json` + `actions.schema.json`); el backend valida
antes de materializar: resolución de nombres → FK (P2), rechazo parcial con
log simple y descarte (P3), sin creación de entidades por el LLM (P9), formato
de la convención VERBO_OBJETO y deduplicación de eventos idénticos, más
warnings de coherencia evento↔capítulo (R6.2/DEC-062). Contrato formal:
`backend/app/schemas/actions.schema.json`.

## 4. Los tres artefactos de estado [EXISTE]

1. **Acontecimientos** (`events`): *qué ha sucedido*. Append-only, auditables,
   trazables al capítulo y a la llamada LLM. **Las propuestas se VALIDAN en
   develop sin persistirse** (stateless, DEC-052: las retiene el frontend) y
   los eventos oficiales se **materializan SOLO al aprobar**
   (`approve_narrative`); las inválidas se descartan con un log simple, sin
   fila.
2. **WorldStateSnapshot**: *cómo está el mundo*. Se congela **al aprobar** el
   capítulo (`approve_narrative`): mecánico derivado de los eventos del
   capítulo (personajes presentes, ubicaciones usadas, lista de eventos) +
   ancla narrativa (`chapter.summary`). Híbrido sin llamada LLM extra (DEC-029).
3. **Resumen rodante** (`rolling_summaries`): *qué debe recordar el LLM*,
   **por temporada y encadenado**: el primer capítulo aprobado de la
   temporada N parte del resumen final de la N-1; los siguientes, del
   acumulado propio. Generado por LLM al aprobar (DEC-029/033).

El `ContextBuilder` entrega al LLM: resumen rodante disponible + último
snapshot de la serie + fichas de personajes + loglines previas + biblia.

## 5. Datos históricos [APROBADO Y EJECUTADO]

La tabla `narrative` (pipeline antiguo) fue dropeada por la migración `0004`.
Los 20 episodios que contenía fueron **eliminados definitivamente** por
decisión del usuario (DEC-039): la tabla no se restauró, esos datos no se
integraron en el modelo actual y su backup temporal fue borrado. No existe
copia de esos datos.

## 6. Garantías transversales [EXISTE]

1. PostgreSQL es la única fuente de verdad del estado.
2. El estado del mundo solo entra validada (`propose_validate`, rechazo parcial
   con informe).
3. Los acontecimientos son inmutables (append-only).
4. Los snapshots son congelados por capítulo aprobado.
5. El contexto del LLM es ensamblado por código, registrado y acotado.
6. Todo cambio de estado es trazable a un capítulo y a una llamada LLM.
7. Un shot queda resuelto con exactamente una generación `approved`; los
   intentos nunca se sobrescriben.
