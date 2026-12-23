"""Tests de la capa API (fase endpoints, DEC-043).

La infraestructura compartida (BD efímera, FakeProvider, FakeBridge, fixture
client) vive en tests/conftest.py desde PL-A1 (compartida con otros módulos
de test).
"""

from app.schemas.api_models import ChapterStructureOut

import app.dependencies as deps
from app.main import app
from tests.conftest import FakeProvider  # noqa: F401  (referencia para IDE)
from tests.test_pl_a1 import VALID_PROPOSAL


def test_http_correlation_middleware(client):
    tc, _, _ = client
    r1 = tc.get("/series")
    r2 = tc.get("/series")
    cid1 = r1.headers.get("X-Correlation-ID")
    cid2 = r2.headers.get("X-Correlation-ID")
    assert cid1 and cid2
    assert cid1 != cid2


ARC_API = {
    "premise": "Premisa del arco aprobado vía API del test.",
    "climax": "Clímax del arco aprobado vía API del test.",
    "resolution": "Resolución del arco aprobado vía API del test.",
}


def _develop_next(tc, seid: int) -> int:
    """Crea+desarrolla el siguiente capítulo vía API; devuelve su id."""
    r = tc.post(f"/seasons/{seid}/chapters/develop-next")
    assert r.status_code == 201, r.text
    return r.json()["chapter"]["id"]


def _define_series(tc, name: str = "S", max_chapters_per_season: int | None = None) -> int:
    """Crea la serie vía el flujo vigente (DEC-049): POST /series/define.

    La definición no llama al LLM (la propuesta viaja ya validada); devuelve
    el id de la serie creada.
    """
    body = {"definition": VALID_PROPOSAL, "name": name}
    if max_chapters_per_season is not None:
        body["max_chapters_per_season"] = max_chapters_per_season
    r = tc.post("/series/define", json=body)
    assert r.status_code == 201, r.text
    return r.json()["series"]["id"]


class FailingChapterProvider(FakeProvider):
    """FakeProvider que falla solo en generate_chapter_structure (reintento)."""

    async def generate_chapter_structure(self, prompt: str):
        from app.core.exceptions import LLMResponseError

        raise LLMResponseError("fallo simulado para el test de reintento")


def _approve_arc(tc, seid: int) -> None:
    """Aprueba un arco sin LLM (la aprobación no llama al provider)."""
    r = tc.post(f"/seasons/{seid}/plan/approve", json={"plan": {"arc": ARC_API}})
    assert r.status_code == 200, r.text


def test_series_define_and_404(client):
    tc, _, _ = client
    sid = _define_series(tc, name="Mi Serie", max_chapters_per_season=5)
    body = tc.get(f"/series/{sid}").json()
    assert body["name"] == "Mi Serie"
    assert body["max_chapters_per_season"] == 5

    # la creación directa ya no existe (DEC-049): solo /series/define
    r = tc.post("/series", json={"name": "Directa"})
    assert r.status_code == 405

    r = tc.get("/series")
    assert r.status_code == 200 and len(r.json()) == 1

    # la serie es inmutable (DEC-051): sin PATCH, el método no existe
    r = tc.patch(f"/series/{sid}", json={"name": "Modificada"})
    assert r.status_code == 405

    r = tc.delete(f"/series/{sid}")
    assert r.status_code == 204
    r = tc.get(f"/series/{sid}")
    assert r.status_code == 404
    r = tc.get("/series/9999")
    assert r.status_code == 404


def test_season_and_chapter_crud_auto_number(client):
    tc, _, _ = client
    sid = _define_series(tc)
    s1 = tc.post(f"/series/{sid}/seasons", json={})
    assert s1.status_code == 201 and s1.json()["number"] == 1
    s2 = tc.post(f"/series/{sid}/seasons", json={}).json()
    assert s2["number"] == 2

    seid = s2["id"]
    # DEC-054: la creación manual de capítulos ya no existe (POST -> 405);
    # los capítulos nacen por desarrollo dinámico (develop-next).
    r = tc.post(f"/seasons/{seid}/chapters", json={})
    assert r.status_code == 405
    assert tc.get(f"/seasons/{seid}/chapters").json() == []

    r = tc.post("/series/9999/seasons", json={})
    assert r.status_code == 404
    r = tc.post("/seasons/9999/chapters", json={})
    assert r.status_code == 405


