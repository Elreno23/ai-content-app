# ARCHITECTURE_DECISIONS.md — Razonamiento de las decisiones arquitectónicas (H3)

> Documento de razonamiento, no de especificación. Qué está decidido está en
> `SYSTEM_SPEC.md`, `STATE_MODEL.md`, `ENGINE_RULES.md`, `ACTIONS_SCHEMA.json` y
> `docs/H3.1_PLAN.md`; este documento explica el **porqué** de cada decisión con las
> alternativas que se consideraron.
>
> Etiquetas: **[APROBADA]** decisión formalizada · **[IMPLÍCITA]** decisión tomada en la
> implementación de H3.1 sin discusión explícita registrada · **[PENDIENTE]** abierta,
> con identificador P# si existe en `ENGINE_RULES.md`.
>
> Convención didáctica: cada decisión incluye motivo, alternativas consideradas (si
> están documentadas; si no, se declara expresamente) y consecuencias técnicas.

---

## 1. Arquitectura general

### DEC-001 (1.1) Tres planos separados [APROBADA]

**Decisión.** El sistema se organiza en tres planos: estructura narrativa
(Series → Seasons → Chapters → Escenas → Beats → Shots), estado del mundo (personajes,
ubicaciones, relaciones, acontecimientos, snapshots, resumen rodante) y producción
audiovisual (Shots → Generations → outputs). Detalle: `SYSTEM_SPEC.md` §3.

**Motivo.** Cada plano cambia a un ritmo distinto y tiene consumidores distintos: la
narrativa cambia con cada sesión de escritura, el mundo al cerrar cada capítulo, la
producción con cada intento de render. Mezclarlos obliga a reescribir el todo para
consultar cualquier parte — el `payload` JSONB del sistema actual es la prueba de ese
problema.

**Alternativas consideradas.** No hay alternativa documentada de "todo en un plano"
como opción deliberada: era simplemente el estado inicial accidental. La propuesta de
tres planos se aprobó sin variantes registradas.

**Consecuencias técnicas.** Más tablas y más repositorios, pero consultas estructuradas
posibles ("¿en qué capítulos aparece X?") sin leer JSONB; cada plano evoluciona con
migraciones independientes. El coste está asumido y documentado en H3.1_PLAN §4.

### DEC-002 (1.2) Servicios con lógica de negocio independiente de FastAPI [APROBADA]

**Decisión.** Seis servicios previstos (`PlanningService`, `ChapterService`,
`ContextBuilder`, `WorldStateService`, `VisualService`, `GenerationService`); las rutas
son adaptadores finos; `main.py` es el único punto que traduce excepciones a HTTP.

**Motivo.** Si la lógica viviera en las rutas, la capa de transporte dictaría la forma
del dominio; si viviera en los providers, el proveedor dictaría el negocio. La
separación permite probar servicios sin HTTP y cambiar el framework sin reescribir el
dominio. Este principio ya funciona [EXISTS] desde P0.1/P0.2: los providers lanzan
excepciones de dominio, nunca `HTTPException`.

**Consecuencias técnicas.** Los contratos entre servicios son llamadas Python normales;
el contrato de errores (`app/core/exceptions.py`) es el idioma común de todas las capas.

### DEC-003 (1.3) El LLM no accede a la base de datos [APROBADA]

**Decisión.** PostgreSQL es la fuente de verdad; el contexto del LLM lo ensambla código
(`ContextBuilder`), nunca consultas hechas por el modelo ni volcados crudos de la BD.
Detalle: `STATE_MODEL.md` §1 y `ENGINE_RULES.md` R5.

**Motivo.** Un LLM con acceso a datos no es determinista ni auditable; el contexto
ensamblado por código es reproducible, acotado en tamaño (resumen rodante) y registrable
(junto a cada llamada).

**Consecuencias técnicas.** Existe un contrato formal de lo que el LLM puede proponer
(`ACTIONS_SCHEMA.json`) y todo lo que entra al estado pasa por validación backend
(`propose_validate`).

---

## 2. Modelo de datos: Series, Seasons y Chapters

### DEC-004 (2.1) Jerarquía con contención [APROBADA]

**Decisión.** `Series` contiene `Seasons`; cada `Season` contiene `Chapters`. FK con
`ON DELETE CASCADE` en ambas direcciones. Numeración (`number`) es **por padre**:
`UNIQUE(series_id, number)` y `UNIQUE(season_id, number)`.

**Motivo.** Es una relación de contención: una temporada sin serie, o un capítulo sin
temporada, no tienen significado en el dominio. El CASCADE materializa esa dependencia
existencial: si desaparece el contenedor, desaparece el contenido. La numeración
relativa al padre (y no global) refleja cómo se habla de series en el mundo real
("capítulo 3 de la temporada 2"), y la constraint UNIQUE convierte esa convención en
garantía de BD en lugar de esperanza de código.

**Alternativas consideradas.** FK directa Series↔Chapters: descartada — sería
redundancia mantenida a mano con riesgo de incoherencia (un capítulo podría apuntar a
una serie distinta de la de su temporada). Registrada en `H3.1_PLAN.md` §2.

**Consecuencias técnicas.** Borrar una serie borra su árbol completo; los IDs son
SERIAL globales, la unicidad es compuesta. Consultas "capítulos de una serie" requieren
JOIN por temporada — aceptable, y la relación transitiva se consulta así en los repos.

### DEC-005 (2.2) La planificación son capítulos reales, no una estructura paralela [APROBADA]

**Decisión.** Planificar una temporada produce capítulos con `status='planned'` y una
`logline` cada uno. No existe una entidad "outline" separada. (`ENGINE_RULES.md` R1.1.)

**Motivo.** Outline y capítulos son la misma cosa en dos momentos del ciclo de vida.
Dos estructuras paralelas tendrían que sincronizarse a mano — fuente clásica de
divergencia ("¿este capítulo está planificado o escrito?" sin respuesta).

**Consecuencias técnicas.** `chapters.status` es la puerta de los ciclos de vida; el
resumen de planificación vive en `logline` (Text). La regla de modificación (los
desarrollados no se tocan al replanificar) es regla de servicio, no de esquema
(`ENGINE_RULES.md` R1.4).

### DEC-006 (2.3) La tabla `narrative` queda como histórico [SUPERSEDED -> ver DEC-039]

*(Estado actualizado durante la reorganización documental: esta decisión fue
aprobada y ejecutada en su momento — la tabla se conservó como histórico entre
H3.1 y H3.3. Posteriormente el usuario decidió eliminar definitivamente los
datos históricos: la tabla fue dropeada por la migración `0004`
(commit `84a7d17`) y el backup de datos fue eliminado (DEC-039). El contenido
original de esta decisión se conserva sin modificaciones como registro
histórico. Trazabilidad: DEC-006 -> migración 0004 -> DEC-039.)*

**Decisión.** Los 20 episodios existentes se conservan en `narrative` sin migrar; las
tablas nuevas parten de cero y ninguna FK cruza hacia ella.

**Motivo.** Los `payload` históricos son heterogéneos y su descomposición automática al
esquema nuevo puede perder matices; el coste de migrar superaba el valor. Arrancar
desde cero mantiene limpia la primera migración estructural.

**Consecuencias técnicas.** Dos "mundos" coexisten en la BD (`narrative` congelado +
`series/seasons/chapters` activos). Los tests afirman explícitamente que `narrative`
queda intacta, para que nadie la conecte ni la modifique por accidente.

### DEC-007 (2.4) Claves primarias SERIAL (globales) [IMPLÍCITA]

**Decisión registrada en implementación:** PKs `Integer` autoincrement, igual que
`narrative`.

**Nota de pendiente:** no hay discusión documentada Serial-vs-UUID. Con IDs compuestos
de unicidad por padre, los SERIAL son suficientes para el uso actual; si algún día hace
falta identificación global entre entornos (sincronización, exportación), será una
decisión a revisar. **[PENDIENTE, sin número asignado]** — documentada aquí por
honestidad, no resuelta.

---

## 3. Relaciones ORM

### DEC-008 (3.1) `relationship()` + `back_populates` en ambos extremos [APROBADA]

**Decisión.** `Series.seasons ↔ Season.series` y `Season.chapters ↔ Chapter.season`,
ambas con `back_populates`, sobre las FKs existentes.

