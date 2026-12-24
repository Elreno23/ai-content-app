# ENGINE_RULES.md — Reglas del motor narrativo y de producción

> Documento consolidado de la arquitectura del motor.
> Etiquetas: **[EXISTE]** implementado y verificado · **[OBJETIVO]** decisión aprobada,
> no implementado · **[PENDIENTE]** decisión abierta.
>
> Los hitos H3.1-H3.4 se ejecutaron como M1-M4 (informes en `history/`): las reglas
> marcadas [EXISTE] describen el código vigente; las [OBJETIVO] siguen siendo el
> objetivo vigente hasta que el código las implemente (plan en SPEC.md §8).

---

## 1. Regla: planificación antes que desarrollo

**[OBJETIVO]** La planificación global de la temporada (resumen de sus capítulos) se
realiza antes del desarrollo individual de los capítulos.

R1.1 — La planificación de temporada es **exclusivamente su arco narrativo**
(DEC-053): premise/climax/resolution en `seasons.arc`. NO hay lista anticipada
de capítulos: los títulos y números los decide el LLM en el desarrollo
dinámico de cada capítulo (ChapterService.develop_next_chapter). Los capítulos
nacen por desarrollo dinámico: **no existe creación manual de capítulos**
(DEC-054/055).

R1.2 — [EXISTE, DEC-058] El límite de capítulos por temporada es **configurable
por serie**: valor por defecto 20 cuando `max_chapters_per_season` es null
(DEC-045). Se aplica en `ChapterService.develop_next_chapter` ANTES de llamar
al LLM: `next_number` > límite → `NarrativeStateError` (422) con mensaje que
sugiere crear una temporada nueva (la serie es inmutable, DEC-051, así que el
valor por serie no se puede ampliar después). Registrado en logs vía
`op.add(chapter_limit=...)`.

R1.3 — Las definiciones de serie y las planificaciones de temporada **NO se
versionan ni persisten como propuestas** (DEC-049/050/053): propuesta
stateless, solo se persiste lo aprobado (serie nace con biblia; temporada
con `seasons.arc`). La trazabilidad plan→capítulo queda **disuelta por
diseño** (OPEN-15): sin listas anticipadas no hay procedencia que trazar.

R1.4 — Los capítulos **ya desarrollados no se modifican automáticamente** cuando cambia
una planificación. Un cambio de planificación afecta solo a capítulos en estado
`planned` (y posteriores). Si el usuario quiere realinear un capítulo desarrollado con
la nueva planificación, es una acción explícita suya, nunca un efecto colateral.

R1.6 — [EXISTE] **Regeneración del arco aprobado (DEC-050/053)**: el LLM
recibe como contexto el contenido ya desarrollado y aprobado; la nueva
propuesta se adapta y respeta la continuidad; lo aprobado permanece intacto
(no hay "futuro planificado" que reorganizar: la planificación es solo el
arco); el arco vigente se sustituye únicamente con aprobación humana
(`approve_season_plan`). Puerta de desarrollo [EXISTE]: sin arco aprobado,
develop rechaza con 422 (OPEN-09).

- Por qué: el trabajo narrativo ya desarrollado (y sus generaciones asociadas) es
  patrimonio persistido; una re-planificación no puede invalidarlo silenciosamente.
- Si se violara: borrados o reescrituras encubiertas de contenido aprobado, y
  trazabilidad rota entre lo planificado y lo producido.

## 1bis. Regla: inmutabilidad de la identidad narrativa (nueva, DEC-048)

R1.5 — Una vez creada la serie (vía propuesta aprobada o manualmente), es
**completamente inmutable**: no se puede modificar `name`, `bible` ni
`max_chapters_per_season` (DEC-051); **NO existe operación de actualización
de series** (PATCH → 405) [EXISTE]. El **catálogo de personajes y ubicaciones
tampoco admite borrado físico** (DEC-054): sus DELETE responden 409 porque
sus entidades pueden estar enlazadas a contenido aprobado cuyas relaciones
históricas deben conservarse [EXISTE]. La HISTORIA sigue evolucionando por
el flujo (eventos, personajes, relaciones, ubicaciones, capítulos nuevos) —
lo congelado son las reglas narrativas que dan coherencia, no su desarrollo.