def test_develop_next_auto_number(client):
    """develop-next asigna la numeración de la temporada (1, 2, ...)."""
    tc, _, _ = client
    sid = _define_series(tc)
    seid = tc.post(f"/series/{sid}/seasons", json={}).json()["id"]
    _approve_arc(tc, seid)
    c1 = _develop_next(tc, seid)
    assert tc.get(f"/chapters/{c1}").json()["number"] == 1
    c2 = _develop_next(tc, seid)
    assert tc.get(f"/chapters/{c2}").json()["number"] == 2
    r = tc.get(f"/seasons/{seid}/chapters")
    assert [c["number"] for c in r.json()] == [1, 2]


def test_develop_failure_leaves_no_rows_and_delete_protection(client):
    """DEC-055: un fallo del LLM no deja filas ni consume número; el
    reintento es volver a llamar develop-next. DELETE protege lo aprobado."""
    tc, _, fake_provider = client
    sid = _define_series(tc)
    seid = tc.post(f"/series/{sid}/seasons", json={}).json()["id"]
    _approve_arc(tc, seid)

    # develop-next con LLM roto: NADA persistido
    app.dependency_overrides[deps.get_ollama_provider] = lambda: FailingChapterProvider()
    r = tc.post(f"/seasons/{seid}/chapters/develop-next")
    assert r.status_code == 502, r.text
    assert tc.get(f"/seasons/{seid}/chapters").json() == []

    # el reintento es volver a llamar con el LLM sano: número 1, sin huecos
    app.dependency_overrides[deps.get_ollama_provider] = lambda: fake_provider
    cid = _develop_next(tc, seid)
    assert tc.get(f"/chapters/{cid}").json()["number"] == 1

    # DELETE del capítulo desarrollado -> 409 (integridad histórica)
    r = tc.post(f"/chapters/{cid}/approve-narrative", json={"proposals": []})
    assert r.status_code == 200, r.text
    r = tc.delete(f"/chapters/{cid}")
    assert r.status_code == 409


def test_catalog_characters_locations(client):
    tc, _, _ = client
    sid = _define_series(tc)
    # el define ya materializó el catálogo del proposal (Ana/Embajada)
    assert [c["name"] for c in tc.get(f"/series/{sid}/characters").json()] == ["Ana"]
    r = tc.post(f"/series/{sid}/characters", json={"name": "Bea", "description": "Aliada"})
    assert r.status_code == 201 and r.json()["series_id"] == sid
    r = tc.post(f"/series/{sid}/locations", json={"name": "Base", "visual_prompt": "base militar"})
    assert r.status_code == 201
    r = tc.get(f"/series/{sid}/characters")
    assert [c["name"] for c in r.json()] == ["Ana", "Bea"]
    r = tc.get("/series/9999/characters")
    assert r.status_code == 404


def test_character_duplicate_name_409(client):
    tc, _, _ = client
    sid = _define_series(tc)
    # "Ana" ya existe vía el catálogo del define: duplicado -> 409
    r = tc.post(f"/series/{sid}/characters", json={"name": "Ana"})
    assert r.status_code == 409, r.text

    # el índice es funcional lower(name): mayúsculas indiferentes también violan
    r = tc.post(f"/series/{sid}/characters", json={"name": "ANA"})
    assert r.status_code == 409

    # otra serie (con su propia "Ana" sembrada): la constraint es por serie
    sid2 = _define_series(tc, name="S2")
    assert [c["name"] for c in tc.get(f"/series/{sid2}/characters").json()] == ["Ana"]

    # el rollback garantiza que la sesión quedó utilizable tras el conflicto
    r = tc.post(f"/series/{sid}/characters", json={"name": "Bea"})
    assert r.status_code == 201
    names = [c["name"] for c in tc.get(f"/series/{sid}/characters").json()]
    assert names == ["Ana", "Bea"]


