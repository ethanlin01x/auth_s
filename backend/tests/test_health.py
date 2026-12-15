from httpx import ASGITransport, AsyncClient

from app.main import app


async def test_root_endpoint() -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.get("/")
        assert response.status_code == 200
        data = response.json()
        assert data["docs"] == "/docs"
