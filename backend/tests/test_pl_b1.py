"""Tests de PL-B1: SeasonService (arco de temporada) y desarrollo dinámico.

Principios DEC-053: propuesta stateless, persistencia solo del arco
aprobado, sin lista anticipada de capítulos, puerta del desarrollo y
regeneración adaptada al contenido aprobado.
"""

import app.dependencies as deps
from app.main import app
from app.schemas.parsers.planning_parser import SeasonPlanOutput
from tests.test_pl_a1 import VALID_PROPOSAL


VALID_ARC = {
    "premise": "La temporada sigue la infiltración en la embajada y sus consecuencias.",
    "climax": "La agente descubre al traidor durante la cumbre diplomática.",
    "resolution": "La conspiración se expone pero la agente debe desaparecer.",
}
ARC_V2 = {
    "premise": "Tras la cumbre, la agente entra en una espiral de lealtades rotas.",
    "climax": "El traidor obliga a la agente a elegir entre la misión y su equipo.",
    "resolution": "La agente finge su muerte para proteger la evidencia.",
}


class _ProviderBase:
    async def generate_series_definition(self, prompt):  # pragma: no cover
        raise NotImplementedError

    async def generate_season_plan(self, prompt: str):
        if getattr(self, "arcs_left", None):
            return SeasonPlanOutput.model_validate(
                {"season_plan": {"arc": self.arcs_left.pop(0)}}
            ).season_plan
        return SeasonPlanOutput.model_validate({"season_plan": {"arc": VALID_ARC}}).season_plan

    async def generate_chapter_structure(self, prompt):  # pragma: no cover
        raise NotImplementedError

    async def generate_rolling_summary(self, prompt):  # pragma: no cover
        raise NotImplementedError

    async def generate_image_prompt(self, *a, **k):  # pragma: no cover
        raise NotImplementedError


class FakePlanProvider(_ProviderBase):
    """Provider de planificación: propone arcos en orden."""

    def __init__(self, arcs=None):
        self.arcs_left = list(arcs or [])


class ChapterStructureProvider(FakePlanProvider):
    """FakePlanProvider que además sabe desarrollar capítulos (4 escenas)."""

    async def generate_chapter_structure(self, prompt):
        from app.schemas.parsers.chapter_parser import ChapterOutput

        return ChapterOutput.model_validate(
            {
                "chapter": {
                    "title": "T",
                    "summary": "Resumen del capítulo desarrollado en la regeneración.",
                    "scenes": [
                        {
                            "number": n,
                            "title": None,
                            "summary": f"Resumen de la escena {n} del test.",
                            "location": None,
                            "beats": [
                                {
                                    "number": 1,
                                    "content": f"Beat uno de la escena {n}.",
                                    "characters": [],
                                },
                                {
                                    "number": 2,
                                    "content": f"Beat dos de la escena {n}.",
                                    "characters": [],
                                },
                            ],
                        }
                        for n in range(1, 5)
                    ],
                    "events": [],
                }
            }
        ).chapter


def _plan_provider():
    fake = FakePlanProvider()
    app.dependency_overrides[deps.get_ollama_provider] = lambda: fake
    return fake


def _seed_series_season(tc):
    """Crea serie vía /series/define (DEC-049, sin LLM) y una temporada."""
    r = tc.post("/series/define", json={"definition": VALID_PROPOSAL})
    assert r.status_code == 201, r.text
    sid = r.json()["series"]["id"]
    return sid, tc.post(f"/series/{sid}/seasons", json={}).json()["id"]


def test_season_plan_proposal_is_stateless(client):
    """POST /seasons/{sid}/plan/generate NO persiste nada."""
    tc, _, _ = client
    _plan_provider()
    sid, seid = _seed_series_season(tc)

    r = tc.post(f"/seasons/{seid}/plan/generate", json={})
    assert r.status_code == 200, r.text
    proposal = r.json()
    assert proposal["arc"]["premise"].startswith("La temporada")

    # sin persistencia: la temporada sigue sin arco
    assert tc.get(f"/seasons/{seid}/plan").status_code == 404
    # regenerar (o re-proponer) es libre: no hay estado que lo impida
    assert tc.post(f"/seasons/{seid}/plan/generate", json={}).status_code == 200


def test_season_plan_approve_persists_arc(client):
    """POST /seasons/{sid}/plan/approve: persiste seasons.arc (1 transacción)."""
    tc, _, _ = client
    _plan_provider()
    sid, seid = _seed_series_season(tc)

    proposal = tc.post(f"/seasons/{seid}/plan/generate", json={}).json()
    r = tc.post(f"/seasons/{seid}/plan/approve", json={"plan": proposal})
    assert r.status_code == 200, r.text
    arc = r.json()["arc"]
    assert arc["premise"].startswith("La temporada")

    r = tc.get(f"/seasons/{seid}/plan")
    assert r.status_code == 200
    assert r.json()["arc"]["climax"].startswith("La agente")

    # revalidación: una propuesta no conforme -> 422 y arco intacto
    bad = {"plan": {"arc": {**VALID_ARC, "climax": "corto"}}}
    r = tc.post(f"/seasons/{seid}/plan/approve", json=bad)
    assert r.status_code == 422
    assert tc.get(f"/seasons/{seid}/plan").json()["arc"]["climax"].startswith("La agente")


