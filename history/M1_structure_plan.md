> **Documento histórico** — nomenclatura antigua. Equivalencias en
> `decisions/EQUIVALENCE_TABLE.md`. El estado actual del proyecto está en
> `SPEC.md` y `decisions/DECISIONS.md`.

---

# Informe histórico: H3.1 (hito M1)

# H3.1_PLAN.md — Plan de implementación: estructura base (Series, Seasons, Chapters)

> Estado: plan aprobado, pendiente de autorización de ejecución.
> Decisiones de diseño cerradas por el usuario: **naming en inglés**, **un archivo por
> entidad**, **commit controlado por servicio**, **documentación persistida aquí**.
> Pendientes registrados sin resolver: **P5** (default del límite de capítulos) y
> **ubicación del límite** (Serie vs. override en Temporada).

---

## 1. Entidades y modelos SQLAlchemy

Tres entidades raíz del plano 1 (estructura narrativa). Fuera de alcance: planning
versionado (P4), conjunto completo de estados (P6), PlanningService (H3.5).

| Modelo | Tabla | Campos |
|---|---|---|
| `Series` | `series` | `id` PK, `name` String(200) NOT NULL, `bible` JSONB nullable, `max_chapters_per_season` Integer **nullable** CHECK > 0, `created_at`, `updated_at` |
| `Season` | `seasons` | `id` PK, `series_id` FK, `number` Integer NOT NULL CHECK >= 1, `title` String(200) nullable, `created_at`, `updated_at` |
| `Chapter` | `chapters` | `id` PK, `season_id` FK, `number` Integer NOT NULL CHECK >= 1, `title` String(200) nullable, `logline` Text nullable, `status` String(50) NOT NULL (`'planned'` único valor válido en H3.1), `created_at`, `updated_at` |

Decisiones:

- `max_chapters_per_season` **nullable**: registra los pendientes sin bloquear el
  esquema. Si es `NULL`, el servicio usará el default — **cuyo valor es P5 y se
  decidirá en H3.5**; decidirlo después será cambio de código, no de migración.
- `status` String sin CHECK enum: solo `planned` está aprobado; el conjunto completo es
  P6 (dos ejes). Validación de valores en repositorio/servicio; el CHECK llegará con
  H3.2. (La tabla histórica `narrative` usa `create_at` con typo; las tablas nuevas
  usan `created_at`/`updated_at` correctos.)
- `bible` JSONB nullable: material de lectura entera, no consultable analíticamente.
- `logline`: la planificación produce capítulos reales (`status='planned'`), no una
  estructura outline paralela.
- Sin campos de versionado de planificación: P4 pendiente; migración aditiva después.

## 2. Relaciones y cardinalidades

```
Series (1) ──< Season (N)        FK: seasons.series_id
Season (1) ──< Chapter (N)       FK: chapters.season_id
Series (1) ──< Chapter (N)       TRANSITIVA — sin FK directa (vía JOIN a season)
narrative                        TABLA AISLADA — sin relación con las nuevas (histórico)
```

- Contención con `ON DELETE CASCADE` en ambas FKs: borrar una serie borra temporadas y
  capítulos. Son datos nuevos de H3.1; nada de producción cuelga de ellos.
- FK directa Series↔Chapter sería redundancia mantenida a mano (riesgo de incoherencia).
- `narrative` intocable: decisión aprobada; ninguna FK cruza hacia ella.

### 2.1 Relaciones ORM (`relationship()`) — añadido por decisión del usuario

Ambas relaciones en ambos extremos con `back_populates`:

| Extremo "uno" | Extremo "muchos" | FK subyacente (no sustituida) |
|---|---|---|
| `Series.seasons: Mapped[list[Season]]` | `Season.series: Mapped[Series]` | `seasons.series_id` (FK + CASCADE intactas) |
| `Season.chapters: Mapped[list[Chapter]]` | `Chapter.season: Mapped[Season]` | `chapters.season_id` (FK + CASCADE intactas) |