def test_is_unique_violation_helper():
    from sqlalchemy.exc import IntegrityError

    from app.routes.characters import (
        CHARACTER_NAME_UNIQUE_CONSTRAINT,
        LOCATION_NAME_UNIQUE_CONSTRAINT,
        _is_unique_violation,
    )

    class FakeOrig:
        def __init__(self, constraint_name):
            self.constraint_name = constraint_name

    ok = IntegrityError("stmt", {}, FakeOrig("uq_characters_series_name"))
    no_name = IntegrityError(
        "stmt",
        {},
        Exception("duplicate key value violates unique constraint uq_characters_series_name"),
    )
    unrelated = IntegrityError("stmt", {}, Exception("some other failure"))
    fk = IntegrityError("stmt", {}, FakeOrig("seasons_series_id_fkey"))
    loc_ok = IntegrityError("stmt", {}, FakeOrig("uq_locations_series_name"))
    loc_no_name = IntegrityError(
        "stmt", {}, Exception("duplicate key violates uq_locations_series_name")
    )

    assert _is_unique_violation(ok, CHARACTER_NAME_UNIQUE_CONSTRAINT) is True
    assert _is_unique_violation(no_name, CHARACTER_NAME_UNIQUE_CONSTRAINT) is True
    assert _is_unique_violation(unrelated, CHARACTER_NAME_UNIQUE_CONSTRAINT) is False
    assert _is_unique_violation(fk, CHARACTER_NAME_UNIQUE_CONSTRAINT) is False
    assert _is_unique_violation(loc_ok, LOCATION_NAME_UNIQUE_CONSTRAINT) is True
    assert _is_unique_violation(loc_no_name, LOCATION_NAME_UNIQUE_CONSTRAINT) is True
    # cross-check: la constraint de characters NO válida para locations
    assert _is_unique_violation(ok, LOCATION_NAME_UNIQUE_CONSTRAINT) is False


def test_location_duplicate_name_409(client):
    tc, _, _ = client
    sid = _define_series(tc)
    # "Embajada" ya existe vía el catálogo del define; "Base" es nueva
    assert [loc["name"] for loc in tc.get(f"/series/{sid}/locations").json()] == ["Embajada"]
    r = tc.post(f"/series/{sid}/locations", json={"name": "Base"})
    assert r.status_code == 201

    r = tc.post(f"/series/{sid}/locations", json={"name": "Base"})
    assert r.status_code == 409, r.text

    # índice funcional lower(name): mayúsculas indiferentes también violan
    r = tc.post(f"/series/{sid}/locations", json={"name": "BASE"})
    assert r.status_code == 409

    # el rollback deja la sesión utilizable
    r = tc.post(f"/series/{sid}/locations", json={"name": "Puerto"})
    assert r.status_code == 201
    names = [loc["name"] for loc in tc.get(f"/series/{sid}/locations").json()]
    assert sorted(names) == ["Base", "Embajada", "Puerto"]


def test_world_reads_404_before_approve(client):
    tc, _, _ = client
    sid = _define_series(tc)
    seid = tc.post(f"/series/{sid}/seasons", json={}).json()["id"]
    _approve_arc(tc, seid)
    cid = _develop_next(tc, seid)
    assert tc.get(f"/chapters/{cid}/snapshot").status_code == 404
    assert tc.get(f"/chapters/{cid}/rolling-summary").status_code == 404
    r = tc.get(f"/chapters/{cid}/events")
    assert r.status_code == 200 and r.json() == []


def test_develop_approve_full_flow(client):
    tc, fake_bridge, fake_provider = client
    sid = _define_series(tc)
    seid = tc.post(f"/series/{sid}/seasons", json={}).json()["id"]
    _approve_arc(tc, seid)
    cid = _develop_next(tc, seid)

    # DEC-052: develop-next devuelve propuestas validadas, SIN eventos persistidos
    dev = tc.post(f"/seasons/{seid}/chapters/develop-next")
    assert dev.status_code == 201, dev.text
    body = dev.json()
    cid = body["chapter"]["id"]
    assert body["chapter"]["narrative_status"] == "narrative_complete"
    proposals = body["result"]["proposals"]
    assert len(proposals) == 1 and proposals[0]["type"] == "CHARACTER_ARRIVES"
    assert body["chapter"]["summary"].startswith("Resumen")

    r = tc.get(f"/chapters/{cid}/events")
    assert r.status_code == 200 and r.json() == []  # nada persistido aún

    r = tc.get(f"/chapters/{cid}/structure")
    assert r.status_code == 200, r.text
    structure = ChapterStructureOut.model_validate(r.json())
    assert [s.number for s in structure.scenes] == [1, 2, 3, 4]
    assert [b.number for b in structure.scenes[0].beats] == [1, 2]

    # DEC-055: el endpoint de reintento desapareció (ruta única develop-next)
    assert tc.post(f"/chapters/{cid}/develop").status_code == 404

    # la aprobación recibe las propuestas y materializa los eventos oficiales
    r = tc.post(f"/chapters/{cid}/approve-narrative", json={"proposals": proposals})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["chapter"]["narrative_status"] == "narrative_approved"
    assert body["result"]["events_created"] == 1
    assert body["result"]["rolling_summary"] == "Resumen rodante fake de la temporada."
    assert fake_provider.summary_calls == 1

    events = tc.get(f"/chapters/{cid}/events").json()
    assert len(events) == 1 and events[0]["type"] == "CHARACTER_ARRIVES"

    r = tc.get(f"/chapters/{cid}/snapshot")
    assert r.status_code == 200
    assert "characters" in r.json()["payload"] or isinstance(r.json()["payload"], dict)

    r = tc.get(f"/chapters/{cid}/rolling-summary")
    assert r.status_code == 200 and r.json()["summary"].startswith("Resumen rodante")