def test_season_plan_endpoints_404_on_missing_season(client):
    """plan/generate y plan/approve con temporada inexistente -> 404."""
    tc, _, _ = client
    _plan_provider()
    assert tc.post("/seasons/999999/plan/generate", json={}).status_code == 404
    r = tc.post("/seasons/999999/plan/approve", json={"plan": {"arc": VALID_ARC}})
    assert r.status_code == 404


def test_season_plan_approve_rejects_extra_and_missing_fields(client):
    """Revalidación estructural (extra=forbid): campo adicional -> 422;
    obligatorio ausente -> 422. El arco vigente queda intacto en ambos."""
    tc, _, _ = client
    _plan_provider()
    sid, seid = _seed_series_season(tc)
    proposal = tc.post(f"/seasons/{seid}/plan/generate", json={}).json()
    assert tc.post(f"/seasons/{seid}/plan/approve", json={"plan": proposal}).status_code == 200

    # campo adicional dentro del arco (ArcStructure extra=forbid)
    extra = {"plan": {"arc": {**VALID_ARC, "epilogo": "campo no previsto por el contrato"}}}
    r = tc.post(f"/seasons/{seid}/plan/approve", json=extra)
    assert r.status_code == 422, r.text

    # campo obligatorio ausente (sin climax)
    missing = {
        "plan": {
            "arc": {
                "premise": VALID_ARC["premise"],
                "resolution": VALID_ARC["resolution"],
            }
        }
    }
    r = tc.post(f"/seasons/{seid}/plan/approve", json=missing)
    assert r.status_code == 422, r.text

    # el arco aprobado permanece intacto tras ambos rechazos
    arc = tc.get(f"/seasons/{seid}/plan").json()["arc"]
    assert arc["climax"].startswith("La agente")


def test_develop_door_requires_approved_arc(client):
    """Puerta OPEN-09/R1.6: sin arco aprobado, develop rechaza (422)."""
    tc, _, _ = client
    _plan_provider()

    # sin arco: develop-next rechaza (la puerta exige arco aprobado)
    sid, seid = _seed_series_season(tc)
    r = tc.post(f"/seasons/{seid}/chapters/develop-next")
    assert r.status_code == 422, r.text
    assert "arco" in r.json()["detail"]

    # aprobado el arco, el desarrollo dinámico funciona (título lo decide el LLM)
    app.dependency_overrides[deps.get_ollama_provider] = lambda: ChapterStructureProvider()
    assert (
        tc.post(
            f"/seasons/{seid}/plan/approve",
            json={"plan": tc.post(f"/seasons/{seid}/plan/generate", json={}).json()},
        ).status_code
        == 200
    )
    r = tc.post(f"/seasons/{seid}/chapters/develop-next")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["chapter"]["narrative_status"] == "narrative_complete"
    assert body["chapter"]["number"] == 1


def test_regeneration_includes_developed_content(client):
    """Regeneración: el contexto incluye lo desarrollado; el arco vigente
    solo se sustituye con aprobación humana."""
    tc, _, _ = client
    _plan_provider()
    sid, seid = _seed_series_season(tc)

    # arco v1 aprobado + un capítulo desarrollado
    tc.post(
        f"/seasons/{seid}/plan/approve",
        json={"plan": tc.post(f"/seasons/{seid}/plan/generate", json={}).json()},
    )

    app.dependency_overrides[deps.get_ollama_provider] = lambda: ChapterStructureProvider()
    r = tc.post(f"/seasons/{seid}/chapters/develop-next")
    assert r.status_code == 201, r.text

    # regeneración: la propuesta v2 se devuelve SIN persistir nada
    regen_fake = _plan_provider()
    regen_fake.arcs_left = [ARC_V2]
    proposal = tc.post(f"/seasons/{seid}/plan/generate", json={}).json()
    assert proposal["arc"]["premise"].startswith("Tras la cumbre")
    assert tc.get(f"/seasons/{seid}/plan").json()["arc"]["premise"].startswith("La temporada")

    # aprobar v2 -> sustituye el arco; el capítulo desarrollado queda intacto
    r = tc.post(f"/seasons/{seid}/plan/approve", json={"plan": proposal})
    assert r.status_code == 200
    assert tc.get(f"/seasons/{seid}/plan").json()["arc"]["premise"].startswith("Tras la cumbre")
    chapters = tc.get(f"/seasons/{seid}/chapters").json()
    assert len(chapters) == 1
    assert chapters[0]["summary"].startswith("Resumen del capítulo desarrollado")
