from fastapi import status
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

from dance_crm.main import app


class SamplePayload(BaseModel):
    name: str


@app.post("/api/v1/_test-validation")
async def _validation_probe(payload: SamplePayload) -> dict[str, str]:
    return {"name": payload.name}


@app.get("/api/v1/_test-crash")
async def _crash_probe() -> None:
    raise RuntimeError("Sensitive database details")


async def test_health(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_not_found_error_format(client: AsyncClient) -> None:
    response = await client.get("/api/v1/does-not-exist")

    assert response.status_code == status.HTTP_404_NOT_FOUND
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    assert body["error"]["code"] == "NOT_FOUND"


async def test_validation_error_normalized_to_400(client: AsyncClient) -> None:
    response = await client.post("/api/v1/_test-validation", json={"name": 12345})

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "errors" in body["error"]["details"]


async def test_internal_error_hides_details() -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://testserver",
    ) as crash_client:
        response = await crash_client.get("/api/v1/_test-crash")

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    body = response.json()
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert "Sensitive database details" not in response.text
    assert "Traceback" not in response.text
