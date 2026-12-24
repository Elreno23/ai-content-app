# EQUIVALENCE_TABLE.md — Mapa de identificadores

> Trazabilidad de la reorganización documental: identificadores antiguos → nuevos.
> Los documentos de `history/` conservan la nomenclatura original con nota de cabecera.

## Documentos

| Antiguo | Nuevo |
|---|---|
| SYSTEM_SPEC.md | SPEC.md (reescrito) |
| STATE_MODEL.md | DATA_MODEL.md (fusionado) |
| ENGINE_RULES.md | RULES.md |
| ACTIONS_SCHEMA.json | backend/app/schemas/actions.schema.json |
| CHAPTER_SCHEMA.json | backend/app/schemas/chapter.schema.json |
| docs/ARCHITECTURE_DECISIONS.md | decisions/DECISIONS.md |
| docs/P0.1_LLM_ERROR_CONTRACT.md | history/FIX-01_llm_error_contract.md |
| docs/P0.2_COMFYUI_INTEGRATION.md | history/FIX-02_comfyui_integration.md |
| docs/P0.3_ALEMBIC_CREDENTIALS.md | history/FIX-03_alembic_credentials.md |
| docs/H3.1_PLAN.md | history/M1_structure_plan.md |
| docs/H3.2_PLAN.md | history/M2_narrative_plan.md |
| docs/H3.3_PLAN.md | history/M3_world_state_plan.md |
| docs/H3.4_PLAN.md | history/M4_production_plan.md |

## Bloques correctivos

| Antiguo | Nuevo |
|---|---|
| P0.1 | FIX-01 |
| P0.2 | FIX-02 |
| P0.3 | FIX-03 |

## Hitos de implementación

| Antiguo | Nuevo |
|---|---|
| H3.1 | M1 |
| H3.2 | M2 |
| H3.3 | M3 |
| H3.4 | M4 |

Los siguientes identificadores de hito (M5 en adelante) se asignarán únicamente
cuando exista un paquete de trabajo aprobado.

## Hallazgos de auditoría (viven solo en history/FIX-02)

| Antiguo | Nuevo |
|---|---|
| H1 (protocolo incorrecto) | FIND-1 |
| H2 (inyección en nodo negativo) | FIND-2 |
| H3 (contrato de errores del bridge) | FIND-3 |

## Decisiones del log (38: orden del documento)

| Antiguo (§) | DEC | Tema | Estado |
|---|---|---|---|
| 1.1 | DEC-001 | Tres planos separados | Aprobada |
| 1.2 | DEC-002 | Servicios independientes de FastAPI | Aprobada |
| 1.3 | DEC-003 | El LLM no accede a la BD | Aprobada |
| 2.1 | DEC-004 | Jerarquía con contención | Aprobada |
| 2.2 | DEC-005 | Planificación = capítulos reales | Aprobada |
| 2.3 | DEC-006 | Tabla `narrative` como histórico | **SUPERSEDED** (ver DEC-039, migración 0004) |
| 2.4 | DEC-007 | PKs SERIAL | Implícita |
| 3.1 | DEC-008 | relationship() + back_populates | Aprobada |
| 3.2 | DEC-009 | lazy="selectin" | Aprobada |
| 3.3 | DEC-010 | passive_deletes True→"all" | Implícita → elevada (DEC-019) |
| 3.4 | DEC-011 | Sin ORM-cascade | Aprobada |
| 4.1 | DEC-012 | Repositorios | Aprobada |
| 4.2 | DEC-013 | Interfaces abstractas | Aprobada |
| 5.1 | DEC-014 | Commit en el servicio | Aprobada |
| 7.1 | DEC-015 | Filosofía de restricciones | Aprobada |
| 7.2 | DEC-016 | CHECK de status aplazado | Aprobada |
| 11.1 | DEC-017 | Dos ejes de estado (resuelve P6) | Aprobada |
| 11.2 | DEC-018 | Sin clase Unit of Work | Aprobada |
| 11.3 | DEC-019 | passive_deletes="all" | Aprobada |
| 11.4 | DEC-020 | generate_chapter_structure | Aprobada |
| 11.5 | DEC-021 | Límites de capítulo (6/5) | Aprobada |
| 11.6 | DEC-022 | Canal HTTP único | Aprobada |
| 11.7 | DEC-023 | Eliminación del pipeline histórico | Aprobada |
| 11.8 | DEC-024 | Lección metadata vacía | Implícita |
| 12.1 | DEC-025 | P1 taxonomía abierta | Aprobada |
| 12.2 | DEC-026 | P2 nombres→FK | Aprobada |
| 12.3 | DEC-027 | P3 rechazo parcial | Aprobada |
| 12.4 | DEC-028 | P9 sin altas por LLM | Aprobada |
| 12.5 | DEC-029 | P10 snapshot híbrido | Aprobada |
| 12.6 | DEC-030 | Eventos en la llamada del capítulo | Aprobada |
| 12.7 | DEC-031 | Eventos en develop | Aprobada |
| 12.8 | DEC-032 | Hallazgos H3.3 | Implícita |
| 12.9 | DEC-033 | Eventos en develop hasta H3.5 | Aprobada |
| 13.1 | DEC-034 | Prompt de imagen: LLM + fallback | Aprobada |
| 14.1 | DEC-035 | Desacoplamiento de SD1.5 | Aprobada |
| 14.2 | DEC-036 | Prompt LLM con fallback | Aprobada |
| 14.3 | DEC-037 | Estados de Generation y visual_status | Aprobada |
| 14.4 | DEC-038 | Coherencia modelo↔migraciones | Implícita |

