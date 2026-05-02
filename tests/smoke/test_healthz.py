import httpx


def test_healthz_returns_ok(api_url: str) -> None:
    r = httpx.get(f"{api_url}/healthz", timeout=5.0)
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
