> **Documento histórico** — nomenclatura antigua. Equivalencias en
> `decisions/EQUIVALENCE_TABLE.md`. El estado actual del proyecto está en
> `SPEC.md` y `decisions/DECISIONS.md`.

---

# Informe histórico: H3.2 (hito M2)

# H3.2_PLAN.md — Plan ejecutado: desarrollo narrativo (Scenes, Beats, ChapterService)

> Estado: **EJECUTADO Y VERIFICADO** (71/71 tests, migración `0003` aplicada).
> Decisiones aprobadas: máx. 6 escenas / 5 beats por escena; una llamada LLM por
> capítulo; aprobación a nivel de capítulo completo; revisión individual y
> regeneración parcial aplazadas; sin clase Unit of Work; ContextBuilder v1 sin
> snapshot/resumen rodante; sin endpoints HTTP.

## Alcance ejecutado

| Pieza | Contenido |
|---|---|
| `scenes` / `beats` | Tablas con FK CASCADE, numeración por padre (UNIQUE), CHECK `number>=1` |
| `chapters` dos ejes | `status` → `narrative_status` (planned/drafting/narrative_complete/narrative_approved) + `visual_status` (not_started/visualizing/visual_complete), CHECKs por eje, índice `ix_chapters_narrative_status` (P6 resuelto) |
| `CHAPTER_SCHEMA` | `schemas/parsers/chapter_parser.py`: Pydantic con `extra="forbid"`, límites 6/5, numeración consecutiva obligatoria (validadores de modelo) |
| Provider | `BaseAIProvider.generate_chapter_structure(prompt) -> ChapterStructure` (abstracto); `OllamaProvider` lo implementa con `qwen-local`, `think:false`, `num_ctx:8192`, `num_predict:4096` (respaldo experimental: 4/4 runs válidos); stub en `OpenIAProvider` |
| ContextBuilder v1 | `services/narrative/context_builder.py`: biblia + loglines de capítulos anteriores + logline del propio capítulo; solo lectura; huecos previstos para snapshot/resumen rodante (H3.3) |
| ChapterService | `services/narrative/chapter_service.py`: `develop_chapter` (valida planned → contexto → LLM → valida → persiste escenas/beats → `narrative_complete`, un commit con rollback) y `approve_narrative` (transición humana a `narrative_approved`, puerta de H3.4) |
| Migración `0003` | Autogenerada + revisada (CHECKs añadidos a mano — límite conocido de autogenerate), verificación offline `--sql`, aplicada a `simulation_db` |

## Correcciones aplicadas durante la ejecución (documentadas en ARCHITECTURE_DECISIONS §11)

1. **`passive_deletes="all"`** en las 4 colecciones padre: el UoW anulaba FKs de hijos
   residentes al borrar el padre (`NotNullViolationError` intermitente según orden
   interno del flush). Evidencia: experimentos `repro_cascade*.py` en temp.
2. `Scene.beats` añadido (faltaba el extremo del `back_populates`).
3. Tests H3.1 adaptados a los nuevos nombres de estado (`update_narrative_status`,
   `list_by_narrative_status`, `narrative_status`/`visual_status`).
4. `test_current_is_head` → `0003`.

## Pruebas

71/71 en verde: parser (7), repos Scene/Beat + cascada + CHECKs (6), ContextBuilder (1),
ChapterService con provider fake + atomicidad + aprobación (5), provider capítulo
(3), más la suite previa adaptada.

## Pendientes registrados

Re-apertura de capítulos (P6-b) · revisión/regeneración parcial (aplazadas por
decisión) · eventos `propose_validate` en el schema de capítulo (H3.3) ·
snapshot/resumen rodante (H3.3/P10) · `visual_need` (H3.4) · P5 default del límite
(H3.5) · endpoints (H3.6) · `MODEL_NAME` de `generate_script` sigue apuntando a
`gemma4:12b` (cambio manual del usuario; el modelo ya no está instalado en Ollama —
decisión del usuario pendiente).