Configuración async-safe (AsyncSession):

- **`lazy="selectin"` en los dos extremos de cada relación.** Justificación: con
  `AsyncSession`, el lazy loading por defecto (`lazy="select"`) lanza
  `MissingGreenlet` si se accede al atributo fuera de un `selectinload` explícito.
  `selectin` emite la carga secundaria como parte del SELECT del objeto (ejecutable en
  contexto async), de modo que la navegación (`series.seasons`, `season.series`,
  `season.chapters`, `chapter.season`) funciona sin `selectinload()` manual y sin
  riesgo de carga perezosa implícita. Alternativa evaluada y descartada por ahora:
  `lazy="raise"` + `selectinload()` explícito en cada consulta (más estricto, más
  boilerplate en H3.1; se podrá endurecer en H3.2 si los perfiles de consulta lo
  piden).
- Sin ORM-cascade ni `delete-orphan`: el borrado en contención lo ejecuta la BD vía
  `ON DELETE CASCADE` (regla aprobada conservada); no se duplica la política de
  borrado en el ORM.
- **Sin cambios de esquema**: ninguna columna nueva; las FKs siguen siendo la única
  definición de la relación a nivel de BD.

## 3. Claves primarias y foráneas

- PKs: `id` Integer autoincrement (SERIAL) — consistente con `narrative` y el baseline.
- FK 1: `seasons.series_id → series.id`, NOT NULL, CASCADE.
- FK 2: `chapters.season_id → seasons.id`, NOT NULL, CASCADE.

## 4. Restricciones e índices

| Restricción | Motivo |
|---|---|
| `UNIQUE(seasons.series_id, seasons.number)` | Numeración de temporadas por serie |
| `UNIQUE(chapters.season_id, chapters.number)` | Numeración de capítulos por temporada (garantía estructural aprobada) |
| `CHECK(number >= 1)` (seasons, chapters) | Ordinales desde 1 |
| `CHECK(max_chapters_per_season IS NULL OR max_chapters_per_season > 0)` | Límite 0/negativo sin sentido |
| Índices implícitos por UNIQUE | |
| Índice sobre `chapters.status` | **Aplazado** a la migración de H3.2 (YAGNI: las consultas por estado llegan entonces) |

## 5. Tipos de datos

Integer (ids, números, límite) · String(200) (nombres/títulos) · Text (logline) ·
JSONB (bible) · String(50) (status) · `DateTime(timezone=True)` con
`server_default=now()` (timestamps; `updated_at` además `onupdate=func.now()`).

## 6. Orden de creación de modelos

`Series` → `Season` (depende de Series) → `Chapter` (depende de Season). Un archivo por
entidad (decisión del usuario): `app/models/series.py`, `app/models/season.py`,
`app/models/chapter.py`. Cada modelo incluye su lado de las relaciones ORM de §2.1
(`back_populates` en ambos extremos, `lazy="selectin"`), sin columnas nuevas.
El `downgrade()` de la migración invierte el orden.

## 7. Migraciones Alembic previstas (patrón P0.3)

| Migración | Contenido |
|---|---|
| `0002_h3_1_structure` (autogenerada + revisada a mano) | `CREATE TABLE series`, `seasons`, `chapters` con FKs/UNIQUEs/CHECKs; `downgrade` inverso completo |
| Sin migración de datos | Arranque desde cero (decisión aprobada); `narrative` no se toca ni se referencia |

Flujo de verificación: `alembic revision --autogenerate` → revisión manual del SQL →
`upgrade head --sql` offline → `upgrade head` en dev → (opcional) reproducibilidad en
BD efímera → tests.

## 8. Repositorios y persistencia — commit controlado por servicio

**Patrón nuevo (decisión del usuario):** los repositorios ejecutan `add + flush` y
**nunca commitean**; el commit es responsabilidad del servicio que orquesta. Esto
corrige el patrón actual (commit dentro de `NarrativeRepository`), que queda como
histórico sin tocar.