El siguiente identificador disponible es **DEC-063** (log vigente:
DEC-001..062).

## Decisiones pendientes

| Antiguo | Nuevo | Tema | Estado |
|---|---|---|---|
| ~~P4~~ | ~~OPEN-01~~ | Versionado de planificaciones | **RESUELTA (DEC-049/050): sin versionado de propuestas** |
| ~~P5~~ | ~~OPEN-02~~ | Límite por defecto de capítulos (20) | **IMPLEMENTADO (DEC-058: check en develop-next, default 20)** |
| P6-b | OPEN-03 | Re-apertura de capítulos aprobados | Pendiente |
| P7 | OPEN-04 | Consistencia visual (niveles con imagen de referencia) | Pendiente |
| P8 | OPEN-05 | Pipeline de vídeo | Pendiente |
| visual_context (A+B) | ~~OPEN-06~~ | Construcción del contexto visual | **-> DEC-040 (implementada)** |

## Operaciones ↔ endpoints HTTP (DEC-043, implementado)

| Operación (servicio/repositorio) | Endpoint(s) |
|---|---|
| SeriesRepository (sin update — inmutables, DEC-051) | `POST/GET /series`, `GET/DELETE /series/{id}` |
| SeasonRepository CRUD (+ next_number) | `POST/GET /series/{sid}/seasons`, `GET/DELETE /seasons/{id}` |
| ChapterRepository CRUD (+ next_number) | `POST/GET /seasons/{sid}/chapters`, `GET/DELETE /chapters/{id}` |
| Character/LocationRepository CRUD | `POST/GET /series/{sid}/characters|locations`, `GET/DELETE /characters|locations/{id}` (409 solo characters) |
| ChapterService.develop_chapter | `POST /chapters/{id}/develop` |
| ChapterService.approve_narrative | `POST /chapters/{id}/approve-narrative` |
| Scene/Beat lectura (estructura LLM) | `GET /chapters/{id}/structure`, `GET /scenes/{id}`, `GET /scenes/{id}/beats`, `GET /scenes/{id}/full`, `GET /beats/{id}` |
| EventRepository.list_by_chapter | `GET /chapters/{id}/events` |
| WorldStateRepository.get_snapshot | `GET /chapters/{id}/snapshot` |
| WorldStateRepository.get_rolling_summary | `GET /chapters/{id}/rolling-summary` |
| VisualService.create_shot | `POST /beats/{id}/shots` |
| ShotRepository lectura | `GET /beats/{id}/shots`, `GET /shots/{id}` |
| VisualService.dispatch_shot | `POST /shots/{id}/dispatch` |
| GenerationRepository lectura | `GET /shots/{id}/generations`, `GET /generations/{id}` |
| GenerationService.poll_generation | `POST /generations/{id}/poll` (mutante) |
| GenerationService.approve/reject | `POST /generations/{id}/approve`, `POST /generations/{id}/reject` |