R1.7 — **Protección de borrados destructivos (DEC-054/055)** [EXISTE]: los
DELETE de capítulos/temporadas/series responden 409 si existe contenido
desarrollado o aprobado (escenas, beats, generaciones, snapshots) que la
cascada destruiría. Con el flujo atómico (DEC-055) no persisten capítulos
`planned` residuales: un fallo del LLM no deja filas ni consume número, y el
reintento es volver a llamar al endpoint único `/develop-next`.

## 2. Regla: ciclo de vida del capítulo con finalización separada

**[OBJETIVO]** Decisión aprobada: `separate`. El capítulo tiene **dos ciclos de
finalización independientes**:

1. **Finalización narrativa**: el capítulo tiene sus escenas y beats completos y sus
   acontecimientos validados. Es la condición para congelar el snapshot del mundo y
   actualizar el resumen rodante (ver `STATE_MODEL.md`).
2. **Finalización audiovisual**: los shots del capítulo tienen una generación aprobada.
   Es independiente de la narrativa: un capítulo puede estar narrativamente terminado y
   sin render, o tener renders en curso sin haberse cerrado narrativamente.

R2.1 — **La generación de imágenes no determina el estado narrativo del capítulo.**
Ni a la inversa: fallar un render no "des-cierra" la narrativa; cerrar la narrativa no
obliga a renderizar.

R2.2 — Estados aprobados (P6 resuelto en H3.2, dos ejes independientes):

```
Eje narrativo:    planned → drafting → narrative_complete → narrative_approved
Eje visual:       not_started → visualizing → visual_complete
```

La puerta de la planificación visual es `narrative_approved` (aprobación humana del
capítulo completo — decisión aprobada en H3.2). Ambos ejes son columnas independientes
de `chapters` con CHECK de BD.

Decisión aprobada: **revisión individual por escena/beat aplazada** y **regeneración
parcial aplazada** (la revisión y la regeneración son a nivel de capítulo completo; un
cambio narrativo exige redesarrollar el capítulo entero mientras no se aprueben las
variantes parciales). La re-apertura manual (`narrative_approved → drafting`) queda
**pendiente** (P6-b).

- Estado [EXISTE]: ambos ejes son columnas CHECK de `chapters` (migración
  0003) y la puerta visual es `narrative_approved` (DEC-017). El valor
  `drafting` queda reservado para la futura re-apertura (OPEN-03): el flujo
  actual no lo asigna nunca — un capítulo nace `planned` dentro de la
  transacción de desarrollo y avanza a `narrative_complete` en el mismo
  commit (DEC-055).

## 3. Regla: estructura narrativa

**[OBJETIVO]** Serie → Temporada → Capítulo → Escena → Beat → Shot.

R3.1 — La unidad narrativa mínima es el **Beat**; la unidad de encargo visual es el
**Shot**. Son unidades diferentes.

R3.2 — Un Beat puede tener **cero, uno o varios Shots**. Un beat sin shots es legítimo
(beat de transición o solo narrativo).

R3.3 — Un shot visualiza un beat concreto; su descripción visual se deriva del beat y
del estado del mundo, nunca se inventa de forma aislada.

## 4. Regla: generación y trazabilidad audiovisual

**[OBJETIVO]**

R4.1 — Cada Shot admite **múltiples generaciones** (intentos).

R4.2 — Cada intento es un **registro independiente** con `attempt_number` secuencial.
**No se sobrescriben generaciones anteriores**: un re-render es un intento nuevo.