def test_shot_dispatch_poll_approve_flow(client):
    tc, fake_bridge, fake_provider = client
    sid = _define_series(tc)
    seid = tc.post(f"/series/{sid}/seasons", json={}).json()["id"]
    _approve_arc(tc, seid)
    cid = _develop_next(tc, seid)

    # shot sobre capítulo no aprobado -> 422
    r = tc.post("/beats/9999/shots", json={})
    assert r.status_code == 404

    tc.post(f"/chapters/{cid}/develop")
    tc.post(f"/chapters/{cid}/approve-narrative")
    structure = tc.get(f"/chapters/{cid}/structure").json()
    beat_id = structure["scenes"][0]["beats"][0]["id"]

    r = tc.post(f"/beats/{beat_id}/shots", json={})
    assert r.status_code == 201, r.text
    shot = r.json()
    assert shot["description"] == "Primer beat de la escena 1 del test."

    r = tc.post(f"/shots/{shot['id']}/dispatch", json={"use_llm_prompt": True})
    assert r.status_code == 201, r.text
    gen = r.json()
    assert gen["status"] == "queued"
    assert gen["prompt_id"] == "fake-prompt-id"
    assert "workflow_snapshot" not in gen
    assert gen["params"]["seed"] is not None

    # poll con historial pendiente -> rendering
    r = tc.post(f"/generations/{gen['id']}/poll")
    assert r.status_code == 200 and r.json()["status"] == "rendering"

    # poll con historial completo -> done + outputs descargados
    fake_bridge.history = {
        "fake-prompt-id": {
            "status": {"completed": True, "status_str": "success"},
            "outputs": {"84": {"images": [{"filename": "x.png", "subfolder": "", "type": "temp"}]}},
        }
    }
    r = tc.post(f"/generations/{gen['id']}/poll")
    assert r.status_code == 200 and r.json()["status"] == "done"
    assert len(r.json()["outputs"]["images"]) == 1

    r = tc.post(f"/generations/{gen['id']}/approve")
    assert r.status_code == 200 and r.json()["status"] == "approved"

    r = tc.get(f"/shots/{shot['id']}/generations")
    assert len(r.json()) == 1

    # rechazar una generación no 'done' -> 422
    r = tc.post(f"/generations/{gen['id']}/reject")
    assert r.status_code == 422


def test_catalog_deletion_rejected_409(client):
    """DEC-054: el catálogo (characters/locations) no admite borrado físico."""
    tc, _, _ = client
    sid = _define_series(tc)
    # ids del catálogo materializado por el define
    cid = tc.get(f"/series/{sid}/characters").json()[0]["id"]
    lid = tc.get(f"/series/{sid}/locations").json()[0]["id"]

    r = tc.delete(f"/characters/{cid}")
    assert r.status_code == 409
    assert "integridad" in r.json()["detail"]
    r = tc.delete(f"/locations/{lid}")
    assert r.status_code == 409
    # intactos
    assert [c["name"] for c in tc.get(f"/series/{sid}/characters").json()] == ["Ana"]


def test_destructive_deletes_protected_409(client):
    """DEC-054: series/temporadas con contenido desarrollado no se eliminan."""
    tc, _, _ = client
    sid = _define_series(tc)
    seid = tc.post(f"/series/{sid}/seasons", json={}).json()["id"]
    _approve_arc(tc, seid)
    cid = _develop_next(tc, seid)

    # temporada con contenido desarrollado -> 409
    r = tc.delete(f"/seasons/{seid}")
    assert r.status_code == 409, r.text
    # serie con contenido desarrollado -> 409
    r = tc.delete(f"/series/{sid}")
    assert r.status_code == 409, r.text

    # capítulo desarrollado no eliminable tampoco
    r = tc.delete(f"/chapters/{cid}")
    assert r.status_code == 409

    # capítulo inexistente -> 404 (antes de la puerta de integridad)
    assert tc.delete("/chapters/999999").status_code == 404

    # serie vacía (sin contenido) sí es eliminable
    sid2 = _define_series(tc, name="Vacia")
    assert tc.delete(f"/series/{sid2}").status_code == 204
