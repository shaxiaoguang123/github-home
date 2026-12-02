"""Anonymous requests must never return project evidence, model data or personal work."""

import pytest


@pytest.mark.parametrize(
    "path",
    [
        "/ai/config",
        "/ai/config/export",
        "/ai/jobs",
        "/ai/prompts",
        "/answers/1",
        "/answers/1/reflections",
        "/answers/1/export",
        "/v2/projects/1",
        "/v2/projects/1/evidence",
        "/v2/projects/1/training",
        "/v2/projects/1/export",
        "/v2/import/1/review",
        "/import/1/ir",
    ],
)
def test_anonymous_v2_access(client, path):
    result = client.get("/api" + path)
    assert result.status_code == 401
    assert set(result.json()) == {"detail"}