Errores: 404 = recurso inexistente (`NotFoundError`), 422 = puerta de estado
(`NarrativeStateError`) o validación de body, 409 = nombre de personaje
duplicado en la serie (`uq_characters_series_name`), 500/502/503/504 = fallos
internos/LLM/ComfyUI según handlers previos.

## Definición de serie (PL-A1, DEC-046)

| Operación | Endpoint |
|---|---|
| SeriesService.generate_definition (serie nueva, desde cero) | `POST /series/generate` |
| SeriesService.generate_definition (nueva versión) | `POST /series/{sid}/definitions/generate` |
| SeriesService.approve_definition | `POST /series/{sid}/definitions/{vid}/approve` |
| SeriesService.list_definitions | `GET /series/{sid}/definitions` |
| SeriesService.get_definition | `GET /series/{sid}/definitions/{vid}` |
| PATCH manual de bible | `PATCH /series/{id}` (bible != null → versión manual) |

## Definición de serie (PL-A1 rediseñado, DEC-049 — sustituye el bloque PL-A1 anterior)

| Operación | Endpoint |
|---|---|
| SeriesService.generate_proposal (stateless, sin BD) | `POST /series/generate` |
| SeriesService.approve_proposal (crea serie+bible+catálogo, 1 tx) | `POST /series/define` (201) |
| Biblia write-once | `PATCH /series/{id}` con bible → 422 |

Los 5 endpoints versionados de PL-A1 original desaparecen (`/definitions`,
`/definitions/{vid}/approve`, etc.). DEC-047 (índice parcial) queda obsoleta
con la migración 0010 (DROP TABLE series_definitions).

## Fases PL (DEC-050)

| Antiguo | Nuevo |
|---|---|
| PL-C1 (versionado de planificaciones, fase independiente) | **Integrado en PL-B1** (gestión de planes aprobados + adaptación del futuro; sin versionado de propuestas) |
| Secuencia PL A→B→C→D→E→F | A→B→D→E→F |

DEC-055: flujo ÚNICO — `ChapterService.develop_next_chapter(season_id)`
(elimina `develop_chapter(chapter_id)` y `POST /chapters/{id}/develop`;
`build_next_chapter_context(season)` sustituye a `build_chapter_context`;
`ConflictError` → 409 por carrera de numeración).

DEC-054: fuera `POST /seasons/{sid}/chapters` (capítulos nacen por
develop-next), `GET /scenes/{id}/full` (duplicado de structure), delete de
catálogo (409) y `Character/LocationRepository.delete`; DELETE de
capítulos/temporadas/series con 409 si hay contenido desarrollado.
`POST /chapters/{id}/develop` = reintento de `planned` residuales.

PL-B1/DEC-053: `PlanningService` → **`SeasonService`**; planificación = solo
el arco (`seasons.arc`, migración 0012); sin capítulos `planned`
anticipados; desarrollo dinámico con `develop_next_chapter` (crea+desarrolla);
puerta: sin arco, develop → 422. OPEN-15 disuelta por diseño.

DEC-052: `WorldStateService.persist_events` dividido en `validate_proposals`
(devuelve válidas, sin persistir) + `materialize_events` (solo en approve).
`EventRejection`/`EventsPersistenceResult` eliminados; PL-E1/event_proposals
sustituidos por flujo stateless; `chapters.logline` eliminado (migración 0011).

Con DEC-049/050 las definiciones de serie y las planificaciones de temporada
no versionan propuestas: propuesta stateless en el frontend, persistencia
solo de lo aprobado. Trazabilidad plan→capítulo: OPEN-15 (pendiente, se
decide en PL-B1).