**Motivo.** Las FK definen la relación **a nivel de base de datos**; `relationship()`
la define **a nivel de objetos**. Sin ORM-relation, navegar ("dame la serie de esta
temporada") exige consultas manuales repetidas en cada repositorio; con ella, el modelo
de objetos expone la relación y SQLAlchemy coordina ambas caras vía `back_populates`
(modificar un lado refleja el otro en memoria). Las FK no se sustituyen: siguen siendo
la única definición de integridad en la BD.

**Alternativas consideradas.** Ninguna documentada respecto a usar/no usar
`relationship()`; la elección de `back_populates` (frente a `backref`, que configura el
recíproco implícitamente) es coherente con la preferencia del proyecto por explicitud.

**Consecuencias técnicas.** Los modelos se conocen por nombre (strings resueltos por el
registry, con `TYPE_CHECKING` para los imports de tipos), lo que permite archivos
separados sin imports circulares.

### DEC-009 (3.2) `lazy="selectin"` por AsyncSession [APROBADA]

**Decisión.** Ambos extremos cargan con `lazy="selectin"` (`H3.1_PLAN.md` §2.1).

**Motivo.** Con `AsyncSession`, el lazy loading por defecto (`select`) falla en runtime
(`MissingGreenlet`) si se accede a una relación no cargada. `selectin` ejecuta la carga
secundaria como parte del SELECT principal (compatible con async), de modo que
`season.series` o `series.seasons` funcionan sin `selectinload()` manual en cada
consulta.

**Alternativas consideradas.** `lazy="raise"` + `selectinload()` explícito en cada
consulta: más estricto (cada acceso no cargado falla ruidosamente) pero más boilerplate
en H3.1; documentada como descartada por ahora y revisable en H3.2 si los perfiles de
consulta lo justifican.

**Consecuencias técnicas.** Cargar un `Series` trae sus seasons (y sus chapters vía
cadena selectin): puede traer más datos de lo necesario en listados grandes. Coste
aceptado para H3.1; si aparece, la mitigación es cambiar a `raise` + carga explícita.

### DEC-010 (3.3) `passive_deletes=True` en las colecciones padre [IMPLÍCITA — necesidad técnica, aplicada e informada en H3.1]

**Decisión.** `Series.seasons` y `Season.chapters` llevan `passive_deletes=True`.

**Motivo.** Sin ella, al borrar un padre SQLAlchemy intenta poner a `NULL` las FK de los
hijos cargados — imposible con FKs NOT NULL (`IntegrityError`). Con ella, el ORM no
toca a los hijos: el borrado lo ejecuta la BD vía `ON DELETE CASCADE`, que es la
política aprobada. Es el emparejamiento estándar CASCADE-atributo.

**Consecuencias técnicas.** Un `session.delete(series)` no carga los hijos para
borrarlos; la BD hace el trabajo en una sentencia. Sin esta pareja (CASCADE en BD +
passive_deletes en ORM), el borrado en contención simplemente no funcionaría.

### DEC-011 (3.4) Sin ORM-cascade (`all, delete-orphan`) [APROBADA]

**Decisión.** No se configura `cascade="all, delete-orphan"` en las relaciones.

**Motivo.** Duplicaría la política de borrado (ya en la BD) y crearía dos lugares donde
puede cambiar el comportamiento de borrado. La regla de contención vive en un solo
sitio: la BD.

**Consecuencias técnicas.** Quitar un hijo de una colección en memoria no lo elimina de
la BD (no hay delete-orphan); si algún flujo lo necesitara, será una decisión explícita
entonces.

---

## 4. Repositorios

### DEC-012 (4.1) Acceso a datos aislado en repositorios [APROBADA]

**Decisión.** Un repositorio por agregado (`SeriesRepository`, `SeasonRepository`,
`ChapterRepository`), cada uno async y construido con la `AsyncSession`.

**Motivo.** Los servicios no deberían saber construir consultas SQL ni gestionar
sesiones: el repositorio es el único traductor entre objetos de dominio y filas. Así
los tests de negocio pueden sustituir el repositorio por un falso, y el esquema puede
evolucionar tocando un solo lugar. Es la continuación natural del patrón ya existente
(`BaseNarrativeRepository`/`NarrativeRepository`).

**Alternativas consideradas.** Ninguna documentada para H3.1 (p. ej. DAO genérico o
Active Record). El patrón repositorio con interfaces viene heredado del código actual.

**Consecuencias técnicas.** Los repos devuelven **entidades ORM vivas** (con
`expire_on_commit=False` en las sesiones, usables tras commit). Operaciones estándar:
CRUD + `list_by_*` + `next_number` (max+1 por padre, mismo patrón que el histórico).

### DEC-013 (4.2) Interfaces abstractas por repositorio [APROBADA]

**Decisión.** Cada implementación hereda de un ABC (`BaseSeriesRepository`, etc.) que
declara el contrato.

**Motivo.** La interfaz es el contrato visible: documenta qué operaciones existen sin
leer la implementación, y permite en tests sustituir la implementación (fake/in-memory)
sin tocar los servicios. Es exactamente el patrón que P0.1 aplicó a los proveedores
(`BaseAIProvider`): contratos explícitos entre capas.

**Consecuencias técnicas.** Un methods-set fijo por agregado; añadir una operación es
un cambio de contrato visible en el diff.

---

## 5. Servicios y commits

### DEC-014 (5.1) El commit es del servicio, no del repositorio [APROBADA — decisión del usuario en H3.1]

**Decisión.** Los repositorios ejecutan `add + flush` y **nunca** `commit`. El commit es
responsabilidad del servicio que orquesta. En H3.1 (aún sin servicios), los tests
commitean vía la sesión del fixture. (`H3.1_PLAN.md` §8.)

**Motivo.** El commit define el **límite de la transacción de negocio**: "guardar una
serie y su temporada" es una unidad lógica que puede abarcar varios repositorios. Si
cada repositorio commitea por su cuenta, no existe transacción de negocio — dos
escrituras relacionadas pueden quedar la una aplicada y la otra no. El servicio conoce
la unidad de trabajo; el repositorio solo conoce su agregado.

**Alternativas consideradas.** Commit dentro del repositorio: es el patrón actual del
código histórico (`NarrativeRepository`) y se descartó para las tablas nuevas por lo
anterior. Ese patrón se conserva **intacto** en `narrative_repository.py` (histórico)
para no reescribir código congelado.

**Consecuencias técnicas.** Con repos sin commit, un test o servicio que olvide commitear
pierde los datos silenciosamente al cerrar la sesión — por eso los fixtures de test
commitean explícitamente. `flush()` sigue garantizando: obtención de PKs y detección
inmediata de violaciones de FK/UNIQUE/CHECK (por eso los tests de integridad esperan el
error en `create`, no en `commit`).

---

## 6. Transacciones y Unit of Work (deuda declarada)

**Estado actual [IMPLÍCITA].** H3.1 usa transacciones por llamada: el servicio/fixture
commitea al terminar su unidad. Suficiente mientras las unidades de negocio caben en
una sesión y un commit.

**Deuda declarada [PENDIENTE, registrada en `H3.1_PLAN.md` §10]:** cuando H3.2 introduzca
escrituras **multi-agregado** (p. ej., crear escenas + beats + actualizar capítulo en
una unidad), el commit manual en el servicio se volverá repetitivo y propenso a omisiones.
El patrón Unit of Work formalizó esa coordinación: una sola sesión, un solo commit al
final, rollback total ante cualquier fallo parcial.

**Motivo del aplazamiento.** Introducir UoW ahora, sin escrituras multi-agregado reales,
sería abstracción sin consumidor. La deuda se ejecutará cuando exista el segundo
escritor.

**Consecuencia si se ignora la deuda:** servicios con `commit()` repartidos a mano y
flujos a medio-aplicar ante fallos parciales — exactamente el problema que UoW evita.

---

## 7. Restricciones e integridad

### DEC-015 (7.1) Filosofía general [APROBADA]

La integridad estructural (lo que **siempre** debe cumplirse) vive en la BD; la
integridad de negocio (lo que depende de reglas cambiantes) vive en servicios. Criterio
aplicado tabla a tabla:

| Restricción | Nivel | Por qué ahí |
|---|---|---|
| PK `id` SERIAL | BD | Identidad de fila, siempre |
| FK + `ON DELETE CASCADE` (×2) | BD | Contención existencial, sin excepciones conocidas |
| `UNIQUE(series_id, number)` / `UNIQUE(season_id, number)` | BD | La numeración por padre es regla invariante |
| `CHECK(number >= 1)` (×2) | BD | Ordinales positivos, invariante |
| `CHECK(max_chapters_per_season IS NULL OR > 0)` | BD | Un límite 0/negativo no tiene sentido, sea cual sea el default |
| No exceder el límite de capítulos | **Servicio** (H3.5) | Regla de negocio evaluable solo con lógica (contar filas), no con un CHECK declarativo |
| Valores válidos de `status` | **Servicio** (H3.2) | El conjunto está abierto (P6); un CHECK enum lo congelaría |

**Motivo transversal.** Poner en la BD solo lo invariante evita migraciones para cada
ajuste de regla de negocio; poner en la BD lo invariante evita que un bug de código
corrompa el esquema lógico.

**Consecuencias técnicas.** Las violaciones de BD se manifiestan como
`IntegrityError` en `flush()` (no al final del commit); el contrato de errores del
dominio (`AppError`) las traducirá a errores de negocio cuando los servicios las
expongan — hoy los tests las verifican directamente.

### DEC-016 (7.2) El CHECK de `status` aplazado deliberadamente [APROBADA]

**Motivo.** `planned` es hoy el único valor aprobado, pero P6 definirá un modelo de dos
ejes (narrativo/visual). Un `CHECK (status IN ('planned'))` exigiría una migración por
cada estado nuevo. Cuando P6 cierre, añadir el CHECK es una migración aditiva barata.

---

## 8. Decisiones aplazadas (por qué)

| # | Decisión aplazada | Por qué se aplazó | Cuándo se decidirá |
|---|---|---|---|
| P4 | Mecanismo de versionado de planificaciones | Sin `PlanningService` no hay consumidor; esquema diseñado para que sea migración aditiva | H3.5 |
| P5 | Default de `max_chapters_per_season` | La columna es nullable: decidir el valor es cambio de código, no de migración. Evita fijar una cifra sin dueño de producto | H3.5 |
| P6 | Modelo de dos ejes de estados (narrativo/visual) | Requiere el diseño de `ChapterService`; el esquema usa String abierto a propósito | H3.2 |
| Índice `chapters.status` | Sin consultas por estado todavía (YAGNI) | Migración de H3.2 |
| Unit of Work | Sin escrituras multi-agregado reales (ver §6) | H3.2 |
| Serial-vs-UUID en PKs (§2.4) | Sin necesidad de identificación global hoy | Cuando exista sincronización/exportación |
| P10 | Mecanismo de producción de snapshot/resumen rodante | Pertenece a H3.3 (`WorldStateService`), no a la estructura | H3.3 |

**Motivo transversal del aplazamiento:** cada aplazamiento deja el esquema preparado
para que la decisión futura sea **aditiva** (columna nullable, CHECK nuevo, índice
nuevo) y no reestructurante. Ningún aplazamiento actual obligará a rehacer tablas.

---

## 9. Alternativas descartadas (índice con su razón)

| Alternativa | Descartada porque | Fuente |
|---|---|---|
| FK directa Series↔Chapters | Redundancia mantenida a mano; riesgo de incoherencia | `H3.1_PLAN.md` §2 |
| Outline de temporada como estructura paralela a capítulos | Divergencia garantizada entre lo planificado y lo escrito | `ENGINE_RULES.md` R1.1 |
| Migrar los 20 episodios al esquema nuevo | Coste > valor; payloads heterogéneos; decisión: histórico | `SYSTEM_SPEC.md` §4 |
| CHECK enum sobre `status` | Congelaría P6; cada estado nuevo = migración | §7.2 |
| Commit dentro de repositorios (para tablas nuevas) | Rompe la noción de transacción de negocio | §5.1 |
| ORM `cascade="all, delete-orphan"` | Duplicaría la política de borrado ya en BD | §3.4 |
| `lazy="raise"` + `selectinload()` explícito | Estricto pero boilerplate; revisable en H3.2 | §3.2 |
| Naming español (`Serie`/`serie`, ...) | Decisión del usuario: inglés, coherente con el código existente | `H3.1_PLAN.md` |
| Todos los modelos en un archivo | Decisión del usuario: un archivo por entidad | `H3.1_PLAN.md` |
| Índice de `status` desde el día uno | YAGNI: sin consultas por estado todavía | §8 |

**Nota de honestidad:** las alternativas listadas son las que quedaron registradas en
los documentos fuente. Cualquier decisión sin alternativa documentada se marca como tal
en su sección (p. ej., la elección de `back_populates` frente a `backref`, §3.1).

---

## 10. Información que falta (pendiente de documentar)

- **[PENDIENTE]** Justificación formal Serial-vs-UUID (solo registrada como implícita, §2.4).
- **[PENDIENTE]** Política de `update()` parcial con sentinelas: los repos actuales
  ignoran campos `None` en update, lo que impide poner un valor a NULL deliberadamente.
  No está documentada como decisión ni como deuda — hay que decidirla cuando un flujo lo
  necesite (H3.2+).
- **[PENDIENTE]** Estrategia de concurrencia para `next_number` (max+1): con usuarios
  simultáneos, dos lecturas del max pueden colisionar; la UNIQUE lo detecta como
  `IntegrityError`, pero la política de reintento no está definida. Registrada aquí como
  limitación conocida del patrón heredado.

---

## 11. Decisiones de H3.2 (ejecutadas)

### DEC-017 (11.1) Dos ejes de estado en `chapters` (resuelve P6) [APROBADA]

**Decisión.** `status` única sustituida por `narrative_status` y `visual_status`
(CHECK de BD por eje, índice sobre el narrativo). La puerta visual es
`narrative_approved` (aprobación humana del capítulo completo).

**Motivo.** La decisión `separate` exige ciclos independientes; un solo string no los
permite. La aprobación humana añade el estado terminal narrativo.

**Alternativas descartadas.** Status compuesto único (viola `separate`); re-apertura
manual (aplazada, P6-b).

**Consecuencias.** CHECKs en BD; H3.4 (visual) exigirá `narrative_approved`; los tests
H3.1 se adaptaron a los nuevos nombres.

### DEC-018 (11.2) Atomicidad sin clase Unit of Work (resuelve la deuda por decisión) [APROBADA]

**Decisión.** No se implementa UoW propio: la unidad de trabajo es la
`AsyncSession` — un `commit()` del servicio, `rollback()` ante excepción. Los
repositorios siguen sin commitear.

**Motivo.** Evitar sobre-arquitectura en el MVP; una sesión + commit explícito ya
garantiza atomicidad para el flujo actual (escenas+beats+estado en un commit).

**Alternativa descartada.** Clase UoW formal (se reconsiderará si aparecen
transacciones multi-servicio).

### DEC-019 (11.3) `passive_deletes="all"` (eleva la decisión implícita de H3.1) [APROBADA — hallazgo de H3.2]

**Decisión.** Todas las colecciones padre usan `passive_deletes="all"` (antes `True`).

**Motivo (evidencia empírica).** `passive_deletes=True` solo evita *cargar* la
colección al borrar el padre, pero el UoW **sigue anulando la FK de hijos residentes
en la sesión** (`UPDATE hijo SET fk=NULL`) — con FK NOT NULL eso es una
`NotNullViolationError` *intermitente según el orden interno del UoW*
(UPDATE-antes-de-DELETE vs. DELETE-primero). Reproducido con experimentos A/B en
temp (`repro_cascade*.py`): mismo código, resultado distinto según el proceso.
Con `"all"` el ORM nunca procesa hijos al borrar el padre: el CASCADE de BD lo hace
siempre, de forma determinista.

**Consecuencias.** Los objetos hijos residentes en la sesión quedan obsoletos tras el
borrado del padre (stale en identity map) — los tests verifican en sesión nueva.
Sin cambios de esquema.

### DEC-020 (11.4) Extensión del contrato del provider: `generate_chapter_structure` [APROBADA]

**Decisión.** Nuevo método abstracto en `BaseAIProvider`
(`prompt -> ChapterStructure`), implementado en `OllamaProvider` y stub en
`OpenIAProvider`. El pipeline de capítulos usa su propia constante de modelo
(`CHAPTER_MODEL_NAME = "qwen-local"`) y `options` (`think: false`, `num_ctx: 8192`,
`num_predict: 4096`) respaldadas por el experimento de evaluación (4/4 runs válidos).

**Motivo.** `generate_script -> LlmResponse` es el contrato del pipeline histórico;
el capítulo requiere otra estructura. El provider valida su dialecto y traduce
(regla P0.1); el servicio nunca ve JSON crudo.

**Hallazgo crítico documentado.** `qwen-local` es un modelo *thinking*: sin
`think: false`, el razonamiento consume todo el presupuesto de tokens y el contenido
llega vacío (verificado: 4096 tokens, `content=""`, `done_reason: length`).

**Alternativa descartada.** HTTP directo desde el servicio (viola capas).

### DEC-021 (11.5) Validación de capítulos con límites de producto [APROBADA]

**Decisión.** `CHAPTER_SCHEMA` (contrato `chapter_parser.py`): máximo 6 escenas,
máximo 5 beats por escena, numeración consecutiva obligatoria,
`extra="forbid"`, longitudes acotadas; una sola llamada LLM por capítulo;
aprobación a nivel de capítulo completo (revisión/regeneración parcial aplazadas).

**Motivo.** Límites fijados por el usuario tras el experimento; el validador es el
control de calidad sobre un modelo pequeño sin enforcement de schema.

### DEC-022 (11.6) Un único canal HTTP con Ollama + límites mínimos unificados [APROBADA]

**Decisión.** Método privado `_chat(model, prompt, options, think, timeout)` como único
punto de comunicación HTTP: traduce transporte/protocolo a excepciones tipadas y
retorna el contenido; la validación semántica queda en cada método público (su modelo
Pydantic). `think` y `timeout` configurables por llamada (None = no enviar el campo).
Los límites mínimos del capítulo (4-6 escenas, 2-5 beats) se fijaron en
`chapter_parser.py` (MIN_*) y el prompt importa esas mismas constantes.

**Motivo.** Elimina ~5 bloques duplicados de manejo HTTP entre `generate_script` y
`generate_chapter_structure`; los mínimos del prompt y del validador eran divergentes
(el parser aceptaba 1-3 escenas y 1 beat que el prompt prohibía) — una sola fuente de
verdad elimina el drift.

**Alternativa descartada.** Clase de cliente HTTP genérica separada (más capas para un
único proveedor; innecesaria hoy).

**Consecuencias.** `generate_script` se conserva y sigue en uso (verificado:
`script_service.py:28` ← `/generate-script`); su `MODEL_NAME` (gemma4:12b, cambio
manual del usuario) sigue pendiente de decisión — el modelo ya no está instalado.
`CHAPTER_SCHEMA.json` creado como documento-contrato (faltaba del plan H3.2).

### DEC-023 (11.7) Eliminación del pipeline histórico (generate_script + tabla narrative) [APROBADA — decisión del usuario]

**Decisión.** Eliminados: ruta `/generate-script`, `ScriptService`,
`OllamaProvider.generate_script`, `BaseAIProvider.generate_script` (la interfaz queda
con un único método), `models/narrative.py`, `narrative_repository.py`,
`base_repository.py`, `llm_parser.py`, `prueba_llm_parser.py`, `_chat()` (inline en
`generate_chapter_structure`), y la tabla `narrative` (migración `0004`).
`MODEL_NAME = "qwen-local"` único (los demás modelos olvidados por decisión del
usuario). Backup previo de los 20 episodios en JSON temporal antes del DROP.

**Motivo.** El pipeline histórico no tenía consumidores externos (cadena cerrada
verificada por grep) y su modelo ya ni estaba instalado; mantenerlo era código muerto
con dos contratos de provider. El usuario decide modelo único: `qwen-local`.

**Consecuencias.** La cadena de migraciones conserva la historia (baseline crea
`narrative`, `0004` la elimina — reproducible en entornos nuevos); los datos históricos
solo existen en el backup temporal. Los tests de handlers pasan de verificarse vía
ruta (eliminada) a invocación directa de los handlers. `BaseAIProvider` tiene un solo
método abstracto; `OpenIAProvider` stub coherente.

### DEC-024 (11.8) Lección: autogenerate de Alembic y metadata vacía [IMPLÍCITA]

Al eliminar el último import de `app.models` (estaba acoplado al import de
`Narrative` en `env.py`), el autogenerate detectó TODAS las tablas como eliminadas
(metadata vacío) y habría generado una migración destructiva total. Detectado antes de
aplicar (revisión obligatoria del autogenerate) y corregido: `env.py` importa
explícitamente `app.models` para poblar `Base.metadata`. La revisión manual del SQL
autogenerado es la red de seguridad que funcionó.

## 12. Decisiones de H3.3 (aprobadas antes de ejecutar)

### DEC-025 (12.1) P1 — Taxonomía de tipos de acontecimiento [APROBADA]

**Decisión.** Convención abierta: `type` es string libre con convención de
nomenclatura `VERBO_OBJETO` (p. ej. `CHARACTER_ARRIVES`); sin enum cerrado.

**Motivo.** Un enum cerrado con un LLM pequeño genera rechazos constantes; la
convención libre permite endurecer con CHECK cuando la taxonomía madure.

**Consecuencias.** La validación estructural solo exige string no vacío; la coherencia
de la taxonomía es revisión humana por ahora.

### DEC-026 (12.2) P2 — Referencias por nombre, mapeadas a IDs al persistir [APROBADA]

**Decisión.** El LLM referencia personajes y ubicaciones por nombre; el backend
resuelve nombre→ID en `propose_validate` y persiste la relación por FK.

**Motivo.** Los LLM trabajan mejor con nombres que con identificadores; la resolución
backend mantiene la integridad referencial en BD.

**Consecuencias.** Se necesita tabla de enlace evento↔personaje; nombres se validan
contra entidades existentes (resolución insensible a mayúsculas).

### DEC-027 (12.3) P3 — Rechazo parcial de propuestas [APROBADA]

**Decisión.** Cada propuesta se valida y persiste de forma independiente: las válidas
se aceptan, las inválidas se rechazan (log + lista de rechazos retornada por el
servicio). Ni todo-o-nada.

**Motivo.** Con un modelo pequeño, todo-o-nada desperdiciaría llamadas completas por
un solo evento malformado.

### DEC-028 (12.4) P9 — El LLM no crea entidades del mundo [APROBADA]

**Decisión.** El LLM solo *referencia* personajes/ubicaciones existentes; el alta de
entidades nuevas es decisión humana (fuera del MVP; se aplaza).

**Consecuencias.** Las propuestas que referencien entidades inexistentes se rechazan
(P3).

### DEC-029 (12.5) P10 — Snapshot híbrido, sin llamada LLM adicional [APROBADA]

**Decisión.** `WorldStateSnapshot` = campos mecánicos derivados de datos
(personajes presentes, ubicaciones usadas, eventos del capítulo) + campo narrativo
anclado al `chapter.summary` ya generado por el LLM en la llamada del capítulo.
Resumen rodante **por temporada**, generado por el LLM al cerrar el capítulo.

**Motivo.** La tensión narrativa no es derivable mecánicamente, pero tampoco merece
una llamada extra: el summary del capítulo ya la captura. El resumen rodante sí
requiere generación propia (nueva capacidad del provider).

### DEC-030 (12.6) Acontecimientos en la misma llamada del capítulo [APROBADA]

**Decisión.** `CHAPTER_SCHEMA` se extiende con `events` (una llamada LLM por capítulo
se mantiene). Los eventos viajan con escenas y beats.

**Consecuencias.** El parser y el validador se extienden; `propose_validate` se
ejecuta tras la validación estructural del capítulo, dentro de la misma transacción
de `develop_chapter`.

### DEC-031 (12.7) Ejecución de H3.3: ajuste de flujo de eventos [APROBADA — decisión del usuario]

**Decisión.** Los eventos se validan y **persisten en `develop_chapter`** (no en la
aprobación); las propuestas inválidas se rechazan (P3) y se **informan en el retorno**
del servicio (`ChapterDevelopmentResult.events.rejected` + `warnings`). El mecanismo
`chapters.event_proposals` (validación en aprobación) se **aplaza a H3.5**. El
snapshot y el resumen rodante siguen ligados a la aprobación (`narrative_approved`).

**Motivo.** Simplifica la BD (sin columna de propuestas); el rechazo parcial ya
protege la integridad en desarrollo.

**Consecuencia.** `approve_narrative` = freeze de snapshot + resumen rodante +
transición, en una transacción. El resumen rodante se **encadena** por temporada: el
primero de la temporada N parte del resumen final de la N-1 (`WorldStateService`
resuelve la temporada previa).

### DEC-032 (12.8) Hallazgos de implementación [IMPLÍCITA]

1. **Unicidad de nombres case-insensitive**: la UNIQUE simple no coincide con la
   resolución insensible de `find_by_name` → índice único funcional sobre
   `lower(name)` para `characters` y `locations`.
2. **`Chapter.summary`**: el summary generado por el LLM no estaba persistido (gap de
   diseño detectado por los tests) → columna añadida a `chapters` y persistida en
   `_persist_structure`; es el ancla narrativa del snapshot (P10) y entrada del
   resumen rodante.
3. Errores de imports/mappers recurrentes (Season, relationship, JSONB explícito):
   capturados por la suite; sin impacto en esquema.

### DEC-033 (12.9) Confirmación: eventos en develop hasta H3.5 [APROBADA — decisión del usuario]

**Decisión.** Se mantiene la opción (a): eventos persistidos en `develop_chapter`
(antes de la aprobación), con inválidos rechazados e informados en el retorno. El
mecanismo `chapters.event_proposals` (propuestas crudas en develop, conversión a
filas en approve) queda **programado para H3.5** junto con P4/P5.

**Motivo.** Coste cero ahora; el estado "oficial" del mundo (snapshot + resumen
rodante) ya está gated por `narrative_approved`, por lo que la continuidad no se
contamina con capítulos no aprobados.

**Consecuencia asumida.** El log `events` contiene acontecimientos de capítulos no
aprobados hasta que H3.5 introduzca el aplazamiento.

## 13. Decisión de H3.4 aprobada con evidencia experimental

### DEC-034 (13.1) Prompt de imagen generado por LLM con fallback determinista [APROBADA — decisión del usuario tras experimento]

**Decisión.** El prompt de difusión de cada shot se genera con el LLM
(`generate_image_prompt(beat, personajes, ubicación) -> str`, inglés,
keyword-style, ≤77 tokens validados) con fallback a composición determinista
si el LLM falla. Se incorpora a `VisualService` en H3.4.

**Evidencia.** Experimento controlado (2026-12-03): mismo beat (E1.B1), mismo
workflow (`prueba_1.json`), misma seed (`63010437676309`), mismo negative — única
variable: el positive prompt. Tres variantes evaluadas a ciegas por el usuario y
por el asistente con rúbrica de 5 criterios: prompt de Qwen (media 3.6/5,
ganador claro en ambos evaluadores) frente a composición determinista en inglés
(2.2) y prosa narrativa en español (2.2). Restricción clave descubierta: el CLIP
de SD1.5 trunca a 77 tokens — el prompt de imagen debe validarse contra ese límite.

**Alternativas descartadas.** Composición determinista pura (sin mejora medible
frente a la prosa); prosa narrativa directa (baseline peor).

**Consecuencias.** +1 llamada LLM por shot (~30-60 s, asumida por el usuario tras
ver la mejora); el provider gana un tercer método; el prompt de imagen es texto
inglés ≤77 tokens (nueva validación); la puerta `narrative_approved` y el resto
del diseño H3.4 no cambian.

## 14. Decisiones de H3.4 ejecutadas

### DEC-035 (14.1) Desacoplamiento de VisualService de SD1.5 [APROBADA — decisión del usuario]

**Decisión.** Todo lo específico del workflow (nodos de inyección, límite de tokens
del text encoder, seed, negative por defecto) vive en `WorkflowConfig` dentro del
`ComfyUIBridge`; `VisualService` solo conoce la puerta `narrative_approved`, el
prompt de imagen y el ciclo de vida de `Generation`. `submit_prompt` retorna
`GenerationSubmission{prompt_id, workflow_snapshot, params}`.

**Motivo.** El usuario integrará nuevos nodos y otro modelo en `prueba_1.json`;
cambiar workflow/modelo no debe tocar servicios (solo JSON + config del bridge).

**Consecuencias.** `Generation.params` registra la configuración usada
(reproducibilidad); `prompt_token_limit` parametriza al provider; negative y seed
son campos de primera clase de la petición.

### DEC-036 (14.2) Prompt de imagen: LLM con fallback determinista [APROBADA — evidencia del experimento]

**Decisión.** `VisualService._image_prompt` genera vía
`provider.generate_image_prompt(beat, contexto, token_limit)` (decisión 13.1) y
ante cualquier fallo usa composición determinista truncada al límite.

**Evidencia.** Experimento ciego con rúbrica (§13.1): prompt de Qwen 3.6/5 vs
determinista 2.2/5. +1 llamada LLM por shot (~30-60 s), asumida.

**Consecuencias.** Provider con 3 métodos; validación ≤77 tokens (límite CLIP
parametrizado); `Shot.prompt_text` nullable (el prompt se genera al despachar,
no al crear el shot).

### DEC-037 (14.3) Estados de Generation y visual_status [APROBADA]

**Decisión.** `Generation.status` con CHECK
(queued/rendering/done/failed/rejected/approved), `UNIQUE(shot_id, attempt_number)`,
snapshot de workflow + prompt + params por intento (nunca se sobrescriben, R4).
`chapters.visual_status`: `not_started → visualizing` (primer shot) →
`visual_complete` (todos los shots del capítulo con una generación aprobada).
Un shot queda resuelto con exactamente un intento `approved`.

**Consecuencias.** Sin workers: `poll_generation` es una llamada explícita (deuda
H3.6); los outputs se descargan a `backend/generated/` (gitignored) y la referencia
vive en `outputs` JSONB.

### DEC-038 (14.4) Lección consolidada: coherencia modelo↔migraciones [IMPLÍCITA → test nuevo]

**Origen.** El drift de `chapters.summary` (0006) pasó 79 tests porque la suite
crea el esquema desde metadata, no desde migraciones.

**Decisión.** Nuevo test `test_migration_coherence.py`: aplica
`alembic upgrade head` sobre una BD efímera y difunde tablas/columnas contra
`Base.metadata` (falta en migraciones, falta en metadata, tablas sobrantes).

**Consecuencias.** El autogenerate + este test cierran el ciclo de confianza en
las migraciones.


---

## DEC-039 Eliminación definitiva del backup JSON de los datos históricos de `narrative` [APROBADA — decisión del usuario, ejecución en la reorganización documental]

**Decisión.** Eliminar el archivo
`C:/Users/ASUS/AppData/Local/Temp/opencode/narrative_backup_2026-11-23.json`
(20 episodios históricos), único resto de los datos de la tabla `narrative`.
No se restaura la tabla ni se integran esos datos en el modelo actual.

**Motivo.** El usuario confirma que no le interesa conservar ni recuperar esos
datos; mantener el backup solo añade complejidad.

**Trazabilidad.** Encadena con DEC-006 (decisión original de conservar la tabla
como histórico, hoy SUPERSEDED) y con la migración `0004`
(`drop narrative historical`, commit `84a7d17`), que eliminó la tabla.

**Ejecución.** Operación incluida en la reorganización documental (aprobada).
Estado al registrar esta entrada: el archivo ya no existe en el sistema
(verificado durante la ejecución — posiblemente eliminado manualmente o por
limpieza de temporales). El objetivo DEC-039 se considera cumplido: no existe
copia de esos datos.


---

## DEC-040 Contexto visual interno: `Scene.location_id`, `Beat <-> Character` y A+B [APROBADA — decisión del usuario, resuelve OPEN-06]

**Decisión.** Implementados: (A) `VisualService` construye internamente el
contexto visual (`_build_visual_context`), eliminando el parámetro del
llamador; (B) `scenes.location_id` (FK nullable a `locations`,
`ON DELETE SET NULL`) con ubicación propuesta por escena en el contrato del
capítulo y resuelta nombre->FK en develop; relación muchos-a-muchos
`Beat <-> Character` vía `beat_characters` (PK compuesta) con personajes por
beat propuestos por el LLM y resueltos igual. Referencias inexistentes ->
warning + sin enlace (P3), sin abortar el develop. El alta de entidades sigue
siendo humana (P9 intacto).

**Motivo.** Los descriptores visuales (`appearance_prompt`, `visual_prompt`)
existían sin consumidor; el contexto visual llegaba hecho desde el llamador y
nadie lo construía. Con granularidad de beat y escena, el prompt de imagen usa
los datos correctos.

**Alternativa descartada.** C (contexto a nivel capítulo derivado de eventos):
menor precisión; queda registrada.

**Consecuencias.** Migración `0008`; contracto del capítulo ampliado
(`location` por escena, `characters` por beat); los datos del LLM sobre
personajes-por-beat y ubicación-por-escena pasan a ser consultables; el
capítulo aprobado previo (M4) no tiene enlaces retroactivos.


---

## DEC-041 Sistema de observabilidad estructurado [APROBADA — decisión del usuario, implementada]

**Decisión.** Subsistema de logging estructurado (`app/core/logging.py`,
stdlib puro sin dependencias nuevas): JSON por defecto y texto configurable
por entorno (`LOG_FORMAT`, `LOG_LEVEL`); correlación por `contextvars`
(`correlation_id` generado por operación raíz; `chapter_id`, `season_id`,
`shot_id`, `generation_id` propagados); context manager `log_op` para las 7
operaciones de negocio (start/finish con duración, error con tipo de
excepción); `state_change` (registra solo transiciones reales); `tx_commit`/
`tx_rollback` en los 9 puntos de transacción; `validation_rejected` (campo
`proposed_name` para evitar la colisión con `LogRecord.name`). Polling
deduplicado: pendiente/render a DEBUG, solo INFO en transiciones reales.
Fallbacks explícitos (`image_prompt.fallback`). Política de datos protegidos:
nunca se registran prompts, salidas del LLM, workflow snapshots, contenido de
imágenes ni credenciales — solo ids, estados, longitudes y tipos de error.

**Motivo.** Seguimiento del ciclo de vida completo (petición → LLM → ComfyUI →
persistencia) con ids de correlación, sin payloads ni datos sensibles, y sin
ruido en el polling repetitivo.

**Alternativas descartadas.** Decoradores genéricos (no permiten registrar
estados previos→nuevos ni razones de rechazo); dependencia externa
(structlog — stdlib suficiente para el MVP).

**Consecuencias.** El middleware HTTP de correlación quedó pendiente de la
fase API y se implementó después (ver DEC-043, actualizado). Los logs clásicos
(`logger.error("Pydantic falló...")` en el provider)
quedaron sin unificar a DEBUG/output_chars (deuda menor, el `log_op` ya
registra el error); el reverso del split del provider (c935270) mantiene
`log_op` envolviendo cada método público completo.


---

## DEC-042 Config externalizada (pydantic-settings) y composition root con Depends [APROBADA — decisión del usuario, implementada; documenta el bloque commiteado en 480368c y su corrección en 4e3dfae]

**Decisión.** `Settings` (pydantic-settings 2.16.4) en `app/core/config.py`:
`DATABASE_URL` obligatorio como `SecretStr` (solo `get_secret_value()` en la
construcción del engine); `env_file` anclado a `backend/` (independiente del
cwd, lección del bug `parents[1]`→`parents[2]`); defaults idénticos a las
constantes anteriores (golden test los fija). Composition root en
`app/dependencies.py`: `get_settings`/`get_ollama_provider`/`get_comfy_bridge`
como singletons `@lru_cache` (bridge sin recursos async: cargar el workflow
una vez por vida de la app); servicios por petición con `Depends`. Los
servicios reciben el provider/bridge **vía `Depends`, nunca por llamada
directa** (corregido en la fase API: la llamada directa hacía que
`dependency_overrides` no aplicara y los tests de API llamaran al Ollama
real, con esperas de minutos). `OllamaProvider` acepta `Settings` opcional
(retrocompatible con tests que usan constantes de módulo).

**Motivo.** Configuración por entorno sin tocar código; sustituibilidad de
dependencias externas (LLM/ComfyUI) en tests y futuros despliegues.

**Alternativas descartadas.** UoW explícito (ya descartada, DEC previas);
app.state + lifespan para los singletons (innecesario mientras no haya
recursos con cierre async).

**Consecuencias.** Si el bridge/provider incorpora recursos con cierre async,
migrar a lifespan (condición en el docstring); `POLL_INTERVAL_SECONDS` en
Settings sin consumidor hasta el worker (deuda declarada).

---

## DEC-043 Capa HTTP de negocio: 30 endpoints, contratos In/Out, semántica de errores y límites transaccionales [APROBADA — decisión del usuario, implementada en 4e3dfae]

**Decisión.**
1. **Estructura**: routers en `app/routes/` (series, seasons, chapters,
   scenes/beats, catalog characters/locations, shots, generations). CRUD
   directo sobre repositorios; las operaciones de flujo (develop,
   approve-narrative, create/dispatch shot, poll/approve/reject generation)
   pasan por los servicios existentes. El router no revalida estados: los
   servicios ya los aplican (puertas `planned`/`narrative_approved`/`done`).
2. **Contratos**: `app/schemas/api_models.py` con nomenclatura `*In`/`*Out`
   separados de los contratos LLM (`schemas/parsers`): `*In` con
   `extra="forbid"` y sin campos de estado/numeración (los asigna el
   backend); `*Out` con `from_attributes` y solo IDs (las referencias por
   nombre las resuelve propose_validate). `GenerationOut` no expone
   `workflow_snapshot` (JSONB grande, detalle interno).
3. **Semántica de errores**: nueva `NotFoundError` → handler HTTP 404
   (main.py). Los 7 raises "no existe" de los servicios migraron de
   `NarrativeStateError` (422) a `NotFoundError` (404); los "no existe"
   pasan a ser 404 y las puertas de estado siguen siendo 422. Handler
   previos (502/503/504/500/422) sin cambios.
4. **Límite transaccional**: en CRUD el router es el límite (los
   repositorios solo hacen flush → router hace commit); en los flujos LLM
   el commit sigue siendo del servicio (transacción atómica interna).
5. **Petición abierta para el LLM**: `develop`/`approve-narrative` son
   síncronos (async real, verificado: httpx.AsyncClient en todos los
   métodos); el timeout del provider es de la fase de lectura del cliente
   httpx (capítulo completo ~9,2 min medidos con qwen-local en CPU, 550 s);
   uvicorn no corta la conexión y el timeout del cliente debe ser igual o
   mayor que el del provider. Valor original: 1800 s; **reducido a 1000 s
   por decisión del usuario** (sigue dando margen ×1,8 sobre los 550 s
   medidos) con `LLM_TIMEOUT` y la constante de módulo del provider
   sincronizadas. Descartado 202+worker para esta fase (single-user local).
6. **409 por duplicado de nombre en el catálogo**: `POST /characters` y
   `POST /locations` traducen a 409 exclusivamente las violaciones de sus
   índices funcionales únicos (`uq_characters_series_name`,
   `uq_locations_series_name`) sobre `(series_id, lower(name))`
   (comprobación por `constraint_name` con fallback de texto del mensaje
   vía helper compartido `_is_unique_violation(exc, constraint)`;
   verificación unitaria del helper con FK/otra restricción → no se
   traducen). Cualquier otro `IntegrityError` se propaga (500), con
   rollback de la sesión en todos los casos (la sesión queda utilizable).
   Characters se autorizó primero; locations se añadieron después por
   decisión del usuario (comportamiento idéntico).
7. **Lectura anidada**: `GET /chapters/{id}/structure` devuelve el árbol
   completo escenas+beats para la revisión humana (relaciones
   `lazy="selectin"` en cadena, coste nulo); `GET /scenes/{id}/full` ídem
   por escena. Revisiones por escena/beat separadas con los endpoints de
   lista plana.
8. **Endpoint mutante de sondeo**: `POST /generations/{id}/poll` (no GET)
   porque muta el estado del intento; sin worker en background (deuda
   declarada para el worker).

**Motivo.** Exponer el motor narrativo/audiovisual sin duplicar lógica de
negocio ni contratos; errores REST correctos (404 vs 422 vs 409) para que el
frontend distinga "no existe" de "estado incompatible" de "duplicado".

**Alternativas descartadas.** Reutilizar `ChapterStructure` del parser como
salida HTTP (referencias por nombre, sin estados ni IDs — contratos con
garantías distintas); 202+background para develop (infraestructura de tareas
que el MVP local no necesita; queda registrada como opción futura);
traducir cualquier IntegrityError a 409 (ocultaría fallos de FK/CHECK).

**Consecuencias.** Escritura de imágenes en disco dentro del flujo async
aceptada como deuda (milisegundos por PNG, decisión del usuario); middleware
HTTP de correlación de DEC-041 implementado (cid por petición generado antes
de resolverla, cabecera `X-Correlation-ID`, log DEBUG `http.access` sin
payloads y `reset_context` al cerrar); la suite de API
usa `FakeProvider`/`FakeBridge` conforme a los contratos reales (el fake
violó una vez el contrato de `get_history` y el test lo cazó: señal de que
los fakes deben replicar los contratos, no solo las formas).


---

## DEC-044 Plan de desarrollo actualizado: fase prioritaria de planificación narrativa automatizada [APROBADA — decisión del usuario; plan incorporado a SPEC §8, sin implementación todavía]

**Decisión.** Se incorpora al plan la fase prioritaria **sistema de
planificación narrativa automatizada** (SPEC §8.2, subfases A-F), situada
ANTES del worker de ComfyUI y de otras automatizaciones. Principio aprobado:
el LLM construye y planifica el contenido narrativo a partir de una idea,
temática o brief; el usuario no diseña manualmente biblia, series,
personajes, conflictos ni temporadas; el backend valida contratos, reglas y
referencias antes de persistir. Subfases: A) definición de serie generada por
LLM (biblia estructurada, contrato JSON, versionado de revisiones; la
generación de ideas desde cero queda como capacidad adicional posible, NO
asumida); B) PlanningService (arco y outline de temporada, títulos/loglines,
clímax/desenlace, `max_chapters_per_season`, coherencia con la definición,
creación automática de capítulos `planned`); C) versionado de definición y
planificaciones con vínculo capítulo↔versión y sin sobrescrituras silenciosas
(R1.3/R1.4 vigentes); D) integración en ContextBuilder/ChapterService
respetando logline y posición en el arco, sin duplicar responsabilidades; E)
propuestas de eventos separadas de eventos oficiales (aceptadas → oficiales
al aprobar; corresponde a `event_proposals`); F) revisión de la API
(redundantes vs. necesarios, operaciones que coordinen servicios, sin
eliminaciones sin justificar).

