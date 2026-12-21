from fastapi.testclient import TestClient

from twobrain_rec_server.main import create_app


def test_extension_privacy_page_renders_local_bridge_disclosure() -> None:
    app = create_app()
    client = TestClient(app)
    response = client.get("/privacy/extension")
    assert response.status_code == 200
    body = response.text
    assert "GRAF Meeting Bridge" in body
    assert "pro.2brain.graf.bridge" in body
    assert "origin" in body
    assert "English Summary" in body
    assert "yan@shishenya.ru" in body
