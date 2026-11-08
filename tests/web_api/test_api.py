from pathlib import Path
import time
import pytest
pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from odoo_migrator.web.app import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "data")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.get("/api/v1/session")
        client.headers["X-Migrator-CSRF"] = response.json()["csrf"]
        yield client


def add_project(client, tmp_path):
    root = tmp_path / "source"
    (root / "addons" / "sample").mkdir(parents=True)
    (root / "addons/sample/__manifest__.py").write_text("{'name':'Sample','version':'19.0.1.0.0'}")
    (root / "odoo-migrator.toml").write_text('# comment preserved\n[project]\naddons_paths=["./addons"]\n')
    response = client.post("/api/v1/projects", json={"name":"Sample","root":str(root)})
    assert response.status_code == 201, response.text
    return response.json()


def wait_run(client, rid):
    for _ in range(150):
        run = client.get("/api/v1/runs/"+rid).json()
        if run["state"] not in ("queued","running"):
            return run
        time.sleep(0.05)
    pytest.fail("Worker did not finish")


def test_session_host_and_origin(client):
    assert client.get("/api/v1/projects", headers={"Host":"evil.example"}).status_code == 403
    assert client.get("/api/v1/session", headers={"Origin":"https://evil.example"}).status_code == 403
    assert client.post("/api/v1/projects", json={}, headers={"X-Migrator-CSRF":"wrong"}).status_code == 403


def test_settings_workflow_and_import(client, tmp_path):
    p = add_project(client,tmp_path)
    base = "/api/v1/projects/"+p["id"]
    settings = client.get(base+"/settings").json()
    settings["config"]["scan"]["include_tests"] = False
    saved = client.put(base+"/settings",json={"config":settings["config"],"expected_text":settings["text"]})
    assert saved.status_code == 200, saved.text
    assert "# comment preserved" in saved.json()["text"]
    assert client.put(base+"/workflow",json={"step":1}).status_code == 200
    assert client.put(base+"/workflow",json={"step":2}).status_code == 400
    # Wrong workflow operation cannot enqueue work.
    response = client.post(base+"/runs",json={"command":"scan","workflow_step":1})
    assert response.status_code == 400
    assert client.get(base+"/runs").json() == []
    saved2 = client.put(base+"/settings",json={"config":settings["config"],"expected_text":saved.json()["text"]})
    assert saved2.status_code == 200
    assert client.get("/api/v1/projects").json()[0]["workflow"]["step"] == 0
    # Optimistic config save detects external edits.
    assert client.put(base+"/settings",json={"config":settings["config"],"expected_text":"stale"}).status_code == 400


def test_scan_worker_and_artifacts(client, tmp_path):
    p = add_project(client,tmp_path)
    base = "/api/v1/projects/"+p["id"]
    response = client.post(base+"/runs",json={"command":"scan"})
    assert response.status_code == 202, response.text
    run = wait_run(client,response.json()["id"])
    assert run["state"] == "completed", run
    assert run["result"]["report"]["summary"]["total"] == 0
    assert "odoo-migrator scan" in run["command_text"]
    download = client.get("/api/v1/runs/"+run["id"]+"/download")
    assert download.json()["schema_version"] == 1
    path = Path(p["root"]) / "addons/.odoo-migrator/report.json"
    imported = client.post(base+"/reports/import",json={"path":str(path)})
    assert imported.status_code == 201, imported.text
    assert client.delete("/api/v1/runs/"+run["id"]).status_code == 400


def test_path_boundaries(client,tmp_path):
    p = add_project(client,tmp_path)
    base="/api/v1/projects/"+p["id"]
    assert client.get(base+"/browse",params={"path":"/etc"}).status_code == 400
    assert client.post(base+"/runs",json={"command":"scan","options":{"shell":"rm"}}).status_code == 400
    assert client.post(base+"/runs",json={"command":"fix","options":{"safe":True}}).status_code == 400


def test_remove_project_can_delete_config(client, tmp_path):
    p = add_project(client, tmp_path)
    config = Path(p["root"]) / "odoo-migrator.toml"
    response = client.delete(f"/api/v1/projects/{p['id']}", params={"reset_config": "true"})
    assert response.status_code == 200, response.text
    assert response.json()["config_deleted"] is True
    assert not config.exists()
    assert client.get("/api/v1/projects").json() == []

    recreated = client.post("/api/v1/projects", json={"name": "Sample again", "root": p["root"]})
    assert recreated.status_code == 201, recreated.text
    settings = client.get(f"/api/v1/projects/{recreated.json()['id']}/settings")
    assert settings.status_code == 200
    assert settings.json()["config"]["project"]["addons_paths"] == []
    assert settings.json()["config"]["migration"] == {"from_version": None, "to_version": None}


def test_restart_marks_unfinished_runs(tmp_path):
    app = create_app(tmp_path/"restart")
    run = app.state.store.put("runs",{"state":"running","project_id":"p","command":"scan","events":[]})
    with TestClient(app, base_url="http://127.0.0.1"):
        assert app.state.store.get("runs",run["id"])["state"] == "interrupted"
