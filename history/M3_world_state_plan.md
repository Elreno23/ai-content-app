> **Documento histórico** — nomenclatura antigua. Equivalencias en
> `decisions/EQUIVALENCE_TABLE.md`. El estado actual del proyecto está en
> `SPEC.md` y `decisions/DECISIONS.md`.

---

# Informe histórico: H3.3 (hito M3)

# H3.3_PLAN.md — Plan ejecutado: estado del mundo

> Estado: **EJECUTADO Y VERIFICADO** (79/79 tests, migración `0005` aplicada).

## Alcance ejecutado
- `characters` / `locations` (UNIQUE funcional case-insensitive por serie), `relationships` (par ordenado a<b), `events` (append-only) + `event_characters`, `world_state_snapshots` (único por capítulo), `rolling_summaries` (único por temporada).
- `CHAPTER_SCHEMA` extendido con `events` (misma llamada LLM; máx. 12; P1 convención abierta, P2 nombres, P9 solo referencias).
- `WorldStateService`: `persist_events` (P3 rechazo parcial + informe en el retorno), `freeze_chapter_state` (P10 híbrido, sin llamada extra), `update_rolling_summary` (encadenado por temporada).
- `ContextBuilder` v2: resumen rodante disponible + último snapshot + fichas de personajes + ubicaciones existentes (reglas P9 en el prompt).
- `ChapterService`: `develop_chapter` persiste escenas/beats/eventos y reporta rechazos; `approve_narrative` = snapshot + resumen rodante + `narrative_approved` (una transacción).
- Provider: `generate_rolling_summary` (`format:text`, `num_predict:1024`).

## Decisiones
Ver `ARCHITECTURE_DECISIONS.md` §12 (12.1-12.8). Aplazado a H3.5: `chapters.event_proposals` con validación en aprobación.

## Pendientes
P4/P5 (H3.5) · P6-b · P7/P8 (H3.4) · endpoints (H3.6) · gating de temporadas (¿exigir anterior aprobada?).
