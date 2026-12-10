"""Tests del flujo de definición de serie (PL-A1, rediseño DEC-049).

Propuesta SIN persistencia (frontend la retiene) + aprobación que crea la
serie en una transacción. Biblia write-once (DEC-048/R1.5).
"""

import pytest

import app.dependencies as deps
from app.main import app
from app.schemas.parsers.series_parser import SeriesDefinitionOutput

VALID_PROPOSAL = {
    "title": "Operación Medianoche",
    "premise": "Una agente debe infiltrarse en una embajada bajo amenaza.",
    "genre": "thriller de espionaje",
    "tone": "tenso y realista",
    "universe": "Europa del Este contemporánea, posguerra fría, servicios secretos.",
    "central_conflict": "La agente descubre una conspiración en su agencia.",
    "narrative_direction": "Cada capítulo revela una capa del complot.",
    "endgame": "Expone la conspiración al precio de su identidad.",
    "main_characters": [
        {
            "name": "Ana",
            "description": "Detective infiltrada con un pasado turbio.",
            "appearance_prompt": "woman detective, trench coat, dramatic lighting",
        }
    ],
    "main_locations": [
        {
            "name": "Embajada",
            "description": "Sede diplomática con dobles fondos y pasillos vigilados.",
            "visual_prompt": "embassy building, night, dramatic lighting",
        }
    ],
}


def _definition_provider():
    """Reemplaza el FakeProvider del fixture por uno que sabe de propuestas."""

    class FakeDefinitionProvider:
        async def generate_series_definition(self, prompt: str):
            return SeriesDefinitionOutput.model_validate(
                {"series_definition": VALID_PROPOSAL}
            ).series_definition

        async def generate_chapter_structure(self, prompt):  # pragma: no cover
            raise NotImplementedError

        async def generate_rolling_summary(self, prompt):  # pragma: no cover
            raise NotImplementedError

        async def generate_image_prompt(self, *a, **k):  # pragma: no cover
            raise NotImplementedError

    fake = FakeDefinitionProvider()
    app.dependency_overrides[deps.get_ollama_provider] = lambda: fake
    return fake


def test_proposal_is_stateless(client):
    """POST /series/generate NO persiste nada (DEC-049)."""
    tc, _, _ = client
    _definition_provider()

    r = tc.post("/series/generate", json={})
    assert r.status_code == 200, r.text
    proposal = r.json()
    assert proposal["title"] == "Operación Medianoche"
    assert [c["name"] for c in proposal["main_characters"]] == ["Ana"]

    # sin persistencia: ni series ni catálogo creados
    assert tc.get("/series").json() == []
    # repetir la generación es libre: no hay estado que lo impida
    assert tc.post("/series/generate", json={}).status_code == 200


def test_define_creates_series_from_proposal(client):
    """POST /series/define: revalida, crea serie + biblia + catálogo en
    una transacción; la serie nace congelada."""
    tc, _, _ = client
    _definition_provider()

    r = tc.post("/series/define", json={"definition": VALID_PROPOSAL})
    assert r.status_code == 201, r.text
    body = r.json()
    sid = body["series"]["id"]

    # serie creada: título propuesto (sin override) y biblia con campos planos
    assert body["series"]["name"] == "Operación Medianoche"
    bible = body["series"]["bible"]
    assert bible["endgame"].startswith("Expone")
    assert "main_characters" not in bible  # el catálogo son filas, no la biblia

    # catálogo materializado
    assert [c["name"] for c in body["characters"]] == ["Ana"]
    assert [loc["name"] for loc in body["locations"]] == ["Embajada"]
    assert [c["name"] for c in tc.get(f"/series/{sid}/characters").json()] == ["Ana"]

    # override de nombre y límite
    r = tc.post(
        "/series/define",
        json={
            "definition": VALID_PROPOSAL,
            "name": "Mi Versión",
            "max_chapters_per_season": 10,
        },
    )
    assert r.status_code == 201
    assert r.json()["series"]["name"] == "Mi Versión"
    assert r.json()["series"]["max_chapters_per_season"] == 10


def test_define_rejects_invalid_proposal(client):
    """La aprobación REVALIDA: una propuesta no conforme al contrato -> 422
    y nada persistido."""
    tc, _, _ = client
    bad = {**VALID_PROPOSAL, "premise": "corta"}  # viola minLength
    r = tc.post("/series/define", json={"definition": bad})
    assert r.status_code == 422
    assert tc.get("/series").json() == []


def test_series_fully_immutable(client):
    """DEC-051: la serie es inmutable desde su creación — NO existe
    operación de actualización (PATCH -> 405)."""
    tc, _, _ = client
    _definition_provider()
    sid_manual = tc.post("/series", json={"name": "Manual", "bible": {"tone": "noir"}}).json()["id"]

    r = tc.patch(f"/series/{sid_manual}", json={"bible": {"tone": "otro"}})
    assert r.status_code == 405
    r = tc.patch(f"/series/{sid_manual}", json={"name": "Cambiada"})
    assert r.status_code == 405
    # la serie queda intacta
    s = tc.get(f"/series/{sid_manual}").json()
    assert s["name"] == "Manual" and s["bible"] == {"tone": "noir"}

    sid = tc.post("/series/define", json={"definition": VALID_PROPOSAL}).json()["series"]["id"]
    r = tc.patch(f"/series/{sid}", json={"name": "Retitulada", "max_chapters_per_season": 12})
    assert r.status_code == 405
    s = tc.get(f"/series/{sid}").json()
    assert s["name"] == "Operación Medianoche"


def test_define_rollback_on_failure(client):
    """Si la aprobación falla a mitad de transacción, no queda nada."""
    tc, _, _ = client
    _definition_provider()

    import app.services.narrative.series_service as ssvc

    original = ssvc.SeriesService._materialize_catalog

    async def exploding(self, series_id, items, kind):
        raise RuntimeError("fallo inyectado a mitad de la transacción")

    ssvc.SeriesService._materialize_catalog = exploding
    try:
        # TestClient re-lanza las excepciones de servidor por defecto
        with pytest.raises(RuntimeError):
            tc.post("/series/define", json={"definition": VALID_PROPOSAL})
        # rollback total: ni la serie ni sus filas persistieron
        assert tc.get("/series").json() == []
    finally:
        ssvc.SeriesService._materialize_catalog = original
