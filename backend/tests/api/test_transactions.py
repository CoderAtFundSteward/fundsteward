import pytest
from httpx import AsyncClient


async def _auth_headers(client: AsyncClient, email: str = "txn@example.com") -> dict:
    resp = await client.post(
        "/api/v1/auth/signup", json={"email": email, "password": "pass123"}
    )
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_list_transactions_no_company(client: AsyncClient):
    headers = await _auth_headers(client, "notxn@example.com")
    resp = await client.get("/api/v1/transactions", headers=headers)
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_list_transactions_empty(client: AsyncClient):
    headers = await _auth_headers(client, "emptytxn@example.com")
    # create company first
    await client.post("/api/v1/companies", json={"name": "Acme"}, headers=headers)
    resp = await client.get("/api/v1/transactions", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 0
    assert body["items"] == []
