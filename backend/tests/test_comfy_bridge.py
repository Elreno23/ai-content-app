import asyncio

import httpx
import pytest

from app.core.exceptions import (
    ComfyUIConnectionError,
    ComfyUIResponseError,
    ComfyUITimeoutError,
    ComfyUIWorkflowError,
)
from app.services.ai.visual_bridge import ComfyUIBridge

SUCCESS_RESPONSE = {
    "prompt_id": "11111111-2222-3333-4444-555555555555",
    "number": 0,
    "node_errors": {},
}


def mock_client(monkeypatch, handler):
    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs.pop("timeout", None)
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)
    return ComfyUIBridge()


def run(coro):
    return asyncio.run(coro)


def test_success_returns_prompt_id(monkeypatch):
    def handler(request):
        assert request.url.path == "/prompt"
        return httpx.Response(200, json=SUCCESS_RESPONSE)

    bridge = mock_client(monkeypatch, handler)
    submission = run(bridge.submit_prompt("Juan llega a la casa."))
    assert submission.prompt_id == SUCCESS_RESPONSE["prompt_id"]
    assert (
        submission.workflow_snapshot["prompt"]["28"]["inputs"]["value"] == "Juan llega a la casa."
    )


def test_node_errors_raises_response_error(monkeypatch):
    def handler(request):
        return httpx.Response(
            200,
            json={**SUCCESS_RESPONSE, "node_errors": {"82": {"errors": ["boom"]}}},
        )

    bridge = mock_client(monkeypatch, handler)
    with pytest.raises(ComfyUIResponseError, match="errores de nodos"):
        run(bridge.submit_prompt("Juan llega a la casa."))


def test_rejection_raises_response_error(monkeypatch):
    def handler(request):
        return httpx.Response(400, json={"error": {"type": "missing_node_type"}})

    bridge = mock_client(monkeypatch, handler)
    with pytest.raises(ComfyUIResponseError, match="status 400"):
        run(bridge.submit_prompt("Juan llega a la casa."))


def test_invalid_json_raises_response_error(monkeypatch):
    def handler(request):
        return httpx.Response(200, text="no-json")

    bridge = mock_client(monkeypatch, handler)
    with pytest.raises(ComfyUIResponseError, match="no es un JSON válido"):
        run(bridge.submit_prompt("Juan llega a la casa."))


def test_missing_prompt_id_raises_response_error(monkeypatch):
    def handler(request):
        return httpx.Response(200, json={"number": 1, "node_errors": {}})

    bridge = mock_client(monkeypatch, handler)
    with pytest.raises(ComfyUIResponseError, match="prompt_id"):
        run(bridge.submit_prompt("Juan llega a la casa."))


def test_timeout_raises_timeout_error(monkeypatch):
    def handler(request):
        raise httpx.ReadTimeout("simulated timeout")

    bridge = mock_client(monkeypatch, handler)
    with pytest.raises(ComfyUITimeoutError):
        run(bridge.submit_prompt("Juan llega a la casa."))


def test_connect_error_raises_connection_error(monkeypatch):
    def handler(request):
        raise httpx.ConnectError("simulated connection refused")

    bridge = mock_client(monkeypatch, handler)
    with pytest.raises(ComfyUIConnectionError):
        run(bridge.submit_prompt("Juan llega a la casa."))


def test_injection_targets_positive_node():
    """DEC-057: el prompt se inyecta en el campo `value` del nodo 28; sin
    negative (FLUX no usa prompt negativo)."""
    bridge = ComfyUIBridge()
    submission = bridge.build_submission("TEXTO-INJECT")
    assert submission.workflow_snapshot["prompt"]["28"]["inputs"]["value"] == "TEXTO-INJECT"
    assert submission.params["workflow"] == "flux3_klein_base_int8_t2i"


def test_workflow_values_exposed_via_config():
    """DEC-056/057: los valores del workflow se consumen directo de config."""
    bridge = ComfyUIBridge()
    assert bridge.config.prompt_token_limit is None  # FLUX/T5: sin límite
    assert bridge.config.negative_node_id is None


def test_invalid_workflow_raises_workflow_error(tmp_path):
    bad_workflow = tmp_path / "bad.json"
    bad_workflow.write_text('{"28": {"class_type": "OtroNodo", "inputs": {}}}', encoding="utf-8")
    with pytest.raises(ComfyUIWorkflowError):
        ComfyUIBridge(workflow_path=bad_workflow)


def test_missing_workflow_file_raises_workflow_error(tmp_path):
    with pytest.raises(ComfyUIWorkflowError):
        ComfyUIBridge(workflow_path=tmp_path / "inexistente.json")


# ---------- instancia remota (RunPod Secure Cloud, DEC-056) ----------


def test_remote_base_url_https(monkeypatch):
    def handler(request):
        assert request.url.scheme == "https"
        assert request.url.host == "pod.proxy.runpod.net"
        assert request.url.path == "/prompt"
        return httpx.Response(200, json=SUCCESS_RESPONSE)

    bridge = mock_client(monkeypatch, handler)
    bridge = ComfyUIBridge(base_url="https://pod.proxy.runpod.net")
    run(bridge.submit_prompt("prompt de prueba"))


def test_auth_header_sent_on_all_calls(monkeypatch):
    seen = []

    def handler(request):
        seen.append((request.url.path, request.headers.get("x-runpod-auth")))
        return httpx.Response(200, json=SUCCESS_RESPONSE)

    bridge = mock_client(monkeypatch, handler)
    bridge = ComfyUIBridge(auth_header="X-RunPod-Auth: secret-token")
    run(bridge.submit_prompt("prompt"))
    run(bridge.get_history("pid"))
    run(bridge.get_output("img.png"))
    assert seen == [
        ("/prompt", "secret-token"),
        ("/history/pid", "secret-token"),
        ("/view", "secret-token"),
    ]


def test_no_auth_header_by_default(monkeypatch):
    def handler(request):
        assert "x-runpod-auth" not in request.headers
        return httpx.Response(200, json=SUCCESS_RESPONSE)

    bridge = mock_client(monkeypatch, handler)
    run(bridge.submit_prompt("prompt"))


def test_timeouts_from_constructor():
    bridge = ComfyUIBridge(submit_timeout=90, history_timeout=45, output_timeout=300)
    assert bridge.submit_timeout == 90
    assert bridge.history_timeout == 45
    assert bridge.output_timeout == 300


def test_401_gives_credentials_hint(monkeypatch):
    def handler(request):
        return httpx.Response(401, text="unauthorized")

    bridge = mock_client(monkeypatch, handler)
    with pytest.raises(ComfyUIResponseError, match="credenciales de acceso"):
        run(bridge.submit_prompt("prompt"))


def test_403_on_history_gives_credentials_hint(monkeypatch):
    def handler(request):
        return httpx.Response(403, text="forbidden")

    bridge = mock_client(monkeypatch, handler)
    with pytest.raises(ComfyUIResponseError, match="credenciales de acceso"):
        run(bridge.get_history("pid"))
