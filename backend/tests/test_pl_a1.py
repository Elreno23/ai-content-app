"""Tests del flujo PL-A1: definición de serie generada por LLM.

Generar -> propuesta (sin tocar characters ni bible) -> aprobar ->
materializa catálogo + sincroniza biblia -> regenerar v2 -> aprobar ->
v1 superseded. El PATCH manual de bible crea versión 'manual' aprobada.
"""

import app.dependencies as deps
from app.main import app
from app.schemas.parsers.series_parser import SeriesDefinitionOutput

V1 = {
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


def _definition_provider() -> "FakeDefinitionProvider":
    """Reemplaza el FakeProvider del fixture por uno que sabe de definiciones."""
    fake = FakeDefinitionProvider()
    app.dependency_overrides[deps.get_ollama_provider] = lambda: fake
    return fake


class FakeDefinitionProvider:
    """BaseAIProvider mínimo: definición fija, contador de versiones."""

    def __init__(self):
        self.calls = 0

    def _definition(self, title: str) -> dict:
        payload = dict(V1, title=title)
        payload["main_characters"] = [dict(V1["main_characters"][0])]
        return payload

    async def generate_series_definition(self, prompt: str):
        self.calls += 1
        title = f"Serie v{self.calls}"
        return SeriesDefinitionOutput.model_validate(
            {"series_definition": self._definition(title)}
        ).series_definition

    # métodos requeridos por la interfaz si algún otro servicio toca el fake
    async def generate_chapter_structure(self, prompt):  # pragma: no cover
        raise NotImplementedError

    async def generate_rolling_summary(self, prompt):  # pragma: no cover
        raise NotImplementedError

    async def generate_image_prompt(self, *a, **k):  # pragma: no cover
        raise NotImplementedError


def test_pl_a1_full_flow(client):
    tc, _, _ = client
    fake = _definition_provider()

    # 1) generación desde cero (brief opcional: sin brief)
    r = tc.post("/series/generate", json={})
    assert r.status_code == 200, r.text
    d1 = r.json()
    sid = d1["series_id"]
    assert d1["status"] == "proposed"
    assert d1["source"] == "llm"
    assert d1["version_number"] == 1
    assert d1["payload"]["title"].startswith("Serie v")

    # la serie se creó con el título propuesto (micro-decisión 2)
    series = tc.get(f"/series/{sid}").json()
    assert series["name"] == d1["payload"]["title"]

    # 2) la propuesta NO tocó characters ni bible (aprobación humana)
    assert tc.get(f"/series/{sid}/characters").json() == []
    assert series["bible"] is None

    # 3) aprobar v1 -> characters materializados + bible sincronizada
    r = tc.post(f"/series/{sid}/definitions/{d1['id']}/approve")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["definition"]["status"] == "approved"
    assert [c["name"] for c in body["characters"]] == ["Ana"]
    bible = body["series"]["bible"]
    assert bible["endgame"].startswith("Expone")
    assert "main_characters" not in bible  # el catálogo son filas, no la biblia

    # personajes reales consultables
    chars = tc.get(f"/series/{sid}/characters").json()
    assert [c["name"] for c in chars] == ["Ana"]
    locs = tc.get(f"/series/{sid}/locations").json()
    assert [l["name"] for l in locs] == ["Embajada"]

    # 4) regenerar -> v2 proposed; aprobar -> v1 superseded
    r = tc.post(f"/series/{sid}/definitions/generate", json={"brief": "sobre espías"})
    assert r.status_code == 200, r.text
    d2 = r.json()
    assert d2["version_number"] == 2 and d2["status"] == "proposed"
    r = tc.post(f"/series/{sid}/definitions/{d2['id']}/approve")
    assert r.status_code == 200

    history = tc.get(f"/series/{sid}/definitions").json()
    statuses = {d["version_number"]: d["status"] for d in history}
    assert statuses == {1: "superseded", 2: "approved"}

    # 5) aprobar una ya superseded -> 422
    r = tc.post(f"/series/{sid}/definitions/{d1['id']}/approve")
    assert r.status_code == 422

    # 6) definición de otra serie -> 404 en approve cruzado
    r = tc.post("/series/generate", json={})
    d3 = r.json()
    r = tc.post(f"/series/{sid}/definitions/{d3['id']}/approve")
    assert r.status_code == 404


def test_manual_bible_patch_creates_version(client):
    tc, _, _ = client
    _definition_provider()

    sid = tc.post("/series", json={"name": "Manual"}).json()["id"]

    # PATCH solo de nombre: NO genera versión
    tc.patch(f"/series/{sid}", json={"name": "Manual 2"})
    assert tc.get(f"/series/{sid}/definitions").json() == []

    # PATCH de bible: genera versión manual aprobada y demota la activa previa
    r = tc.patch(f"/series/{sid}", json={"bible": {"tone": "noir"}})
    assert r.status_code == 200
    history = tc.get(f"/series/{sid}/definitions").json()
    assert len(history) == 1
    v1 = history[0]
    assert v1["source"] == "manual" and v1["status"] == "approved"
    assert v1["payload"] == {"tone": "noir"}

    # segunda edición: v2 manual aprobada, v1 superseded
    tc.patch(f"/series/{sid}", json={"bible": {"tone": "thriller"}})
    history = tc.get(f"/series/{sid}/definitions").json()
    assert {d["version_number"]: d["status"] for d in history} == {
        1: "superseded", 2: "approved",
    }
