"""The scratch verifier's spending guard, with no credentials or network access."""

import importlib.util
import json
from pathlib import Path

import httpx
import pytest

spec = importlib.util.spec_from_file_location("dialogue_verifier", Path(__file__).parents[2] / "tools/verify_dialogue_roles.py")
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


@pytest.mark.parametrize("cap", [1, 12, 20])
def test_physical_requests_including_retries_stop_at_the_configured_cap(tmp_path, monkeypatch, cap):
    monkeypatch.setattr(verifier, "CAP_REQUESTS", cap)
    seen = []

    def reply(request):
        seen.append(request)
        return httpx.Response(200, json={"usage": {"prompt_tokens": 100, "completion_tokens": 20}})

    for _ in range(cap):
        with httpx.Client(transport=verifier.CappedTransport(tmp_path, httpx.MockTransport(reply))) as client:
            assert client.post(verifier.llm.GEMINI_URL + "chat/completions", json={"model": verifier.MODEL}).status_code == 200
    with (httpx.Client(transport=verifier.CappedTransport(tmp_path, httpx.MockTransport(reply))) as client,
          pytest.raises(RuntimeError, match="cap reached")):
        client.post(verifier.llm.GEMINI_URL + "chat/completions", json={"model": verifier.MODEL})
    entries = json.loads((tmp_path / "usage.json").read_text())
    assert len(seen) == len(entries) == cap
    assert all(e["micro_usd"] == 80 and e["usage"] == "actual" for e in entries)


@pytest.mark.parametrize("failure", ["http_error", "missing_usage", "transport_error"])
def test_unknown_usage_keeps_reservations_and_stops_before_fifty_cents(tmp_path, failure):
    seen = []

    def reply(request):
        seen.append(request)
        if failure == "transport_error":
            raise httpx.ConnectError("synthetic connection failure")
        return httpx.Response(503 if failure == "http_error" else 200, json={})

    for _ in range(3):  # about $0.165 reserved each; the fourth would exceed $0.50
        with httpx.Client(transport=verifier.CappedTransport(tmp_path, httpx.MockTransport(reply))) as client:
            try:
                client.post(verifier.llm.GEMINI_URL + "chat/completions", json={"model": verifier.MODEL})
            except httpx.ConnectError:
                assert failure == "transport_error"
    with (httpx.Client(transport=verifier.CappedTransport(tmp_path, httpx.MockTransport(reply))) as client,
          pytest.raises(RuntimeError, match="cap reached")):
        client.post(verifier.llm.GEMINI_URL + "chat/completions", json={"model": verifier.MODEL})
    entries = json.loads((tmp_path / "usage.json").read_text())
    assert len(seen) == len(entries) == 3
    assert 0 < sum(e["micro_usd"] for e in entries) <= verifier.CAP_MICRO_USD
    assert all(e["usage"] == "unknown" for e in entries)


@pytest.mark.parametrize("url, model", [("https://example.com/v1/chat/completions", verifier.MODEL),
                                        ("http://generativelanguage.googleapis.com/v1beta/openai/chat/completions", verifier.MODEL),
                                        ("https://generativelanguage.googleapis.com:8443/v1beta/openai/chat/completions", verifier.MODEL),
                                        (verifier.llm.GEMINI_URL + "chat/completions", "other-model")])
def test_unapproved_destination_or_model_never_reaches_the_transport(tmp_path, url, model):
    seen = []
    with (httpx.Client(transport=verifier.CappedTransport(tmp_path, httpx.MockTransport(lambda r: seen.append(r)))) as client,
          pytest.raises(RuntimeError, match="approved Gemini")):
        client.post(url, json={"model": model})
    assert seen == [] and not (tmp_path / "usage.json").exists()


@pytest.mark.parametrize("field", ["max_tokens", "max_completion_tokens"])
def test_a_request_cannot_raise_the_reserved_output_bound(tmp_path, field):
    seen = []
    with (httpx.Client(transport=verifier.CappedTransport(tmp_path, httpx.MockTransport(lambda r: seen.append(r)))) as client,
          pytest.raises(RuntimeError, match="output limit")):
        client.post(verifier.llm.GEMINI_URL + "chat/completions", json={"model": verifier.MODEL, field: verifier.GEMINI_OUTPUT + 1})
    assert seen == [] and not (tmp_path / "usage.json").exists()