**Reordenación de prioridades.** Tras completar y verificar §8.2: worker
independiente de ComfyUI y polling automático (§8.3). Quedan como capacidades
futuras sin dependencia demostrada (§8.4): RAG, vídeo (OPEN-05), consistencia
visual avanzada (OPEN-04), multiagente.

**Ubicación del plan.** El plan no tenía ubicación única (disperso entre SPEC
§6, RULES §8 e history/): se resuelve sin crear documento nuevo declarando
SPEC §8 como ubicación única del plan vigente (spec = documento contenedor de
arquitectura y plan; history conserva los informes de hitos ejecutados;
RULES §8 conserva el índice de pendientes con referencia a §8.2). No existe
roadmap paralelo.

**Registro de pendientes.** Se registran OPEN-07..OPEN-14 (entrada mínima del
usuario, ideas desde cero, outline completo previo al primer capítulo,
desenlace global de serie, estrategia de versionado de definición,
tratamiento de capítulos desarrollados/aprobados al replanificar, gestión de
propuestas rechazadas, operaciones con aprobación humana). Son decisiones
abiertas: no se cierra ninguna ni se convierte en regla aprobada.

**Motivo.** La automatización es la característica principal del producto; el
estado actual exige crear manualmente la estructura antes de poder desarrollar
capítulos, lo que limita el valor del motor ya implementado.

