import httpx


def test_unauthenticated_request_is_rejected(api_url: str) -> None:
    r = httpx.get(f"{api_url}/v1/files", timeout=5.0)
    assert r.status_code == 401


def test_invalid_key_is_rejected(api_url: str) -> None:
    r = httpx.get(
        f"{api_url}/v1/files",
        headers={"Authorization": "Bearer rag_invalid_token_xyz"},
        timeout=5.0,
    )
    assert r.status_code == 401


def test_authenticated_request_succeeds(client: httpx.Client) -> None:
    r = client.get("/v1/files")
    assert r.status_code == 200
    assert isinstance(r.json(), list)
