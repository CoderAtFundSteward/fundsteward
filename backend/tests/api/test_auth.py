import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_signup(client: AsyncClient):
    resp = await client.post(
        "/api/v1/auth/signup",
        json={"email": "test@example.com", "password": "securepass", "full_name": "Test User"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["token_type"] == "bearer"


@pytest.mark.asyncio
async def test_signup_duplicate(client: AsyncClient):
    payload = {"email": "dup@example.com", "password": "pass"}
    await client.post("/api/v1/auth/signup", json=payload)
    resp = await client.post("/api/v1/auth/signup", json=payload)
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_login(client: AsyncClient):
    email, password = "login@example.com", "mypassword"
    await client.post("/api/v1/auth/signup", json={"email": email, "password": password})
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    assert "access_token" in resp.json()


@pytest.mark.asyncio
async def test_login_wrong_password(client: AsyncClient):
    email = "wrong@example.com"
    await client.post("/api/v1/auth/signup", json={"email": email, "password": "correct"})
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": "wrong"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_me(client: AsyncClient):
    email = "me@example.com"
    signup = await client.post(
        "/api/v1/auth/signup", json={"email": email, "password": "pass123"}
    )
    token = signup.json()["access_token"]
    resp = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert resp.json()["email"] == email
