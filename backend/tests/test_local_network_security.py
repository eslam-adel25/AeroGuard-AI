from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.main import create_local_app


def test_local_app_rejects_untrusted_host_header():
    app = create_local_app(
        database_engine=create_engine("sqlite://"),
        start_local_runtime=False,
    )
    with TestClient(app) as client:
        response = client.get("/openapi.json", headers={"host": "attacker.test"})
    assert response.status_code == 400