R4.3 — Un intento registra como fuente de verdad técnica: **prompt exacto** enviado,
**workflow completo** (snapshot del payload), **parámetros** (seed, steps, cfg, modelo,
loras), **proveedor** y **resultados**. Distinguir dos conceptos que no deben
confundirse: el **`prompt_id`** es el **identificador de ejecución** que ComfyUI asigna
al job encolado (sirve para consultar `/history`, no para reproducir la imagen); el
**`seed`** es el **parámetro de generación** que afecta al resultado visual y se registra
en `params`. Reproducir un intento exige el workflow + parámetros (incluido `seed`), no
el `prompt_id`. Nota de continuidad [EXISTE]: el contrato actual
`ComfyUIBridge.submit_prompt(visual_metadata) -> prompt_id` ya produce el `prompt_id` y
el payload; H3.4 deberá persistirlos (hoy se pierden).

R4.4 — El intento con estado `approved` es el oficial del shot. Un shot se considera
resuelto cuando tiene exactamente un intento aprobado.

R4.5 — Salidas: **inicialmente imágenes**. La estructura reserva espacio para **vídeo**
(tipo de output `image | video`); el pipeline de vídeo **[PENDIENTE]** (no aprobado
como implementación, solo como capacidad futura).

R4.6 — [EXISTE] Los archivos generados se persisten fuera del área `temp/` de
ComfyUI: el poll descarga los outputs a `backend/generated/` (gitignored) y
guarda la referencia (ruta + tipo + bytes) en `outputs` JSONB del intento
(DEC-037). Limitación conocida: borrar filas de `generations` deja PNG
huérfanos en disco (registrada en DEC-054).

R4.7 — Los fallos de generación se registran en el intento (`failed` + detalle), nunca
como ausencia de registro. [EXISTE] el contrato de errores tipados
(`ComfyUIBridgeError → 502/503/504/500`) que el servicio reutiliza.

R4.8 — [EXISTE] Estados del ciclo visual: al crear el primer shot del capítulo,
`visual_status = 'visualizing'`. **`visual_complete` se establece solo si el
capítulo tiene al menos un shot Y cada shot del capítulo tiene una generación en
estado `approved`** (verificado en `GenerationService._refresh_chapter_visual_status`);
un shot sin generaciones bloquea el cierre.

R4.9 — [EXISTE] Sin workers: `poll_generation` es una llamada explícita que consulta
`/history`, descarga los outputs a `backend/generated/` (gitignored) y actualiza el
intento (`done`/`failed`). La automatización del polling queda pendiente,
secuenciada tras la fase de planificación narrativa (SPEC.md §8.3).

R4.10 — [EXISTE] Política de datos protegidos en el sistema de observabilidad
(`app/core/logging.py`): nunca se registran prompts, salidas del LLM, workflow
snapshots, contenido de imágenes ni credenciales — solo identificadores
(correlación, chapter/season/shot/generation), estados con transición
previo->nuevo, duraciones, longitudes y tipos de error.

## 5. Regla: contexto del LLM

**[OBJETIVO]** (principio ya vigente [EXISTE] en su versión mínima)

R5.1 — El LLM **no accede** a la base de datos. Todo su conocimiento de la serie llega
por el contexto ensamblado por `ContextBuilder`.

R5.2 — El contexto se compone de datos estructurados (biblia, planificación, resumen
rodante, snapshot del último capítulo, fichas de los personajes del capítulo) y no de
la BD cruda ni de historiales sin acotar.

R5.3 — El contexto ensamblado se **registra** junto a la llamada que lo consumió, para
auditar qué "sabía" el modelo. [PENDIENTE]: hoy ni el prompt ni el contexto se
registran ni persisten — la política R4.10 prohíbe volcarlos a los logs.
Registrar el contexto para auditoría exige un mecanismo fuera de los logs
(p. ej., persistencia acotada por capítulo), pendiente de decisión.

R5.4 — El tamaño del contexto debe ser aproximadamente **constante** respecto al número
de capítulos (gracias al resumen rodante; ver `STATE_MODEL.md`).

## 6. Regla: validación (`propose_validate`)

**[EXISTE el mecanismo mínimo, DEC-052]**

