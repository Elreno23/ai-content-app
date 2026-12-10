"""Router de Chapters: CRUD, flujo narrativo (LLM) y estructura anidada.

- CRUD: repositorio directo (el router es el límite de transacción).
- develop/approve-narrative: ChapterService (el servicio es el límite).
- GET /{id}/structure: árbol completo escenas+beats (revisión humana;
  las relaciones son lazy="selectin" y se cargan en cadena).
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.connection import get_db
from app.dependencies import get_chapter_service
from app.repositories.chapter_repository import ChapterRepository
from app.repositories.event_repository import EventRepository
from app.repositories.world_state_repository import WorldStateRepository
from app.repositories.season_repository import SeasonRepository
from app.schemas.parsers.chapter_parser import EventProposal
from app.schemas.api_models import (
    ApproveNarrativeIn,
    ApproveNarrativeResultOut,
    ApproveOutcome,
    ChapterOut,
    ChapterStructureOut,
    DevelopResultOut,
    DevelopOutcome,
    EventOut,
    EventProposalOut,
    RollingSummaryOut,
    WorldStateSnapshotOut,
)
from app.services.narrative.chapter_service import ChapterService

router = APIRouter(prefix="/seasons/{season_id}/chapters", tags=["chapters"])


async def _repos(
    db: AsyncSession = Depends(get_db),
) -> tuple[SeasonRepository, ChapterRepository]:
    return SeasonRepository(db), ChapterRepository(db)


@router.get("", response_model=list[ChapterOut])
async def list_chapters(
    season_id: int,
    repos: tuple[SeasonRepository, ChapterRepository] = Depends(_repos),
) -> list[ChapterOut]:
    season_repo, chapter_repo = repos
    season = await season_repo.get(season_id)
    if season is None:
        raise NotFoundError(f"La temporada {season_id} no existe.")
    return await chapter_repo.list_by_season(season_id)


chapters_router = APIRouter(prefix="/chapters", tags=["chapters"])


@chapters_router.get("/{chapter_id}", response_model=ChapterOut)
async def get_chapter(chapter_id: int, db: AsyncSession = Depends(get_db)) -> ChapterOut:
    chapter = await ChapterRepository(db).get(chapter_id)
    if chapter is None:
        raise NotFoundError(f"El capítulo {chapter_id} no existe.")
    return chapter


@chapters_router.delete("/{chapter_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_chapter(chapter_id: int, db: AsyncSession = Depends(get_db)) -> None:
    repo = ChapterRepository(db)
    chapter = await repo.get(chapter_id)
    if chapter is None:
        raise NotFoundError(f"El capítulo {chapter_id} no existe.")
    # Protección de integridad histórica (DEC-054): solo los 'planned' son
    # eliminables (residuos de develop fallido); lo desarrollado/aprobado
    # tiene escenas, beats y generaciones que no deben desaparecer.
    if chapter.narrative_status != "planned":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"El capítulo {chapter_id} está '{chapter.narrative_status}' "
                "y no puede eliminarse (integridad histórica)."
            ),
        )
    if not await repo.delete(chapter_id):
        raise NotFoundError(f"El capítulo {chapter_id} no existe.")
    await db.commit()


# --- Flujo narrativo (largo: petición abierta mientras llama al LLM) ---


@router.post(
    "/develop-next",
    response_model=DevelopOutcome,
    status_code=status.HTTP_201_CREATED,
)
async def develop_next_chapter(
    season_id: int,
    service: ChapterService = Depends(get_chapter_service),
) -> DevelopOutcome:
    """Desarrollo dinámico (DEC-053): crea el siguiente capítulo (número
    automático, título lo decide el LLM) y lo desarrolla."""
    result = await service.develop_next_chapter(season_id)
    return DevelopOutcome(
        chapter=result.chapter,
        result=DevelopResultOut(
            proposals=[EventProposalOut.model_validate(p) for p in result.proposals]
        ),
    )


# Reintento (DEC-054): develop_next confirma el capítulo 'planned' ANTES de
# llamar al LLM; si falla, este endpoint lo desarrolla sin crear otro.
@chapters_router.post("/{chapter_id}/develop", response_model=DevelopOutcome)
async def develop_chapter(
    chapter_id: int,
    service: ChapterService = Depends(get_chapter_service),
) -> DevelopOutcome:
    result = await service.develop_chapter(chapter_id)
    return DevelopOutcome(
        chapter=result.chapter,
        result=DevelopResultOut(
            proposals=[EventProposalOut.model_validate(p) for p in result.proposals]
        ),
    )


@chapters_router.post(
    "/{chapter_id}/approve-narrative", response_model=ApproveOutcome
)
async def approve_narrative(
    chapter_id: int,
    body: ApproveNarrativeIn | None = None,
    service: ChapterService = Depends(get_chapter_service),
) -> ApproveOutcome:
    proposals_in = (body.proposals if body else []) or []
    result = await service.approve_narrative(
        chapter_id,
        proposals=[EventProposal.model_validate(p.model_dump()) for p in proposals_in] or None,
    )
    return ApproveOutcome(
        chapter=result.chapter,
        result=ApproveNarrativeResultOut(
            events_created=result.events_created,
            rolling_summary=result.rolling_summary,
        ),
    )


# --- Estructura y lecturas del mundo ---


@chapters_router.get("/{chapter_id}/structure", response_model=ChapterStructureOut)
async def get_chapter_structure(
    chapter_id: int, db: AsyncSession = Depends(get_db)
) -> ChapterStructureOut:
    chapter = await ChapterRepository(db).get(chapter_id)
    if chapter is None:
        raise NotFoundError(f"El capítulo {chapter_id} no existe.")
    return chapter


@chapters_router.get("/{chapter_id}/events", response_model=list[EventOut])
async def list_events(chapter_id: int, db: AsyncSession = Depends(get_db)) -> list[EventOut]:
    chapter = await ChapterRepository(db).get(chapter_id)
    if chapter is None:
        raise NotFoundError(f"El capítulo {chapter_id} no existe.")
    return await EventRepository(db).list_by_chapter(chapter_id)


@chapters_router.get(
    "/{chapter_id}/snapshot", response_model=WorldStateSnapshotOut
)
async def get_snapshot(chapter_id: int, db: AsyncSession = Depends(get_db)):
    snapshot = await WorldStateRepository(db).get_snapshot(chapter_id)
    if snapshot is None:
        raise NotFoundError(
            f"El capítulo {chapter_id} no tiene snapshot "
            "(se congela al aprobar la narrativa)."
        )
    return snapshot


@chapters_router.get(
    "/{chapter_id}/rolling-summary", response_model=RollingSummaryOut
)
async def get_rolling_summary(chapter_id: int, db: AsyncSession = Depends(get_db)):
    chapter = await ChapterRepository(db).get(chapter_id)
    if chapter is None:
        raise NotFoundError(f"El capítulo {chapter_id} no existe.")
    summary = await WorldStateRepository(db).get_rolling_summary(chapter.season_id)
    if summary is None:
        raise NotFoundError(
            "La temporada aún no tiene resumen rodante "
            "(se genera al aprobar capítulos)."
        )
    return summary