**Alternativas descartadas.** Documento de roadmap separado (rompería la
regla de no crear documentos paralelos y duplicaría trazabilidad); renumerar
los hitos M5+ para esta fase (prohibido hasta tener paquete aprobado con
alcance y pruebas); incluir RAG/vídeo/multiagente en la fase (sin dependencia
demostrada).

**Consecuencias.** Ningún cambio de código, esquemas, endpoints ni migraciones
en esta decisión (solo documental). Las entidades/contratos que la fase
necesite (definición de serie versionada, versiones de planificación,
propuestas de eventos) NO existen todavía y no se documentan como modelo de
datos vigente; se definirán al implementar cada subfase con su paquete
aprobado. La suite reportada (127 tests) corresponde al estado verificado
tras la corrección autorizada de 2 defectos que aparecieron en el working
tree sin commitear (await eliminado en chapters.py ×2; return con cuerpo en
endpoint 204; colon inválido en seasons.py detectado después). Los cambios
benignos de formato/renombrado presentes en el working tree se conservan.


---

## DEC-045 Resolución del paquete de decisiones PL-0 (OPEN-01, 02, 07..14) [APROBADA — decisión del usuario; sin implementación todavía]

**Decisiones registradas** (9, cierran todas las pendientes de la fase de
planificación salvo OPEN-03):

