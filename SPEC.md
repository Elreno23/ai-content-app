# SPEC.md — Especificación del sistema ai-content

> Documento de entrada del proyecto. Describe el sistema **tal como existe en el
> código hoy** (migraciones 0001-0007, commits hasta la reorganización documental).
> Etiquetas: **[EXISTE]** implementado y verificado · **[APROBADO-PENDIENTE]**
> decisión aprobada sin implementar · **[PROPUESTA]** requiere aprobación.
>
> Índice de documentación: `DATA_MODEL.md` (datos y estado del mundo) ·
> `RULES.md` (reglas del motor y decisiones pendientes OPEN-##) ·
> `backend/app/schemas/*.schema.json` (contratos LLM formales) ·
> `decisions/DECISIONS.md` (log de decisiones DEC-###) ·
> `decisions/EQUIVALENCE_TABLE.md` (identificadores) · `history/` (informes de
> bloques ejecutados) · `AGENTS.md` (reglas de trabajo del asistente).

---

## 1. Qué es el producto

Fábrica de contenido audiovisual basada en IA: el usuario crea una **serie**
estructurada (temporadas, capítulos, escenas, beats), la app desarrolla los
capítulos individualmente con un LLM local manteniendo continuidad mediante
datos estructurados, los valida y aprueba, y produce imágenes de los shots con
ComfyUI.

## 2. Arquitectura real [EXISTE]

```
HTTP: main.py — health "/" + 9 exception handlers (404/422/500/502/503/504)
        + middleware de correlación (cid por petición, X-Correlation-ID,
        DEC-041/043) + routers en app/routes/ (30 endpoints de negocio, DEC-043):
  series/seasons/chapters CRUD; characters/locations CRUD (409 por
  nombre duplicado, solo índice uq_characters_series_name);
  develop + approve-narrative (petición abierta durante el LLM:
  capítulo ~9 min con qwen-local en CPU); lecturas de estructura
  (scenes/beats + /chapters/{id}/structure anidado), events,
  snapshot y rolling-summary; shots (create/dispatch) y generations
  (poll mutante, approve/reject). Contratos In/Out en
  app/schemas/api_models.py (separados de los contratos LLM).
Services/narrative:
  ChapterService       develop_chapter() + approve_narrative() (transacciones atómicas)
  WorldStateService    propose_validate (P2/P3/P9) + freeze snapshot + resumen encadenado
  ContextBuilder       biblia + loglines + resumen rodante + último snapshot + fichas
  VisualService        puerta narrative_approved + prompt de imagen (LLM + fallback) + despacho
  GenerationService    poll /history → descarga outputs → estados → approve/reject humanos
Services/ai:
  OllamaProvider       generate_chapter_structure + generate_rolling_summary
                       + generate_image_prompt (qwen-local, think:false)
  ComfyUIBridge        submit_prompt → prompt_id; get_history; get_output
                       (WorkflowConfig: nodos de inyección, límite de tokens, seed)
Core/logging          observabilidad estructurada (JSON|texto por entorno):
                       log_op (start/finish/duración/error) en las 7 operaciones,
                       state_change, tx_commit/tx_rollback, validation_rejected,
                       correlación por contextvars; sin payloads ni datos sensibles
Repositories: 12 (series, season, chapter, scene, beat, shot, generation,
              character, location, relationship, event, world_state)
Models: Series → Season → Chapter → Scene → Beat → Shot → Generation
        + Character, Location, CharacterRelationship, Event(+event_characters),
        WorldStateSnapshot, RollingSummary
```

## 3. Modelo de datos [EXISTE]

13 tablas (`migraciones 0001-0007`, PostgreSQL, Alembic):

| Ámbito | Tablas |
|---|---|
| Estructura narrativa | `series`, `seasons`, `chapters` (dos ejes: `narrative_status`, `visual_status`), `scenes`, `beats` |
| Producción audiovisual | `shots` (por beat), `generations` (intentos por shot) |
| Estado del mundo | `characters`, `locations`, `relationships`, `events` (+`event_characters`), `world_state_snapshots`, `rolling_summaries` |

Detalles y garantías: `DATA_MODEL.md`.

## 4. Flujo funcional verificado [EXISTE]

```
develop_chapter(chapter_id):
  valida 'planned' → ContextBuilder → Ollama (una llamada, ~8-13 min)
  → ChapterStructure validada (4-6 escenas × 2-5 beats + events ≤12)
  → flush escenas/beats/eventos → narrative_status='narrative_complete'
  → commit (rollback total ante fallo)
approve_narrative(chapter_id):   [humano]
  freeze snapshot → resumen rodante encadenado → narrative_approved
create_shot(beat_id):            [requiere narrative_approved]
  → visual_status='visualizing'
dispatch_shot(shot_id):
  → prompt de imagen (LLM con fallback determinista, ≤77 tokens)
  → ComfyUI POST /prompt → Generation(queued, snapshot de workflow, seed)
poll_generation(generation_id):  [explícito, sin workers]
  → /history → descarga PNG a backend/generated/ → done
approve_generation(generation_id): [humano]
  → visual_complete cuando TODOS los shots del capítulo tienen un intento aprobado
```

Validado end-to-end con servicios y modelos reales (desarrollo narrativo contra
Ollama + render en ComfyUI): ver `history/M4_production_plan.md`.

## 5. Contratos LLM [EXISTE]

| Llamada | Contrato formal | Validador |
|---|---|---|
| Desarrollo de capítulo (1 llamada) | `backend/app/schemas/chapter.schema.json` (4-6 escenas × 2-5 beats, numeración consecutiva, events ≤12, `extra=forbid`) | `app/schemas/parsers/chapter_parser.py` |
| Resumen rodante | texto ≤2000 chars (sin `format` — Ollama solo acepta `json`/schema) | no-vacío + truncado |
| Prompt de imagen | inglés keyword-style, ≤77 tokens (límite CLIP del workflow) | no-vacío + truncado por comas |

## 6. Cobertura

| Capacidad | Estado |
|---|---|
| Estructura narrativa completa + repos + migraciones | [EXISTE] |
| Desarrollo de capítulo (LLM → escenas/beats/eventos, atómico) | [EXISTE] |
| Aprobación humana + snapshot + resumen rodante encadenado | [EXISTE] |
| Producción visual (shots, generations, poll, descarga, visual_complete) | [EXISTE] |
| Contratos LLM + validación estricta + errores tipados → HTTP | [EXISTE] |
| Suite de tests (124) + coherencia modelo↔migraciones | [EXISTE] |
| Observabilidad estructurada (log_op, estados, transacciones, correlación) | [EXISTE] |
| Config externalizada (pydantic-settings) + composition root (Depends) | [EXISTE] |
| Endpoints HTTP de negocio (CRUD + flujo narrativo + flujo visual) | [EXISTE] |
| `PlanningService` (outline de temporada, límite, versionado) | [APROBADO-PENDIENTE] |
| Reubicación de eventos a la aprobación (`event_proposals`) | [APROBADO-PENDIENTE] |
| Workers/polling en background (el poll de generación sigue siendo llamada explícita) | [APROBADO-PENDIENTE] |
| Consistencia visual de personajes (referencias de imagen/LoRA) | [PROPUESTA] — OPEN-04 |
| Pipeline de vídeo | [PROPUESTA] — OPEN-05 |
| Contexto visual por escena/beat (A+B: `Scene.location_id`, `Beat <-> Character`) | [EXISTE] |

## 7. Decisiones

Log único: `decisions/DECISIONS.md` (DEC-001..038 + nuevas). Pendientes:
OPEN-01..06 (ver `RULES.md`). Equivalencias de identificadores antiguos:
`decisions/EQUIVALENCE_TABLE.md`.
