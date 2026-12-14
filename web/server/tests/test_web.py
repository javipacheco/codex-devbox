import pytest
from fastapi.testclient import TestClient

from server import create_app


def test_independent_web_server(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_WEB_API_BASE_URL", "http://api.example.test:8000/v1/")
    (tmp_path / "index.html").write_text("<html>Library</html>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/app-abc.js").write_text("console.log('ok')")
    (tmp_path / "outside").symlink_to(tmp_path.parent)
    with TestClient(create_app(tmp_path)) as client:
        assert client.get("/health").json() == {"status": "ok"}
        config = client.get("/config.json")
        assert config.json() == {"api_base_url": "http://api.example.test:8000/v1"}
        assert config.headers["cache-control"] == "no-store"
        assert client.get("/preferences").text == "<html>Library</html>"
        assert client.get("/").headers["cache-control"] == "no-store"
        assert "frame-ancestors 'none'" in client.get("/").headers["content-security-policy"]
        assert "immutable" in client.get("/assets/app-abc.js").headers["cache-control"]
        assert client.get("/assets/missing.js").status_code == 404
        assert client.get("/outside/anything").status_code == 404


@pytest.mark.parametrize(
    "url",
    [
        "file:///v1",
        "https://user:pass@api.test/v1",
        "https://api.test/v2",
        "http://api.test/v1?q=1",
        "http://api.test/v1#",
        "http://api.test/ v1",
    ],
)
def test_web_rejects_bad_config(tmp_path, monkeypatch, url):
    (tmp_path / "index.html").write_text("web")
    monkeypatch.setenv("CODEX_WEB_API_BASE_URL", url)
    with pytest.raises(ValueError):
        create_app(tmp_path)


def test_web_requires_build(tmp_path):
    with pytest.raises(RuntimeError, match="build missing"):
        create_app(tmp_path)
