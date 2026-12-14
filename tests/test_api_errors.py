from unittest.mock import MagicMock, Mock

import psycopg
import pytest

from app import create_app, db


@pytest.fixture
def app_without_database(monkeypatch):
    connection = MagicMock()
    connection.execute.return_value.fetchone.return_value = {"present": True}
    monkeypatch.setattr("app.connect", lambda _url: connection)
    return create_app({"DATABASE_URL": "unused"})


def test_api_returns_503_when_database_is_down(app_without_database, monkeypatch):
    connect = Mock(side_effect=psycopg.OperationalError("connection refused"))
    monkeypatch.setattr(db, "connect", connect)
    client = app_without_database.test_client()

    response = client.get("/api/posts")

    assert response.status_code == 503
    assert response.get_json() == {
        "error": "데이터베이스에 연결할 수 없습니다. PostgreSQL 이 켜져 있는지 확인하세요"
    }
    assert client.get("/").status_code == 200
    connect.assert_called_once_with("unused")


@pytest.mark.parametrize("error", [psycopg.errors.CheckViolation("constraint"), RuntimeError("unexpected")])
def test_api_returns_500_for_other_errors(app_without_database, monkeypatch, error):
    monkeypatch.setattr(db, "connect", Mock(side_effect=error))

    response = app_without_database.test_client().get("/api/posts")

    assert response.status_code == 500
    assert response.get_json() == {"error": "서버 오류가 발생했습니다"}


def test_non_api_database_error_still_returns_500(app_without_database, monkeypatch):
    monkeypatch.setattr(db, "connect", Mock(side_effect=psycopg.OperationalError("connection refused")))

    @app_without_database.get("/api-page")
    def page():
        return db.get_db()

    response = app_without_database.test_client().get("/api-page")

    assert response.status_code == 500
    assert response.mimetype == "text/html"