1. **OPEN-07 — Entrada del usuario: brief opcional.** El campo de entrada para
   generar la definición de serie es nullable. Alternativa descartada: brief
   obligatorio (limitaría la automatización). Consecuencia: las validaciones de
   entrada y el prompt deben manejar ausencia de brief.
2. **OPEN-08 — Ideas desde cero: sí.** El sistema puede generar la definición
   sin brief: el LLM propone la serie completa. Alternativa descartada: exigir
   brief siempre. Consecuencia: menor control editorial en ese modo; se combina
   con 1 (mismo contrato de entrada con campo opcional).
3. **OPEN-09 — Planificación completa antes del primer capítulo.** Puerta de
   desarrollo: una temporada no puede desarrollar su primer capítulo sin
   planificación de temporada completa y aprobada (mecánica en PL-B1/D1).
   Alternativa descartada: permitir desarrollo con outline parcial (riesgo de
   arco incoherente). Refuerza R1.
4. **OPEN-10 — Desenlace global: definido desde el principio.** La definición
   de serie incluye el desenlace global (campo del contrato de PL-A1) para que
   toda la planificación se derive de él. Alternativa descartada: desenlace
   solo por temporada (perdería la dirección de largo plazo).
5. **OPEN-11 (+OPEN-01) — Versionado: tablas independientes.** Tablas
   append-only separadas para definiciones de serie y planificaciones de
   temporada, con versión activa y vínculo capítulo↔versión. Alternativas
   descartadas: JSONB + tabla de versiones (consultas complejas) y reemplazo
   directo sin versiones (viola R1.3). Consecuencia: migraciones nuevas en
   PL-C1; PL-A1/PL-B1 persistirán ya en el esquema versionado para evitar
   re-trabajo.
6. **OPEN-02 — Capítulos por temporada: 20 por defecto, configurable** por
   serie vía `max_chapters_per_season` (nullable = default 20). Alternativa
   descartada: exigir el límite por serie. Refuerza R1.2.
7. **OPEN-14 — Aprobación humana: definición y planificación.** La definición
   de serie y la planificación de temporada requieren aprobación humana
   explícita (estados propuesto/aprobado en sus versiones); develop y poll
   siguen siendo operaciones automáticas; approve-narrative y approve/reject
   de generations ya son humanos. Alternativa descartada: aprobación solo de
   capítulos (la deriva narrativa nacería aguas arriba). Consecuencia: los
   endpoints de generación de definición y plan deben exponer aceptación/
   regeneración.
8. **OPEN-12 — Regeneración del plan: reorganizar capítulos no desarrollados.**
   Al regenerar una planificación, los capítulos en `planned` se reorganizan
   (recreados desde la nueva versión); los desarrollados/aprobados quedan
   anclados a su versión original sin modificación (R1.4 vigente).
   Alternativa descartada: solo avisos sin reorganización (obligaría al
   frontend a orquestar el borrado/recreo).
9. **OPEN-13 — Eventos rechazados: conservar estado y motivo.** Las propuestas
   de eventos rechazadas se persisten con su estado (accepted/rejected/pending)
   y los motivos de rechazo (auditoría del LLM). Alternativa descartada:
   descartarlas (estado actual: solo warnings efímeros). Consecuencia: la tabla
   `event_proposals` de PL-E1 almacena también las rechazadas.

**Motivo.** PL-0 aprobado como paquete de decisiones previas a la
implementación (análisis A-F, DEC-044): los contratos y la persistencia de
PL-A1/PL-B1 dependían de estas decisiones.

**Consecuencias.** Ningún cambio de código en esta decisión (solo documental);
las reglas afectadas (R1.2, R1.3, R6.2/6.3) pasan de [PENDIENTE] a
[OBJETIVO] con mecanismos definidos; OPEN-03 (re-apertura de capítulos
aprobados) sigue abierta y fuera de la fase; los detalles de mecanización
(estados exactos, campos de las tablas versionadas, puertas) se definen en los
paquetes PL-A1..E1 al implementarlos, no aquí.


---

## DEC-046 PL-A1: definición de serie generada por LLM con versionado y aprobación humana [APROBADA — decisión del usuario, implementada]

**Implementación.** `SeriesService.generate_definition(series_id?, brief?,
hints?)`: el LLM propone una definición completa (contrato
`series.schema.json` + parser `series_parser.py`, estricto y con unicidad
case-insensitive de nombres del catálogo) y se registra como nueva versión
append-only en `series_definitions` (migración 0009) con estado `proposed` y
la entrada (brief/hints) congelada para trazabilidad; si la serie no existe
se crea con el título propuesto (micro-decisión aprobada: generación desde
cero). `approve_definition(definition_id)`: requiere estado `proposed`,
materializa `main_characters`/`main_locations` como filas reales (existentes
case-insensitive → update de description/appearance con log; nuevos →
create) y sincroniza `series.bible` con los campos narrativos planos
(premise/genre/tone/universe/central_conflict/narrative_direction/endgame —
el catálogo son filas, no parte de la biblia); demota la versión aprobada
previa a `superseded`. `num_predict` de esta llamada: 8192 (definición
completa medida: ~6 min, 6 personajes + 5 ubicaciones). El PATCH manual de
`series.bible` genera una versión `source='manual'`, `status='approved'`
directamente (decisión del usuario en PL-A1: el PATCH manual también
versiona) y demota la activa. Endpoints: `POST /series/generate`,
`POST /series/{sid}/definitions/generate`,
`POST /series/{sid}/definitions/{vid}/approve`,
`GET /series/{sid}/definitions`, `GET /series/{sid}/definitions/{vid}`.

**Motivo.** Primera subfase del plan §8.2-A: el usuario no debe diseñar la
biblia manualmente; el LLM propone y el backend valida (R5.1: el LLM nunca
toca la BD — solo versiones propuestas; nada se materializa sin aprobación
humana, DEC-045).

**Alternativas descartadas.** Materializar catálogo en generate (rompería
R5.1/OPEN-14); versionado con JSONB+tabla de versiones (descartado en
DEC-045); bible sincronizada con el payload completo (el contexto del LLM
mostraría el catálogo dos veces).

**Consecuencias.** 16 tablas; refactor de infraestructura de tests: fixtures
compartidas movidas a `tests/conftest.py` (la importación de fixtures entre
módulos de test no es soportada por pytest); los PATCH manuales y las
definiciones aprobadas comparten el esquema versionado — la versión activa
es siempre la última `approved` sea cual sea su `source`; la puerta
desarrollo→planning completa (OPEN-09) queda para PL-B1; aplicar la migración
0009 a la BD de desarrollo quedó pendiente de autorización
(`test_alembic_baseline` lo exige).


---

## DEC-047 Protección de integridad de la versión activa de definición [APROBADA — decisión del usuario, implementada; originada en su revisión del repositorio]

**Hallazgos verificados (confirmados empíricamente).** (1) `active_version()`
sin ORDER BY devolvía una approved arbitraria si el invariante se rompía;
(2) `supersede_active()` demotaba una sola versión, perpetuando el estado
corrupto; (3) la corrupción era posible por doble aprobación concurrente
(ambas transacciones hacen supersede antes de aprobar) — el invariante era
solo convención de código, sin garantía de BD.

**Decisiones del usuario.** `active_version()` y la semántica de
`supersede_active()` (demota la aprobada anterior ANTES de aprobar la nueva)
se mantienen tal cual; sin mecanismos adicionales de concurrencia/bloqueos/
recuperación; IntegrityError → rollback + error controlado. La garantía se
traslada a PostgreSQL con un **índice único parcial** `uq_series_definitions_active`
sobre `(series_id) WHERE status = 'approved'` (enmienda de la migración 0009,
no aplicada aún en ninguna BD persistente).

**Errores encontrados durante la corrección (depuración con script temporal
en el proyecto, borrado al terminar).**
1. **`log_event` con campo `name`**: `name` es atributo reservado de
   LogRecord → KeyError al crear el record. Bajo pytest estaba enmascarado
   (el logger INFO no está habilitado → el record ni se crea); en producción
   rompía el approve de una versión con catálogo ya existente. Corregido:
   `catalog_name` (misma convención que DEC-041 con `proposed_name`).
