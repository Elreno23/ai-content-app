# ROADMAP.md — Pendientes confirmados y deuda técnica

> Única ubicación de los pendientes **confirmados** del proyecto. Cada entrada
> cita su fuente (regla, DEC o evidencia de ejecución). No lista capacidades
> sin decisión: las ideas no aprobadas viven marcadas [PROPUESTA] en `SPEC.md` §6
> y NO se planifican aquí.
>
> Etiquetas: **[APROBADO-PENDIENTE]** decisión aprobada, no implementado ·
> **[DEUDA TÉCNICA]** limitación conocida aceptada · **[PENDIENTE DE DECISIÓN]**
> conflicto o abierta sin resolver. Nomenclatura vigente en `decisions/EQUIVALENCE_TABLE.md`.

---

## 1. Fases aprobadas pendientes [APROBADO-PENDIENTE]

| # | Fase | Alcance | Fuente |
|---|---|---|---|
| 1 | **SPEC §8.2-D — Integración pulida** | Pulir posición del capítulo en el arco (gancho de escena final) en `build_next_chapter_context` / prompt de desarrollo; sin duplicar responsabilidades de `ContextBuilder` ni `ChapterService` | `SPEC.md` §8.2-D |
| 2 | **SPEC §8.2-F — Revisión e integración de la API** | Comprobar coherencia servicios↔schemas↔repositorios↔endpoints tras PL-A1/B1/D1/E1; orientar la API a los flujos del producto (operaciones que coordinen servicios internamente) | `SPEC.md` §8.2-F |
| 3 | **SPEC §8.3 — Worker de ComfyUI + polling automático** | Hoy `poll_generation` es llamada explícita (`POST /generations/{id}/poll`); automatizar el sondeo y el paso queued→rendering→done, con recuperación ante fallos | `SPEC.md` §8.3, `RULES.md` R4.9, `DEC-037/042` (`poll_interval_seconds` sin consumidor) |

## 2. Reglas aprobadas sin implementar [APROBADO-PENDIENTE]

| # | Regla | Qué falta | Fuente |
|---|---|---|---|
| 1 | **R1.2 — Límite de capítulos por temporada** | Check en `ChapterService.develop_next_chapter`: `max_chapters_per_season` de la serie (NULL → default 20, OPEN-02/DEC-045); rechazo controlado al alcanzarlo. La columna existe (CHECK de positividad en BD); el servicio no aplica el límite | `RULES.md` R1.2, `DATA_MODEL.md` §2.1, `DEC-015` (límite = regla de SERVICIO) |
| 2 | **R6.2 — Coherencia semántica con el estado del mundo** | La taxonomía de tipos está resuelta (convención abierta VERBO_OBJETO, DEC-025); queda validar coherencia semántica de propuestas contra el estado del mundo, sin enum cerrado | `RULES.md` R6.2, `DEC-025` |
| 3 | **R5.3 — Registro del contexto ensamblado** | Ni el prompt ni el contexto se registran ni persisten hoy (verificado en `chapter_service.py`: `log_op` solo registra ids/estados). Registrar el contexto exige mecanismo fuera de los logs (R4.10 prohíbe prompts en logs): persistencia acotada por capítulo, pendiente de diseño | `RULES.md` R5.3 vs R4.10 |

## 3. Decisiones abiertas [PENDIENTE DE DECISIÓN]

| # | Decisión | Bloquea | Fuente |
|---|---|---|---|
| 1 | **OPEN-03 — Re-apertura de capítulos** (`narrative_approved → drafting`) | Flujo de trabajo editorial | `RULES.md` §8, `DEC-017` (estado `drafting` reservado en el CHECK) |
| 2 | **OPEN-04 — Consistencia visual avanzada** (character sheet / IP-Adapter / LoRA) | Campos `visual_refs` sin mecanismo | `RULES.md` §8, `DATA_MODEL.md` §2.3 (nivel prompt ya implementado, DEC-034/040) |
| 3 | **OPEN-05 — Pipeline de vídeo** | Output tipo `video` en `Generation.outputs` | `RULES.md` R4.5, §8 |

## 4. Deuda técnica conocida [DEUDA TÉCNICA]

| # | Deuda | Evidencia |
|---|---|---|
| 1 | PNG huérfanos en `backend/generated/` al borrar filas de `generations` | `DEC-054` |
| 2 | `poll_interval_seconds` en Settings sin consumidor (llegará con el worker) | `DEC-042`, `config.py:52` |
| 3 | Logs crudos (`logger.error`) sin unificar a `log_op` en el provider | `DEC-041` (deuda menor declarada) |
| 4 | Política de reintento ante colisión de `next_number` no definida (hoy: 409 con mensaje de reintento, DEC-055; la política formal está por decidir) | Log de decisiones §10 (H3.1) |
| 5 | Guard `DELETE /chapters/{id}` con rama inalcanzable tras el `raise` (la rama `planned` ya no ocurre con el flujo atómico; la condición se conserva a prueba de futuro) | `DEC-055`, `routes/chapters.py:67-87` |
| 6 | Carpeta raíz `schemas/` vacía (residuo de la reorganización documental) | Inventario Fase 1 |

## 5. Cobertura sin pruebas (gaps detectados)

| Área | Gap |
|---|---|
| `reject_generation` → re-dispatch del mismo shot | Caso `rejected` → nuevo intento no probado (`test_h3_4_production.py`) |
| `approve_season_plan` edge cases | Arco inválido (422), temporada inexistente (404) sin tests específicos |
| R1.2, R6.2-semántica, R5.3, OPEN-03, worker | Sin tests por no estar implementados |

---

## Convenio de actualización

Al cerrar cada bloque de trabajo: mover la entrada resuelta a `history/` (informe
del hito) o marcarla [EXISTE] en `SPEC.md`/`RULES.md`, y borrarla de aquí.
Los pendientes solo entran en este documento si están **aprobados** o tienen
**evidencia verificada** de la limitación.
