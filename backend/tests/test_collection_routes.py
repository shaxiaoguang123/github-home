import subprocess
import sys
from pathlib import Path


def test_search_destinations_and_public_projection(admin_client):
    prefix = "Private lookup"
    destinations = {}
    for kind, path, field, destination in (
        ("task", "tasks", "title", "/workspace/tasks?task="),
        ("category", "categories", "name", "/workspace/categories?selected="),
        ("tag", "tags", "name", "/workspace/tags?selected="),
    ):
        result = admin_client.post("/api/" + path, json={field: f"{prefix} {kind}"})
        assert result.status_code == 201
        destinations[kind] = destination + str(result.json()["id"])
    result = admin_client.get("/api/search", params={"q": prefix})
    assert result.status_code == 200
    assert {item["kind"]: item["url"] for item in result.json()["items"]} == destinations
    assert admin_client.post("/api/auth/logout").is_success
    assert admin_client.get("/api/search", params={"q": prefix}).status_code == 401
    assert admin_client.get("/api/public/search", params={"q": prefix}).json()["items"] == []


def test_generated_content_and_search_types_match_api():
    root = Path(__file__).resolve().parents[2]
    subprocess.run([sys.executable, "scripts/content_contract.py", "--check"], cwd=root, check=True)