2. **Acceso a `row.*` tras rollback**: el rollback expira la fila fallida
   (su estado pendiente se descarta con la transacción) → `row.id` en
   `tx_rollback` disparaba carga lazy síncrona → MissingGreenlet que
   sustituía al IntegrityError controlado. Corregido: usar el parámetro del
   método (`definition_id`), nunca atributos de la fila tras rollback.

**Consecuencias.** El doble-approve concurrente ahora falla con IntegrityError
→ rollback → NarrativeStateError (422) controlada, y la BD nunca queda con dos
activas; los métodos del repositorio documentan que ASUMEN el invariante que
el índice garantiza; lección de depuración incorporada: pytest enmascara
fallos de logging por nivel, y los ids para el log de rollback deben
capturarse como parámetros, no de la fila fallida.


---

## DEC-048 Inmutabilidad de la identidad narrativa tras aprobar la definición [APROBADA — decisión del usuario, implementada; sustituye en este punto a la "reglas de reemplazo" de DEC-046]

**Decisión.** Una vez aprobada la definición de una serie, su identidad
narrativa queda congelada durante toda la vida de la serie: (1) no se puede
generar ni aprobar una nueva definición para esa serie (incluidas versiones
propuestas huérfanas previas a la aprobación); (2) no se puede modificar
manualmente su bible mediante PATCH; (3) no se puede cambiar dirección
narrativa, tono, universo o conflicto central por ninguna vía. **La
distinción clave del usuario**: congelar la IDENTIDAD no congela la HISTORIA
— siguen operando los acontecimientos, el desarrollo de personajes, las
relaciones, las ubicaciones y los capítulos planificados; lo que se impide
es que el sistema cambie arbitrariamente las reglas narrativas que dan
coherencia a la serie. `name` y `max_chapters_per_season` no forman parte de
la identidad narrativa: su PATCH sigue permitido.

**Implementación.** Guard `_assert_identity_not_frozen` en `SeriesService`
(422 vía `NarrativeStateError` cuando existe versión aprobada activa):
aplicado en `generate_definition` (serie existente), `approve_definition`
(el primer approve es el que activa el freeze) y `PATCH /series` cuando el
body incluye `bible` (router). `POST /series/generate` (serie nueva desde
cero) no se ve afectado.

**Consecuencias.** El ciclo propuesto→aprobado solo ocurre una vez por serie
(aprobar v1 congela; versiones propuestas pre-aprobación quedan huérfanas y
no aprobables); el PATCH manual de bible solo es posible ANTES de la primera
aprobación (y de hecho la congela al crear su versión manual approved); el
versionado conserva valor de trazabilidad/historial. Reglas afectadas: R1.5
nueva en RULES. No se han tocado (quedan fuera de esta decisión): DELETE de
serie/temporadas/capítulos (hallazgo del DELETE destructivo sigue abierto) y
limpieza de PNG huérfanos.


---

## DEC-049 Eliminación de SeriesDefinition: propuestas sin estado, solo se persiste lo aprobado [APROBADA — decisión del usuario, implementada; sustituye el versionado de DEC-045 y la persistencia de propuestas de DEC-046/047]

**Decisión.** Las propuestas generadas por el LLM NO se persisten en
PostgreSQL. Flujo definitivo: (1) brief opcional o idea desde cero; (2) el
LLM genera la propuesta estructurada; (3) el backend la valida (parser +
SERIES_DEFINITION_SCHEMA) y la devuelve al frontend, que la retiene para
revisión; (4) rechazada → descartada sin rastro; (5) aprobada → el frontend
la envía de vuelta; (6) el backend REVALIDA y, si es conforme, crea la serie
con su bible y materializa personajes/ubicaciones en UNA transacción
(rollback total). Solo se persiste lo aprobado; sin propuestas rechazadas ni
historial.

**Contratos.** `POST /series/generate` (propuesta stateless, SeriesProposalOut)
y `POST /series/define` (aprobación creadora, SeriesApprovalIn →
SeriesCreatedOut 201, /define). Los 5 endpoints versionados de PL-A1
desaparecen. La biblia es **write-once** (DEC-048/R1.5): PATCH con bible → 422
para toda serie; name/max_chapters_per_season editables. La serie nace
congelada cuando se crea vía propuesta aprobada (y la creada manualmente
también tiene biblia write-once).

**Eliminado.** Modelo `SeriesDefinition`, repositorio y clase base
(`next_version_number`/`active_version`/`supersede_active`), estados
proposed/approved/superseded, versionado, índice parcial único (DEC-047) y
constraints asociados; migración compensatoria **0010** (DROP TABLE,
compensatoria de 0009 que ya estaba aplicada; 0 filas en desarrollo, sin
pérdida de datos; el archivo 0009 permanece en el historial). Conservados
porque sirven al flujo nuevo: `series.schema.json`, `series_parser.py`
(ahora valida DOS veces: generar y aprobar), `OllamaProvider.
generate_series_definition` y el prompt builder.

**Motivo.** El usuario revisó el diseño PL-A1 y lo simplificó: guardar
propuestas (y sus versiones/estados) era persistencia de material no
aprobado; el frontend puede retener la propuesta temporal y el backend solo
necesita validar. Menos tablas, menos estados, misma garantía de identidad
congelada desde la creación.

**Alternativas descartadas.** Tabla 1:1 sin versiones (approved_at) — aún
persistía propuestas y necesitaba el ciclo de reemplazo; marcador
`identity_frozen` con series manuales mutables — bifurcaba el freeze.

**Consecuencias.** Vuelta a 15 tablas; el brief de las propuestas rechazadas
no deja trazabilidad en BD (decisión); DEC-047 queda obsoleta (índice
eliminado con la tabla); la creación manual con bible errónea solo se
corrige recreando la serie (write-once, decisión explícita); test de rollback
de la aprobación añadido (fallo inyectado a mitad de transacción → 0 filas).


---

## DEC-050 Planificaciones sin estado y regeneración adaptada; PL-C1 absorbida por PL-B1 [APROBADA — decisión del usuario; actualización documental, sin implementación]

**Decisiones aprobadas.**
1. **Propuestas de temporada con el mismo principio que las series
   (DEC-049)**: el LLM genera la propuesta de planificación; el usuario la
   revisa; rechazada → descartada sin rastro; aprobada → se persiste el plan.
   Sin propuestas pendientes/rechazadas persistidas ni historial.
2. **Regeneración de una planificación aprobada**: (a) el LLM recibe como
   contexto el contenido ya desarrollado y aprobado; (b) la nueva propuesta
   se adapta a ese contenido y respeta la continuidad narrativa; (c) los
   capítulos y contenidos ya aprobados permanecen intactos; (d) la nueva
   propuesta puede reorganizar o sustituir SOLO la planificación futura no
   desarrollada; (e) requiere aprobación humana antes de sustituir la
   vigente; (f) nunca modifica automáticamente contenido aprobado.
   Principio rector: la continuidad narrativa y el contenido aprobado tienen
   prioridad sobre la nueva planificación.
3. **PL-C1 deja de ser fase independiente**: la gestión de una nueva
   planificación aprobada y la adaptación de la planificación futura forman
   parte de PL-B1. No se implementa un sistema de versionado para conservar
   propuestas rechazadas o sustituidas. Secuencia PL: A→B→D→E→F.

**Trazabilidad plan→capítulo — no decidida (OPEN-15).** Análisis presentado
al usuario, sin decisión: (a) no añadir nada — `chapter.logline` congela el
encargo planificado en el momento de crear el capítulo y R1.4 impide que la
regeneración lo toque (traza implícita, débil: no identifica el plan de
origen); (b) referencia mínima `planning_id` FK nullable a la planificación
aprobada que lo originó (una columna, sin tablas de versiones — requiere que
el almacenamiento de planes permita saber cuál fue el plan vigente en cada
momento); (c) snapshot JSONB del plan en cada capítulo (pesado, descartado
como primera opción). La decisión se tomará en PL-B1 al definir el
almacenamiento de planes.

**Simplificaciones registradas.** DEC-045 punto 5 (versionado en tablas
independientes para definiciones y planificaciones): la parte de definiciones
ya quedó sin efecto con DEC-049; la de planificaciones queda sustituida por
el almacenamiento mínimo que PL-B1 proponga (sin versionado de propuestas).
OPEN-11 queda absorbida por OPEN-15 para el aspecto de planificaciones.
R1.3/R1.4 actualizadas en RULES; nueva R1.6 (regeneración adaptada).

**Consecuencias.** PL-B1 es ahora el paquete más grande del plan (almacena:
generación stateless, aprobación persistente, creación de capítulos planned,
regeneración con contexto aprobado, protección de lo aprobado y la
decisión OPEN-15 sobre trazabilidad); ningún cambio de código, modelos,
esquemas ni migraciones en esta decisión (solo documental).


---

## DEC-051 Serie completamente inmutable: sin operación de actualización [APROBADA — decisión del usuario, implementada; sustituye el matiz "name/max_chapters editables" de DEC-048/049]

**Decisión.** Una serie es completamente inmutable desde su creación: no se
puede modificar `name`, `bible` ni `max_chapters_per_season`, ni en series
creadas manualmente ni en las generadas por LLM y aprobadas. **No existe
operación de actualización de series**: el endpoint `PATCH /series/{id}` se
elimina (un PATCH sobre la ruta responde 405), junto con `SeriesUpdateIn` y
`SeriesRepository.update()` (único consumidor: el PATCH eliminado). Se
conservan creación manual, generación de propuestas, aprobación, consulta y
listado; `DELETE` no se toca (destrucción ≠ modificación; su riesgo sigue
registrado aparte).

**Motivo.** Coherencia con la inmutabilidad de la identidad narrativa
(DEC-048/R1.5): distinguir campos "no narrativos" editables introducía una
excepción sin valor de producto y una puerta de divergencia entre lo
aprobado y lo persistido.

**Alternativa descartada.** Mantener PATCH solo para name/max_chapters
(permitía retitular tras aprobar, contradiciendo la inmutabilidad total).

**Consecuencias.** Una errata en el name solo se corrige recreando la serie
(decisión explícita del usuario); sin migraciones (no hay cambio de
esquema); R1.5 en RULES pasa a "serie inmutable en su totalidad"; la
secuencia PL-B1 no se ve afectada (la regeneración de planes no toca la
entidad Series).


---

## DEC-052 Capítulos dinámicos sin logline y eventos solo tras la aprobación narrativa [APROBADA — decisión del usuario, implementada; sustituye DEC-031/033 (eventos en develop), PL-E1/event_proposals (flujo stateless) y OPEN-13 (rechazadas conservadas)]

**Decisiones aprobadas.**
1. **Desarrollo de capítulos dinámico**: el LLM recibe biblia, resumen
   acumulado, personajes y ubicaciones existentes y el contexto histórico
   (resúmenes de capítulos anteriores; el arco de temporada llegará con
   PL-B1), con libertad creativa total para los acontecimientos — restringido
   a NO crear personajes ni ubicaciones nuevos. El concepto de `logline`
   desaparece de generación, planificación y modelo (migración 0011: DROP
   COLUMN, 4 valores de prueba perdidos con confirmación del usuario). El
   título se genera como parte del desarrollo (ya existía).
2. **Eventos: validación en develop, persistencia en approve.**
   - `WorldStateService.validate_proposals`: comprueba referencias; si una
     propuesta contiene un personaje/ubicación inexistente se descarta con
     un log simple y el proceso continúa. Sin estructuras de informe.
   - `develop_chapter` NO persiste eventos: devuelve las propuestas válidas
     en la respuesta (el frontend las retiene — stateless, como series y
     planes).
   - `approve_narrative(chapter_id, proposals?)`: revalida (el catálogo pudo
     cambiar), materializa los eventos oficiales y DESPUÉS congela snapshot
     y resumen rodante (que se derivan de esos eventos). Body opcional:
     aprobar sin propuestas = capítulo sin eventos.
3. **Fuera `EventRejection` y `EventsPersistenceResult`** (no se devuelve
   informe de aceptación/rechazo, no se persisten rechazadas — sustituye
   OPEN-13). `freeze_chapter_state` y `update_rolling_summary` no cambian
   (leen los eventos ya creados en la misma transacción de aprobación).

