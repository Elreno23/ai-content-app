# SPEC.md — Especificación del sistema ai-content

> Documento de entrada del proyecto. Describe el sistema **tal como existe en el
> código hoy** (migraciones 0001-0012; PL-A1/PL-B1/PL-E1/PL-F1 ejecutados) y
> mantiene el **plan de desarrollo vigente en §8**.
> Etiquetas: **[EXISTE]** implementado y verificado · **[APROBADO-PENDIENTE]**
> decisión aprobada sin implementar · **[PROPUESTA]** requiere aprobación.
>
> Índice de documentación: `DATA_MODEL.md` (datos y estado del mundo) ·
> `RULES.md` (reglas del motor y decisiones pendientes OPEN-##) ·
> `backend/app/schemas/*.schema.json` (contratos LLM formales) ·
> `decisions/DECISIONS.md` (log de decisiones DEC-###) ·
> `decisions/EQUIVALENCE_TABLE.md` (identificadores y mapa operación↔endpoint) ·
> `history/` (informes de bloques ejecutados) · `AGENTS.md` (reglas de trabajo
> del asistente).

---

## 1. Qué es el producto

Fábrica de contenido audiovisual basada en IA: el usuario crea una **serie**
estructurada (temporadas, capítulos, escenas, beats), la app desarrolla los
capítulos individualmente con un LLM local manteniendo continuidad mediante
datos estructurados, los valida y aprueba, y produce imágenes de los shots con
ComfyUI.

**Característica principal del producto (evolución aprobada, §8):** la
automatización — el LLM construye y planifica el contenido narrativo a partir
de una idea o brief del usuario, que no diseña manualmente series, personajes,
conflictos ni temporadas. Hoy [EXISTE] la creación de la estructura sigue
siendo manual (CRUD HTTP); la fase prioritaria del plan (§8.2) la automatiza.

## 2. Arquitectura real [EXISTE]

```
HTTP: main.py — health "/" + 9 exception handlers (404/422/500/502/503/504)
        + middleware de correlación (cid por petición, X-Correlation-ID,
        DEC-041/043) + routers en app/routes/ (41 endpoints de negocio,
        DEC-043/054/055):
  series (sin PATCH — inmutables, DEC-051); chapters sin creación manual
  (nacen por develop-next; sin reintento por chapter_id, DEC-055); DELETEs con
  protección 409 de integridad histórica (DEC-054);
  characters/locations CRUD (409 por
  nombre duplicado, solo índice uq_characters_series_name);
  develop + approve-narrative (petición abierta durante el LLM:
  capítulo ~9 min con qwen-local en CPU); lecturas de estructura
  (scenes/beats + /chapters/{id}/structure anidado), events,
  snapshot y rolling-summary; shots (create/dispatch) y generations
  (poll mutante, approve/reject). Contratos In/Out en
  app/schemas/api_models.py (separados de los contratos LLM).
Services/narrative:
  SeriesService        generate_proposal (LLM stateless, sin BD)
                       + approve_proposal (crea serie+bible+catálogo, 1 tx)
  SeasonService        generate_season_plan (arco stateless) + approve_season_plan
                       (persiste seasons.arc, 1 tx) — puerta del desarrollo
  ChapterService       develop_next_chapter(season_id) + approve_narrative()
                       (transacciones atómicas)
  WorldStateService    propose_validate (P2/P3/P9) + freeze snapshot + resumen encadenado
  ContextBuilder       arco + biblia + catálogo + resúmenes previos + resumen
                       rodante + último snapshot + fichas
  VisualService        puerta narrative_approved + prompt de imagen (LLM + fallback) + despacho
  GenerationService    poll /history → descarga outputs → estados → approve/reject humanos
Services/ai:
  OllamaProvider       generate_chapter_structure + generate_rolling_summary
                       + generate_image_prompt (qwen-local, think:false)
  ComfyUIBridge        submit_prompt → prompt_id; get_history; get_output
                       (WorkflowConfig: nodos de inyección, campo del prompt,
                       seed, límite de tokens — workflow Flux3 Klein sin
                       prompt negativo, DEC-057)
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

15 tablas (`migraciones 0001-0012`, PostgreSQL, Alembic):

| Ámbito | Tablas |
|---|---|
| Estructura narrativa | `series`, `seasons`, `chapters` (dos ejes: `narrative_status`, `visual_status`), `scenes`, `beats` (+`beat_characters` M:N) |
| Producción audiovisual | `shots` (por beat), `generations` (intentos por shot) |
| Estado del mundo | `characters`, `locations`, `relationships`, `events` (+`event_characters`), `world_state_snapshots`, `rolling_summaries` |

Detalles y garantías: `DATA_MODEL.md`.

## 4. Flujo funcional verificado [EXISTE]

```
develop_next_chapter(season_id):   [flujo ÚNICO atómico, DEC-055]
  temporada leída 1 vez (puerta de arco) → contexto del próximo capítulo
  (número = max+1, arco, fichas de personajes, límite, previos por resúmenes
  y resumen acumulado) → Ollama (una llamada, ~8-13 min)
  → ChapterStructure validada (4-6 escenas × 2-5 beats + events ≤12)
  → UNA transacción: crea capítulo (nace 'planned') → flush id
  → escenas/beats → valida propuestas de eventos → narrative_complete
  → commit (rollback total; fallo de LLM no deja filas ni consume número)
  → respuesta incluye las propuestas válidas (el frontend las retiene)
approve_narrative(chapter_id, {proposals?}):   [humano]
  revalida propuestas → crea eventos oficiales → freeze snapshot
  → resumen rodante encadenado → narrative_approved
create_shot(beat_id):            [requiere narrative_approved]
  → visual_status='visualizing'
dispatch_shot(shot_id):
  → prompt de imagen (LLM con fallback determinista; límite configurable,
    sin límite en Flux3 — prosa natural)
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
| Prompt de imagen | inglés en prosa natural (Flux3, DEC-057) | no-vacío + truncado opcional por comas (no-op sin límite) |

## 6. Cobertura

| Capacidad | Estado |
|---|---|
| Estructura narrativa completa + repos + migraciones | [EXISTE] |
| Desarrollo de capítulo (LLM → escenas/beats/eventos, atómico) | [EXISTE] |
| Aprobación humana + snapshot + resumen rodante encadenado | [EXISTE] |
| Producción visual (shots, generations, poll, descarga, visual_complete) | [EXISTE] |
| Contratos LLM + validación estricta + errores tipados → HTTP | [EXISTE] |
| Suite de tests (156, todas en verde) + coherencia modelo↔migraciones | [EXISTE] |
| Observabilidad estructurada (log_op, estados, transacciones, correlación + middleware HTTP) | [EXISTE] |
| Config externalizada (pydantic-settings) + composition root (Depends) | [EXISTE] |
| Endpoints HTTP de negocio (CRUD + flujo narrativo + flujo visual) | [EXISTE] |
| Definición de serie por LLM: propuesta stateless + aprobación creadora (PL-A1 rediseñado, DEC-049) | [EXISTE] |
| Planificación de temporada = arco (SeasonService, puerta del desarrollo) | [EXISTE] |
| Límite de capítulos por temporada (R1.2/DEC-058: default 20, check en develop-next) | [EXISTE] |
| Contexto del develop al prompt: arco, fichas, presupuesto, resumen acumulado (§8.2-D/DEC-060) y location/characters por escena/beat (DEC-061) | [EXISTE] |
| **Fase prioritaria restante (F revisión API — ver §8.2)** | **[APROBADO-PENDIENTE]** |
| Worker ComfyUI + polling automático (secuenciado tras §8.2; el poll sigue siendo llamada explícita) | [APROBADO-PENDIENTE] |
| Consistencia visual de personajes (referencias de imagen/LoRA) | [PROPUESTA] — OPEN-04 |
| Pipeline de vídeo | [PROPUESTA] — OPEN-05 |
| RAG (recuperación sobre contenido histórico) | [PROPUESTA] — sin decisión |
| Sistema multiagente | [PROPUESTA] — sin decisión |
| Contexto visual por escena/beat (A+B: `Scene.location_id`, `Beat <-> Character`) | [EXISTE] |

## 7. Decisiones

Log único: `decisions/DECISIONS.md` (DEC-001..057). Pendientes: OPEN-03, 04,
05 y 15 (ver `RULES.md` §8; OPEN-01/02 y 07..14 resueltas en DEC-045 sin
implementar todavía; OPEN-06 resuelta e implementada). Equivalencias de
identificadores antiguos y mapa operación↔endpoint:
`decisions/EQUIVALENCE_TABLE.md`.

## 8. Plan de desarrollo

Esta sección es la **ubicación única del plan vigente**: secuencia de fases y
estado. El detalle de lo ejecutado vive en `history/`, las decisiones en
`decisions/DECISIONS.md` y las reglas en `RULES.md` — aquí no se duplican.

### 8.1 Fases ejecutadas [EXISTE]

FIX-01..03 (bloques correctivos) · M1-M4 (estructura, narrativa, estado del
mundo, producción visual) · capa API REST (DEC-043: 30 endpoints entonces;
41 de negocio hoy) · observabilidad (DEC-041) · config externalizada
(DEC-042). Informes: `history/`.

### 8.2 Fase prioritaria: planificación narrativa automatizada [APROBADO-PENDIENTE]

**Principio funcional:** el sistema construye una serie a partir de una idea,
temática o brief inicial. El usuario no diseña manualmente la biblia, las
temporadas ni los capítulos: el LLM propone la estructura narrativa y el
backend valida contratos, reglas de negocio y referencias antes de persistir
en PostgreSQL (fuente de verdad). Restricciones vigentes: el LLM no toca la
BD; jerarquía Serie→Temporada→Capítulo→Escena→Beat→Shot se mantiene; se
reutilizan proveedores, servicios, repositorios y validación existentes; sin
componentes duplicados ni infraestructura nueva sin necesidad demostrada.

Secuencia interna A→B→D→E→F (la gestión de la planificación aprobada y la
adaptación del futuro, antes en C, forma parte de B; D y E dependen de A/B; F
cierra). Cada subfase se convertirá en hito M## cuando se apruebe su paquete
con alcance y pruebas (regla de nomenclatura: sin M5+ sin paquete aprobado).

**A. Definición de serie generada por LLM** — el LLM construye premisa,
universo, género, tono, personajes principales, conflicto central, dirección
narrativa y **desenlace global (definido desde el principio)**, y produce la
biblia narrativa estructurada. Contrato JSON nuevo con validaciones backend.
**Entrada: brief opcional; el sistema también genera ideas desde cero**
(DEC-045). **Las propuestas NO se persisten (DEC-049):** `POST /series/generate`
devuelve la propuesta validada al frontend, que la retiene; si el usuario la
aprueba, `POST /series/define` la revalida y crea la serie + biblia +
catálogo en una transacción. **Tras la aprobación/creación la identidad
narrativa queda congelada para toda la vida de la serie (DEC-048, R1.5,
DEC-051): la serie es completamente inmutable (sin PATCH — 405), bible
write-once, sin cambios de dirección/tono/universo/
conflicto — la historia
sigue evolucionando por el flujo, no reescribiendo las reglas.**
**Estado: [EXISTE] (PL-A1 rediseñado, DEC-049; biblia inmutable desde la
creación también para series manuales).**

**B. SeasonService (antes PlanningService) — planificación = arco
[EXISTE, DEC-053]**: la planificación de una temporada es EXCLUSIVAMENTE su
arco narrativo (`seasons.arc`: premise/climax/resolution, migración 0012).
**Propuesta stateless**: `POST /seasons/{sid}/plan/generate` devuelve el
arco al frontend sin persistir; `POST /seasons/{sid}/plan/approve` lo
revalida y lo persiste en una transacción. **Sin lista anticipada de
capítulos** — los títulos y números los decide el LLM en el desarrollo
dinámico (`ChapterService.develop_next_chapter`: flujo ÚNICO atómico que
crea el capítulo y lo desarrolla; el contexto incluye el arco). **Puerta del
desarrollo**: sin arco aprobado, rechaza (OPEN-09). Sin reintento por
chapter_id (DEC-055): un fallo del LLM no deja filas ni consume número. **Regeneración
(R1.6)**: el contexto incluye el contenido ya desarrollado; el arco vigente
solo se sustituye con aprobación humana; lo aprobado permanece intacto.
OPEN-15 (trazabilidad) disuelta por diseño.

**D. Integración con el desarrollo narrativo [EXISTE, DEC-060]** — `ContextBuilder` incorpora
la definición de serie y la planificación de la temporada al contexto;
`ChapterService` desarrolla cada capítulo respetando su posición en el arco;
la continuidad se mantiene con capítulos anteriores, snapshots y
resumen rodante; las reglas actuales de escenas/beats/estructura JSON se
conservan; sin duplicar responsabilidades de `ContextBuilder`,
`ChapterService` ni repositorios. **Implementado (DEC-060): el prompt de
desarrollo incluye arco de temporada, fichas de personajes, presupuesto
(límite/restantes), resumen acumulado y heurística de cierre; el snapshot
queda fuera del prompt por acotado (R5.4). Además pide `location` por escena
y `characters` por beat (DEC-061, completando DEC-040): el contexto visual de
los shots nace con datos del LLM y no vacío.**

**E. Gestión de propuestas de eventos** — **[EXISTE, DEC-052]**: sin tabla
de propuestas (reemplaza `event_proposals`); el desarrollo valida referencias
y devuelve las propuestas válidas al frontend (stateless); la aprobación
narrativa las revalida y materializa los eventos oficiales, y el snapshot y
resumen rodante se derivan de ellos. Rechazadas: log simple y descarte. El
desarrollo de capítulos es dinámico sin logline (migración 0011); PL-B1
añadió el arco de temporada al contexto.

**F. Revisión e integración de la API [APROBADO-PENDIENTE]** — revisar los contratos y endpoints
afectados por PL-A1, PL-B1, PL-D1 y PL-E1; comprobar coherencia entre
servicios, schemas, repositorios y API; orientar la API a los flujos
principales del producto y permitir que una operación coordine internamente
varios servicios cuando corresponda, de modo que el futuro frontend no
orqueste operaciones internas manualmente. Sin eliminaciones sin justificación.

### 8.3 Fases posteriores (secuenciadas tras §8.2) [APROBADO-PENDIENTE]

- Worker independiente de ComfyUI y automatización del polling (hoy
  `poll_generation` es llamada explícita, R4.9).
- Otras automatizaciones de producción.

### 8.4 Capacidades futuras [PROPUESTA — fuera de esta fase salvo dependencia demostrada]

RAG · generación de vídeo (OPEN-05) · consistencia visual avanzada con
referencias/LoRA (OPEN-04) · sistema multiagente.