| Repositorio (interfaz abstracta + implementación) | Operaciones |
|---|---|
| `SeriesRepository` | `create(name, bible, max_chapters_per_season)`, `get(id)`, `list_all()`, `update(id, ...)`, `delete(id)` |
| `SeasonRepository` | `create(series_id, number, title)`, `get(id)`, `list_by_series(series_id)`, `next_number(series_id)`, `delete(id)` |
| `ChapterRepository` | `create(season_id, number, ...)` con `status='planned'` por defecto, `get(id)`, `list_by_season(season_id)`, `list_by_status(status)`, `next_number(season_id)`, `update_status(id, status)`, `delete(id)` |

- Repos async (`AsyncSession`), coherentes con `get_db`.
- `flush` garantiza: obtención de PKs, validación de FKs y UNIQUEs en el momento.
- La regla "no exceder el límite" NO vive aquí: es de `PlanningService` (H3.5).
- H3.1 no tiene servicios de negocio: los tests commitean vía la sesión del fixture;
  los servicios de H3.2+ asumirán el commit.

## 9. Pruebas necesarias

| Tipo | Contenido |
|---|---|
| Unitarias de repositorio (pytest) | CRUD de los 3 repos contra BD de prueba efímera (fixture de sesión: `CREATE DATABASE ai_content_test` vía psycopg2, tablas vía `Base.metadata.create_all`, engine de test con `NullPool`); `asyncio.run` por test (lección batería 3: un event loop por proceso); el fixture commitea |
| Unitarias de restricciones | Duplicado `(series_id, number)` → `IntegrityError`; duplicado `(season_id, number)` → `IntegrityError`; `max_chapters_per_season <= 0` → `IntegrityError`; CASCADE: borrar series elimina seasons y chapters; `narrative` intacta tras el suite |
| Unitarias de navegación ORM | Tras crear y commitear, en sesión nueva: `series.seasons` contiene la temporada y `season.series` es la serie; `season.chapters` contiene el capítulo y `chapter.season` es la temporada; `season.series_id` y `chapter.season_id` correctos; todo ello **sin `selectinload` manual** (valida que `lazy="selectin"` evita errores de carga async) |
| Migraciones | `test_alembic_baseline.py` extendido: `upgrade head --sql` contiene las 3 tablas + UNIQUEs; `history` muestra 0002; opcional reproducibilidad en BD vacía efímera |
| Integración/E2E | No aplica a H3.1 (sin endpoints ni servicios nuevos) |

## 10. Archivos: crear / modificar / conservar

| Operación | Archivos |
|---|---|
| CREAR | `app/models/series.py`, `app/models/season.py`, `app/models/chapter.py`; `app/repositories/series_repository.py`, `app/repositories/season_repository.py`, `app/repositories/chapter_repository.py` (con interfaces abstractas); `tests/test_h3_1_structure.py` |
| MODIFICAR | `app/models/__init__.py` (importar los 3 modelos — imprescindible para autogenerate); nuevo `alembic/versions/0002_h3_1_structure.py` |
| CONSERVAR SIN CAMBIOS | `app/models/narrative.py`, `narrative_repository.py` (histórico, patrón antiguo de commit), `script_service.py`, providers, `visual_bridge.py`, `main.py`, `routes/`, `dependencies.py`, `db/connection.py`, `core/exceptions.py` |
| Dependencias | Ninguna nueva |

## Pendientes registrados (NO resueltos)

- **P5**: default de `max_chapters_per_season` → se decidirá en H3.5.
- **Ubicación del límite**: esquema diseñado "solo Serie"; override en Temporada sería
  migración aditiva trivial si se aprueba. Registrado en `SYSTEM_SPEC.md` §3.1.
- **Deuda anotada**: refactor de límites transaccionales (UnitOfWork) cuando H3.2
  introduzca escrituras multi-agregado; índice de `chapters.status` en H3.2.