**Motivo.** Coherencia con DEC-049: solo lo aprobado se persiste; el
desarrollo no debe anticipar el estado oficial de la serie. La continuidad
viene de los resúmenes (DEC-021 gana rol) y del arco (PL-B1).

**Consecuencias.** Las propuestas retenidas por el frontend pueden perderse
→ aprobar sin eventos (o no poder aprobar con eventos); la revalidación en
approve descarta propuestas cuyas referencias dejaron de existir; el prompt
de desarrollo ya no contiene la sección LOGLINE e incorpora restricciones
explícitas de no-creación; PL-B1 ajusta su diseño (planifica con
number+title, sin loglines; el arco entra en el contexto del develop);
R6/RULES y SPEC actualizados; `test_alembic_baseline` head → 0011.


---

## DEC-053 PL-B1: planificación = arco de temporada; desarrollo dinámico de capítulos [APROBADA — decisión del usuario, implementada; simplifica PL-B1 y disuelve OPEN-15]

**Decisiones aprobadas.**
1. **La planificación de temporada es EXCLUSIVAMENTE su arco narrativo**
   (`premise`/`climax`/`resolution`, PLANNING_SCHEMA + `planning_parser`).
   El LLM NO genera lista de capítulos: títulos y números pertenecen al
   desarrollo dinámico. Servicios renombrados con coherencia de entidad:
   `SeasonService` (antes PlanningService).
2. **Flujo stateless** (DEC-049/050 aplicado): `generate_season_plan`
   devuelve la propuesta sin persistir; `approve_season_plan` la revalida y
   persiste en `seasons.arc` (columna JSONB nueva, migración 0012) en una
   transacción. La regeneración usa el contexto del contenido ya
   desarrollado (R1.6) y el arco vigente solo se sustituye con aprobación
   humana.
3. **Desarrollo dinámico**: `ChapterService.develop_next_chapter(season_id)`
   crea el capítulo siguiente (número automático, título del LLM) y lo
   desarrolla. El contexto del develop incluye `season_arc` (build_chapter_context
   ampliado): el LLM decide qué sucede a continuación bajo el arco, la
   biblia y la continuidad.
4. **Puerta (OPEN-09/R1.6)**: `develop_chapter` y `develop_next_chapter`
   exigen arco aprobado (422 si `seasons.arc IS NULL`).
5. **Sin `planned` anticipados**: PlanningService ya no crea ni sustituye
   capítulos planificados; el CRUD manual de capítulos se conserva.

**Eliminado del diseño anterior.** `chapters[]` del contrato de
planificación, numeración anticipada, validación de colisiones de capítulos
planificados, creación anticipada de `planned` y su sustitución en la
regeneración.

**OPEN-15 disuelta.** Con arco-sin-capítulos no hay lista que trazar: la
procedencia plan→capítulo deja de tener objeto (el único vínculo es que el
capítulo se desarrolló bajo el arco vigente). Queda documentada como
disuelta por diseño, no como decisión de traza.

**Consecuencias.** PL-D1 queda absorbida en su mayor parte (el arco ya está
en el contexto del develop; queda pulir posición/gancho si procede);
`SeasonPlanOut` expone `{season_id, arc}`; los desarrollados siguen
inmutables en regeneración (R1.6); suite adaptada: los develops de pruebas
siembran arco (h3_2/h3_3/open06) o lo aprueban vía API (test_api, la
aprobación no llama al LLM); num_predict del arco: 1024 (salida corta).


---

## DEC-054 PL-F1: simplificación de la API y protección de la integridad histórica [APROBADA — decisión del usuario, implementada]

**Eliminado.**
1. `POST /seasons/{sid}/chapters` (creación manual de capítulos): solo
   generaba un registro vacío sin contenido narrativo; los capítulos nacen
   por desarrollo dinámico (`develop_next_chapter`). Con ello fuera,
   `ChapterIn` desaparece. **Se conserva `POST /chapters/{id}/develop` como
   vía de reintento**: `develop_next_chapter` confirma el capítulo `planned`
   ANTES de llamar al LLM, así que un fallo de LLM deja un capítulo real
   `planned` y el endpoint lo desarrolla sin crear otro.
2. `GET /scenes/{id}/full`: duplicado exacto (subconjunto) de
   `GET /chapters/{id}/structure`; `SceneWithBeatsOut` se conserva (lo usa
   la estructura del capítulo).
3. `CharacterRepository.delete` / `LocationRepository.delete` (ABC+impl)
   y `SeasonService.series_repo` (dependencia muerta de la auditoría).

**Protecciones de integridad histórica (409 Conflict controlado).**
- `DELETE /characters/{id}` y `DELETE /locations/{id}`: siempre 409 — el
  catálogo forma parte de la identidad de la serie y sus entidades pueden
  estar enlazadas a beats, eventos y capítulos aprobados cuyas relaciones
  históricas deben conservarse. Sin borrado lógico (decisión del usuario).
- `DELETE /chapters/{id}`: 409 si `narrative_status != 'planned'` (solo los
  residuos de develop fallido son eliminables).
- `DELETE /seasons/{id}`: 409 si la temporada tiene capítulos no-`planned`
  (arrastraría escenas, beats, generaciones y resumen rodante).
- `DELETE /series/{id}`: 409 si alguna temporada tiene capítulos no-`planned`
  (regla simple: sin marcador nuevo; series con solo catálogo/plantillas
  siguen siendo eliminables como limpieza — decisión del usuario).
- Los archivos PNG de `backend/generated/` siguen quedando huérfanos si se
  borran filas de generations (limitación conocida, fuera de F1).

**Limitación funcional documentada.** No existe mecanismo para incorporar
personajes o ubicaciones a mitad de serie: el catálogo se materializa con
la definición aprobada y el LLM solo usa entidades existentes (las
propuestas que referencien entidades inexistentes se descartan, DEC-052).

**Motivo.** Quitar operaciones que ya no tienen sentido (creación manual
sin contenido, árbol duplicado de escenas), evitar duplicidad y proteger el
contenido histórico de borrados en cascada silenciosos.

**Consecuencias.** API: 46 → 44 rutas; `PATCH` de series ya no existía
(405, DEC-051); la puerta de reintento queda documentada y testeada (fallo
de LLM → capítulo planned → retry con 200); R1.5/1bis en RULES extendida al
catálogo; los tests de flujo pasan a obtener capítulos vía develop-next.


---

## DEC-055 Flujo atómico de desarrollo de capítulos: fuera el reintento por chapter_id [APROBADA — decisión del usuario, implementada; sustituye la vía de reintento de DEC-054]

**Decisión.** La creación y el desarrollo de un capítulo se unifican en UN
flujo atómico basado en `season_id` (`ChapterService.develop_next_chapter`,
nombre conservado). Orden: temporada leída UNA vez (existencia + puerta de
arco) → contexto del próximo capítulo (`build_next_chapter_context(season)`:
número calculado como max+1, capítulos previos por resúmenes, arco, biblia,
catálogo, rolling, snapshot) → prompt → LLM (validado por el provider con el
parser) → UNA transacción: crear capítulo (nace `planned`, default del
modelo), flush del id, `_persist_structure`, `validate_proposals`,
transición a `narrative_complete`, commit. **`develop_chapter(chapter_id)` y
su endpoint `POST /chapters/{id}/develop` se eliminan**: ya no existen
capítulos `planned` persistentes que reintentar. `'planned'` sigue siendo
estado válido del modelo (CHECK y defaults intactos): nace dentro de la
transacción y avanza a su estado final en el mismo commit.

**Eliminada la asimetría de numeración.** Antes, un fallo del LLM dejaba un
capítulo `planned` vacío que consumía su número; ahora un fallo del LLM no
deja filas ni consume número — el reintento es volver a llamar al endpoint
`/develop-next`, que reutiliza el número naturalmente.

**Concurrencia.** Dos peticiones simultáneas sobre la misma temporada
pueden calcular el mismo número: la segunda choca con
`uq_chapters_season_number` → nueva `ConflictError` → **409** con mensaje de
reintento (antes: IntegrityError sin handler → 500).

**Consecuencias.** API: 43 rutas; el guard de DELETE de capítulo simplifica
su mensaje (la rama `planned` ya no ocurre en la práctica; la condición se
conserva por futuro-prueba); R1.7 en RULES actualizada (fuera la vía de
reintento; fallo no consume número); los tests de develop migran al flujo
único (h3_2: 20, h3_3: 10, h3_4: 23, open06: 6 — los seeds repo-level se
conservan como anclas FK); `build_chapter_context` eliminado (los 2 tests de
contexto migran a la nueva firma).


---

## DEC-056 ComfyUI remoto (RunPod Secure Cloud): auth opcional, timeouts por entorno y valores de workflow directos [APROBADA — decisión del usuario, implementada]

**Decisión.** La integración con ComfyUI pasa a soportar una instancia
remota sin cambiar su arquitectura (el bridge ya habla la API HTTP estándar
de ComfyUI: /prompt, /history/{id}, /view — sin asumir nada del sistema de
ficheros remoto). Cambios:
1. **Cabecera de autenticación opcional**: `comfy_auth_header` en Settings
   (formato "Nombre: valor", p.ej. "Authorization: Bearer <key>"), enviada
   en las 3 llamadas del bridge; None = comportamiento local intacto.
   Formato flexible para cubrir el esquema de auth del proxy de RunPod sin
   acoplar el código a él.
2. **Timeouts por llamada en Settings** (`comfy_submit_timeout` 60 /
   `comfy_history_timeout` 30 / `comfy_output_timeout` 120 — antes
   literales en el bridge), ajustables a la latencia del proxy.
3. **Errores 401/403 con pista específica** (`ComfyUIResponseError` +
   "credenciales de acceso rechazadas... revise COMFY_AUTH_HEADER") — antes
   cualquier non-200 daba mensaje genérico.
4. **Los `#REFACTORIZAR` del bridge se resuelven**: las properties
   `prompt_token_limit`/`default_negative` desaparecen; los consumidores leen
   `bridge.config.prompt_token_limit` (WorkflowConfig) e importan
   `DEFAULT_NEGATIVE` directamente.
5. **RunPod Serverless descartado** para esta fase: su API de jobs es otro
   protocolo y el modelo `Generation` (prompt_id de ComfyUI, ciclo de
   estados propio) no encajaría sin rehacer el ciclo de vida. El pod se usa
   siempre encendido con la API HTTP de ComfyUI expuesta.
6. **Workflow del pod**: `WORKFLOW_PATH` ya es env-configurable; si el pod
   usa otros modelos se crea un workflow JSON propio sin tocar código
   (pendiente de conocer el contenido real del pod).

**Motivo.** Conectar el backend con ComfyUI en RunPod Secure Cloud cambiando
solo configuración y transporte.

**Consecuencias.** Sin migraciones; defaults = literales anteriores (golden
test ampliado); 6 tests nuevos (URL HTTPS, cabecera en las 3 llamadas,
sin-auth por defecto, timeouts, 401/403); los archivos PNG siguen
descargándose a `backend/generated/` local; los marcadores
`#REFACTORIZAR` quedan resueltos y trazados aquí.


---

## DEC-057 Workflow Flux3 Klein: sin prompt negativo, prosa natural e inyección por campo [APROBADA — decisión del usuario, implementada]

**Decisión.** El workflow de producción cambia a **Flux3 Klein** 
(`flux3_klein_base_int8_t2i.json`, exportado en formato API desde ComfyUI — 
el archivo en formato UI que el usuario colocó no es consumible por el 
bridge, que espera dict por node id con `class_type`/`inputs`; `prueba_1.json`
se elimina). Cambios:
1. **`WorkflowConfig` con defaults Flux3**: `positive_node_id="28"` 
   (PrimitiveStringMultiline), `negative_node_id=None` (**FLUX no usa prompt
   negativo** — el nodo 128:105 queda vacío por diseño del workflow, sin
   inyección), `seed_node_id="128:107"` (KSampler del subgraph aplanado),
   `prompt_token_limit=None` (**FLUX usa T5: prosa larga sin límite**; el
   límite 77 de CLIP de SD1.5 ya no aplica) y nuevo campo `prompt_field`
   (`"value"`: el prompt ya no se inyecta siempre en `inputs.text`).
2. **Validación de carga generalizada**: el nodo positivo ya no exige ser
   `CLIPTextEncode` — exige existir y tener el campo de inyección; el nodo
   de seed se valida explícitamente (existe + campo `seed`). Los node ids
   aplanados con dos puntos (`128:107`) son claves de dict y el bridge los
   soporta tal cual.