R6.1 — Toda propuesta de acontecimiento del LLM pasa por validación backend antes de
persistirse. [EXISTE]: `validate_proposals` (referencias a personajes/ubicaciones
existentes) en develop; `materialize_events` crea los oficiales SOLO en
approve_narrative (el estado oficial no se anticipa).

R6.2 — La validación tiene dos niveles: **estructural** (schema: campos, tipos,
longitudes — `chapter.schema.json` [EXISTE]) y **semántica de dominio**
[EXISTE, DEC-062]: referencias existentes [EXISTE]; formato de la convención
VERBO_OBJETO y deduplicación de eventos idénticos (rechazo); coherencia
evento↔capítulo (personajes ausentes de los beats, location ajena a las
escenas: warning); la contradicción semántica profunda queda en revisión
humana — detectarla con la convención abierta exigiría un diccionario curado
de tipos (mini-lista cerrada, descartada).

R6.3 — Propuesta con referencias inexistentes: se descarta con un log simple y el
proceso continúa con las válidas [EXISTE, DEC-052] — sin registros persistentes de
rechazadas ni estructuras de informe (sustituye la conservación con estado y motivo).

## 7. Regla: independencia de la lógica de negocio

**[OBJETIVO]** (principio vigente [EXISTE])

R7.1 — Los seis servicios (`SeasonService`, `ChapterService`, `ContextBuilder`,
`WorldStateService`, `VisualService`, `GenerationService`) no importan FastAPI. Las
rutas son adaptadores finos.

R7.2 — Los proveedores externos (Ollama, ComfyUI) mantienen sus contratos actuales
[EXISTE]: `generate_chapter_structure` / `generate_rolling_summary` /
`generate_image_prompt` / `generate_series_definition` / `generate_season_plan`
→ salida validada (Pydantic) | `raise LLMProviderError`; y
`submit_prompt -> GenerationSubmission | raise ComfyUIBridgeError`.

## 8. Índice de decisiones pendientes

Índice histórico: P1, P2, P3, P9 y P10 **resueltos** (ver
`decisions/DECISIONS.md` DEC-025..029); P6 resuelto en H3.2 (dos ejes,
DEC-017). El paquete PL-0 resolvió OPEN-01/02 y 07..14 (DEC-045, aprobado,
sin implementar todavía — los mecanismos se materializan en los paquetes
PL-A1..E1, SPEC §8.2). Pendientes actuales:

| # | Decisión abierta | Bloquea |
|---|---|---|
| OPEN-03 | Re-apertura de capítulos aprobados (`narrative_approved → drafting`; era P6-b) | Flujo de trabajo |
| OPEN-04 | Consistencia visual de personajes. Nivel prompt (`appearance_prompt` en el prompt de imagen): implementado (DEC-034). Niveles con imagen de referencia (character sheet / IP-Adapter) y LoRA: bloque con decisión propia (requiere instalar custom nodes en ComfyUI) | Campos visuales |
| OPEN-05 | Pipeline de vídeo | Outputs de `Generation` |
| ~~OPEN-15~~ | **DISUELTA por diseño (DEC-053)**: la planificación es solo el arco; sin listas anticipadas de capítulos no hay procedencia que trazar | — |
| ~~OPEN-06~~ | **RESUELTO (DEC-040, implementado)**: contexto visual interno (A) + `Scene.location_id` y `Beat <-> Character` (B). Alternativa C descartada | — |
| ~~OPEN-01/02~~ | **RESUELTAS (DEC-045, ajustadas por DEC-049/050)**: sin versionado de propuestas (límite 20 por defecto configurable sigue vigente — OPEN-02) | PL-B1 |
| ~~OPEN-07..14~~ | **RESUELTAS (DEC-045, sin implementar)**: brief opcional · ideas desde cero · plan completa antes del primer capítulo · desenlace global desde la definición · aprobación humana de definición y plan · regeneración reorganiza capítulos `planned` · propuestas rechazadas conservadas con estado y motivo | Paquetes PL-A1..E1 (§8.2) |
