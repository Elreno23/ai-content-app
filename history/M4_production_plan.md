> **Documento histórico** — nomenclatura antigua. Equivalencias en
> `decisions/EQUIVALENCE_TABLE.md`. El estado actual del proyecto está en
> `SPEC.md` y `decisions/DECISIONS.md`.

---

# Informe histórico: H3.4 (hito M4)

# H3.4_PLAN.md — Plan ejecutado: producción audiovisual

> Estado: **EJECUTADO Y VERIFICADO** (99/99 tests, migración `0007` aplicada).

## Alcance ejecutado
- `shots` (por beat, UNIQUE(beat_id, number)) y `generations` (intentos con
  UNIQUE(shot_id, attempt_number), CHECK de estados, snapshot de workflow,
  prompt_id de ejecución, params con seed, outputs JSONB).
- `ComfyUIBridge` desacoplado: `WorkflowConfig` (nodos de inyección, límite de
  tokens, seed_node), `GenerationSubmission`, `get_history`, `get_output`;
  negative/seed de primera clase.
- `VisualService`: gate `narrative_approved`, `create_shot` (visualizing),
  `dispatch_shot` (prompt LLM con fallback determinista — decisión 13.1,
  truncado al límite CLIP; seed aleatoria registrada).
- `GenerationService`: `poll_generation` (history → descarga a
  `backend/generated/` → done/failed), `approve_generation`/`reject_generation`
  (humanos), `visual_complete` cuando todos los shots del capítulo tienen un
  intento aprobado.
- Provider: `generate_image_prompt(beat, contexto, token_limit)`.
- Test nuevo de coherencia modelo↔migraciones (lección del drift 0006).

## Pendientes
Workers/polling en background (H3.6) · P7 niveles con imagen de referencia
(bloque post-H3.4 con decisión propia) · P8 vídeo · endpoints (H3.6) ·
config externalizada (P1).