3. **Instrucciones del LLM para shots** (`_image_prompt_instruction`): de
   keyword-soup de Stable Diffusion a **prosa natural en inglés** (FLUX
   entiende lenguaje natural): descripción fotográfica fluida de la imagen
   congelada (sujeto, acción, entorno, luz, atmósfera, textura), sin texto/
   tipografía. Fallback determinista (`_deterministic_prompt` + 
   `FALLBACK_STYLE_SUFFIX`) en prosa, no comma-join.
4. **El upsampler interno del workflow (qwen3.5_9b, subgraph 127)** queda
   tal como el usuario lo configuró: nuestro LLM genera el prompt y el
   workflow lo refina (doble refinado); su seed interno (127:111) es fijo y
   no lo tocamos. `params["workflow"]` ahora deriva del nombre real del
   archivo (`workflow_name`) en lugar del literal "prueba_1".

**Motivo.** Migrar el modelo de imagen del proyecto a Flux3 Klein conforme a
la decisión del usuario, que además elimina el prompt negativo.

**Consecuencias.** El truncado por comas queda no-op con límite None; el
endpoint de despacho y los estados no cambian; los tests de inyección se
actualizan al nuevo workflow (incluido un test de workflow legacy con
negative para conservar el soporte de `WorkflowConfig` no-FLUX); DEC-056
(remoto RunPod) sigue vigente sobre este mismo bridge.


---

## DEC-058 Implementación de R1.2: límite de capítulos por temporada aplicado en develop-next [APROBADA — decisión del usuario (definir el límite en 20), implementada]

**Decisión.** `ChapterService.develop_next_chapter` aplica el límite aprobado
(DEC-045/OPEN-02, R1.2): `max_chapters_per_season` de la serie, con **default
20** cuando es null (`DEFAULT_MAX_CHAPTERS_PER_SEASON = 20`, constante de
módulo — no configurable por entorno porque la serie es inmutable, DEC-051).
La comprobación es `context["chapter_number"] > limit` (next_number =
capítulos existentes + 1) y se ejecuta **ANTES de llamar al LLM** para no
gastar una llamada de minutos en una temporada completa.

**Semántica del rechazo.** `NarrativeStateError` → 422, misma puerta que el
arco de temporada (es la excepción "estado incompatible con la operación"
existente; sin excepción nueva — evita abstracción sin valor). Mensaje
orientado a acción: indica temporada, límite, su origen (por serie o
default) y sugiere crear una temporada nueva para continuar (única vía:
serie inmutable). Observabilidad: `op.add(chapter_limit=limit)` en el
desarrollo que pasa la puerta.

**Motivo de ubicación.** Regla de servicio, no CHECK de BD (DEC-015: el
límite es evaluable solo con lógica — contar filas — y es regla de negocio
cambiable). El check vive en el único punto que crea capítulos
(develop-next, DEC-055).

**Alternativas descartadas.** `ConflictError` (409): la carrera de
numeración ya usa 409; el límite no es un conflicto transitorio sino una
puerta de negocio → 422 coherente con el resto de puertas. Check en
`ContextBuilder`: es solo lectura y no decide puertas. Config en Settings:
añadiría una vía de mutación que contradice la inmutabilidad de la serie.

**Consecuencias.** Sin migraciones (la columna y su CHECK de positividad ya
existían); 2 tests nuevos (`test_develop_next_rejects_chapter_limit`,
`test_develop_next_rejects_default_limit_of_20` con seeds repo-level de 20
capítulos); suite 158/158. R1.2 pasa a [EXISTE]; OPEN-02 cerrada. Los
endpoints no cambian (422 ya mapeado); el frontend debe tratar el 422 de
develop-next como "temporada completa" leyendo el `detail`.


---

## DEC-059 Supresión de la cadena de excepciones en las validaciones del provider (R4.10) [APROBADA — decisión del usuario, implementada]

**Hallazgo.** Los tests `caplog` del Bloque 1 destaparon un segundo vector de
fuga que la auditoría no había identificado: además de los `logger.error` con
JSON crudo (eliminados), `log_op` registra `llm.call.error` con
`exc_info=True` (`core/logging.py:172`); al formatear el record, la traceback
renderiza la cadena completa de excepciones, incluida la
`pydantic.ValidationError` original, cuyo mensaje lleva `input_value=` con la
salida cruda del LLM. El vector alcanzaba también a producción (JSONFormatter).

**Decisión.** En los 3 puntos de validación fallida del provider
(chapter/series/season), el error se lanza con `raise LLMResponseError(...)
from None`: se suprime la cadena que contiene la salida cruda.

**Diagnóstico preservado.** El evento estructurado `llm.validation_failed`
(ERROR: `call`, `output_chars`, `locs`, `types`) y el atributo interno
`raw_detail` (nunca en HTTP ni en logs, ya verificado) cubren el diagnóstico;
el mensaje de la excepción es genérico.

**Alternativas descartadas.** Mantener `from e` (fuga por traceback
formateada); suprimir `exc_info=True` en `log_op` (perdería trazas de TODAS
las operaciones); filtrar la cadena en el formatter (complejidad sin
justificar).

**Consecuencias.** Los tracebacks de esos 3 fallos ya no muestran la
`ValidationError` (el diagnóstico vive en el evento y en `raw_detail`); los
tests asertan el marcador ausente en mensaje, extras y `caplog.text`; suite
165/165; la deuda de logs crudos (DEC-041) queda cerrada y fuera de
`ROADMAP.md`.

**Trazabilidad.** Bloque 1 (R4.10 + cobertura + guard), detectado por el
propio test parametrizado.


---

## DEC-060 §8.2-D: el prompt de desarrollo incorpora arco, fichas, presupuesto y resumen acumulado [APROBADA — decisión del usuario (D1 rolling sí, D2 snapshot fuera, D3 heurística de cierre), implementada]

**Decisión.** `_build_development_prompt` envía ahora al LLM: (1) ARCO DE LA
TEMPORADA (premise/climax/resolution de `seasons.arc`, DEC-053: la puerta lo
exigía pero el prompt nunca lo incluía); (2) fichas de personajes (nombre +
description del catálogo, DEC-040) junto a las listas de nombres que ya usaban
las restricciones; (3) presupuesto de temporada: «capítulo X de un máximo de L
(DEC-058); quedan R por desarrollar»; (4) RESUMEN ACUMULADO
(`rolling_summary`, ≤2000 chars) cuando existe — única historia disponible en
el primer capítulo de una temporada ≥2 (D1); (5) heurística de cierre: con
R ≤ 2, instrucción explícita de orientar la trama hacia el clímax y preparar
la resolución (D3). `latest_snapshot` queda FUERA del prompt (D2): redundante
con los resúmenes previos y contrario al contexto acotado de R5.4.

**Contexto.** `chapter_limit` se inyecta en el dict de contexto por el
servicio (el default-20 vive en `ChapterService`, DEC-058); `ContextBuilder`
no cambia (solo lectura).

**Motivo.** SPEC §8.2-D «integración pulida»: el arco era la puerta del
desarrollo pero no llegaba al modelo; la continuidad entre temporadas
dependía de resúmenes previos inexistentes en el arranque de temporada.

**Alternativas descartadas.** Incluir `latest_snapshot` (D2: redundante);
ampliar `PLANNING_SCHEMA` con pasos de arco por capítulo (D3: cambio de
contrato LLM + parser + SeasonService, aplazado); resolver el default-20 en
`ContextBuilder` (duplicaría la constante del servicio).

**Consecuencias.** Sin cambios de contratos ni API; 4 tests nuevos de
contenido del prompt vía `FakeProvider.last_prompt` (arco+fichas+presupuesto;
rolling por temporada; exclusión del snapshot; cierre por límite); el prompt
crece con campos ya acotados por los schemas; R5.3 sigue pendiente (el
contexto sigue sin persistirse). Pendiente de aceptación de producto: una
generación real contra Ollama revisando la adherencia al arco.


---

## DEC-061 El prompt de desarrollo pide location por escena y characters por beat [APROBADA — decisión del usuario (abrir el hallazgo), implementada]

**Hallazgo.** El ejemplo de «Estructura exacta» del prompt pedía
`location`/`characters` solo en `events`; ni el ejemplo ni las reglas
mencionaban los campos de DEC-040/OPEN-06 (`scenes.location_id`,
`beat_characters`). El parser los acepta (opcionales), así que el LLM no los
emitia: verificado en las generaciones reales del capítulo 10 (todas las
escenas con `location_id: null`, beats sin enlaces) → el contexto visual de
los prompts de imagen (apariencias de personajes, visual prompt de la
ubicación) llegaba vacío en producción.

**Decisión.** `_build_development_prompt` pide ahora ambos campos: (1) dos
reglas nuevas en REGLAS DE ESTRUCTURA («Cada escena incluye "location" con el
nombre EXACTO de una ubicación existente o null»; «Cada beat incluye
"characters" con los nombres EXACTOS de los personajes presentes, puede ir
vacía») y (2) el ejemplo de estructura los muestra en escena y beat. Sin
cambios de contrato: el parser ya los acepta y la resolución nombre→FK ya
existía (`_resolve_name`/`_persist_structure`, P2/P3 con el refactor
`NameResolution` del usuario).

**Alternativas descartadas.** Derivar la ubicación de escena y los personajes
del beat con reglas deterministas post-parseo (inventaría datos no propuestos
por el LLM, contra R5.1/R3.3); dejarlo en revisión humana (los datos
alimentan el motor visual de cada shot, no hay revisión por escena
aplazada — DEC-017).

**Consecuencias.** Sin cambios de esquema/API; 1 test nuevo de contenido del
prompt (reglas + ejemplo); riesgo asumido de ligeramente más violaciones de
schema por campo nuevo (mitigado por el parser estricto y el rechazo parcial
P3); con referencias inexistentes se descarta el enlace con warning, sin
abortar. Los prompts de imagen pasan a recibir apariencias y ubicaciones
reales cuando el LLM las declare. Pendiente de aceptación de producto: una
generación real verificando que escenas nacen con ubicación y beats con
personajes.


---

## DEC-062 R6.2: validación semántica determinista de eventos contra el estado del mundo [APROBADA — decisión del usuario (D1 rechazo, D2 rechazo, D3 warnings), implementada]

**Decisión.** `WorldStateService.validate_proposals` añade tres checks
deterministas (sin enum cerrado ni RAG — DEC-025 y sin necesidad: los eventos
son filas consultables por FK):
1. **Formato del `type`** (D1: rechazo): regex `^[A-Z]+(?:_[A-Z]+)*$` — la
   convención VERBO_OBJETO de DEC-025 se hace comprobable sin congelar tipos.
2. **Duplicados exactos** (D2: rechazo): mismo `type`+`description` en la
   misma llamada; se conserva el primero.
3. **Coherencia evento↔capítulo** (D3: warning sin descartar): personajes del
   evento ausentes de los `beat_characters` del capítulo y `location` del
   evento ajena a las escenas → `coherence.warning` (kinds
   `event.characters_not_in_beats` / `event.location_not_in_scenes`).

La contradicción semántica profunda (p. ej. muerte de un personaje que luego
actúa) queda en revisión humana: detectarla con la convención abierta
exigiría un diccionario curado de patrones semánticos — mini-lista cerrada
encubierta, frágil (alternativa descartada/aplazada).

**Implementación.** Los checks viven en `validate_proposals`, único punto
usado por develop y por la revalidación de approve (DEC-052). Las consultas
de coherencia son selects de COLUMNAS (nombres de personajes y ubicaciones),
no entidades: cargar los objetos Beat/Character poblaba colecciones del
identity map y, con `expire_on_commit=False`, el selectin posterior no
refresca colecciones ya cargadas — verificado: `test_cascade_character_deletes_
beat_links` fallaba de forma determinista (Juan seguía enlazado tras su
delete) por staleness tipo DEC-019; con selects de columnas, el test vuelve
a pasar.

**Motivo.** R6.2 pendiente: el nivel semántico solo comprobaba existencia de
referencias; los tres checks son deterministas, baratos y no convierten
mejoras opcionales en requisitos.

**Consecuencias.** Sin cambios de contratos/API/modelos; 4 tests nuevos
(formato, duplicados, dos de warnings con caplog); suite 174/174. R6.2 pasa a
[EXISTE]. El rechazo por formato puede perder propuestas con tipos raros
(p. ej. minúsculas) — mitigación: el LLM reintenta en el siguiente capítulo y
la convención está documentada en el prompt.
