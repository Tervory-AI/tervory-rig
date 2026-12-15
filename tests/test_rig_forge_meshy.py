"""AI 3D drafts through Meshy: the key stays with Meshy's API, the model is only a draft."""
import asyncio
import json

import httpx
import pytest

from forge import meshy


@pytest.fixture(autouse=True)
def forge_data(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_DATA_DIR", str(tmp_path))


def test_generate_writes_only_inside_forge_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(meshy.MeshyError, match="Invalid job storage"):
        asyncio.run(meshy.generate([], tmp_path / "out.glb", client=None, key="k"))


def photo(tmp_path, name="front.jpg", data=b"\xff\xd8\xff" + b"0" * 64):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_request_sends_photos_as_data_uris_never_links(tmp_path):
    body = meshy.request_body([photo(tmp_path), photo(tmp_path, "side.png", b"\x89PNG" + b"0" * 64)])
    assert [url.split(",")[0] for url in body["image_urls"]] == ["data:image/jpeg;base64", "data:image/png;base64"]
    assert body["target_formats"] == ["glb"] and body["should_remesh"] is True
    with pytest.raises(meshy.MeshyError):
        meshy.request_body([photo(tmp_path, f"p{i}.jpg") for i in range(5)])
    with pytest.raises(meshy.MeshyError):
        meshy.request_body([photo(tmp_path, "model.glb")])


def test_generate_polls_and_downloads_only_from_meshy_assets(tmp_path):
    seen = []
    states = iter(["IN_PROGRESS", "SUCCEEDED"])

    def handler(request: httpx.Request):
        seen.append((request.method, str(request.url), request.headers.get("authorization")))
        if request.method == "POST":
            assert json.loads(request.content)["image_urls"][0].startswith("data:image/jpeg;base64,")
            return httpx.Response(202, json={"result": "task-1"})
        if request.url.host == "api.meshy.ai":
            status = next(states)
            return httpx.Response(200, json={"status": status, "consumed_credits": 30, "model_urls": {
                "glb": "https://assets.meshy.ai/x/model.glb?Expires=1"}})
        return httpx.Response(200, content=b"glTF-model")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await meshy.generate([photo(tmp_path)], tmp_path / "out.glb", client=client,
                                        key="secret", wait=lambda _: asyncio.sleep(0))
    result = asyncio.run(go())
    assert result == {"task_id": "task-1", "credits": 30}
    assert (tmp_path / "out.glb").read_bytes() == b"glTF-model"
    # The key goes to the API only, never to the pre-signed asset link.
    assert [auth for _, url, auth in seen if "assets.meshy.ai" in url] == [None]
    assert all(auth == "Bearer secret" for _, url, auth in seen if "api.meshy.ai" in url)


def test_generate_refuses_a_model_from_another_host(tmp_path):
    def handler(request: httpx.Request):
        if request.method == "POST":
            return httpx.Response(200, json={"result": "task-2"})
        return httpx.Response(200, json={"status": "SUCCEEDED", "model_urls": {"glb": "https://evil.test/m.glb"}})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await meshy.generate([photo(tmp_path)], tmp_path / "out.glb", client=client, key="k")
    with pytest.raises(meshy.MeshyError, match="unexpected address"):
        asyncio.run(go())
    assert not (tmp_path / "out.glb").exists()


def test_failed_task_and_missing_key_are_errors(tmp_path):
    def handler(request: httpx.Request):
        if request.method == "POST":
            return httpx.Response(200, json={"result": "task-3"})
        return httpx.Response(200, json={"status": "FAILED"})

    async def go(key):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await meshy.generate([photo(tmp_path)], tmp_path / "out.glb", client=client, key=key)
    with pytest.raises(meshy.MeshyError, match="could not build"):
        asyncio.run(go("k"))
    with pytest.raises(meshy.MeshyError, match="not configured"):
        asyncio.run(go(""))


def test_fit_sets_the_measured_size_and_stands_on_the_floor(tmp_path):
    import trimesh
    trimesh.creation.box(extents=(2.0, 1.1, 0.3)).export(tmp_path / "ai.glb")
    fitted = meshy.fit_to_measured(tmp_path / "ai.glb", tmp_path / "fit.glb", (183, 137, 32))
    assert fitted["watertight"] is True
    assert sorted(fitted["extents_mm"]) == pytest.approx([32, 137, 183], abs=0.05)
    mesh = trimesh.load_scene(tmp_path / "fit.glb").to_geometry()
    assert mesh.bounds[0][1] == pytest.approx(0, abs=1e-6)


def test_ai_source_uses_meshy_only_when_its_key_is_on(monkeypatch):
    from rigbox.three_d.forge import ai_method, photo_sources
    monkeypatch.delenv("RIG_3D_AI", raising=False)
    monkeypatch.delenv("RIG_FORGE_TRELLIS_ENABLED", raising=False)
    assert photo_sources() == ["scan", "ai"] and ai_method() == "profile"
    monkeypatch.setenv("RIG_3D_AI", "meshy")
    assert photo_sources() == ["scan", "ai"] and ai_method() == "meshy"


def test_forge_accepts_one_to_four_photos_for_meshy():
    import uuid
    from forge.service import Job
    base = {"tenant_id": str(uuid.uuid4()), "job_id": str(uuid.uuid4()), "home_region": "us-east",
            "method": "meshy", "unit_mm": 1.0, "dimensions_mm": [183, 137, 32], "cost_cap_usd": "1"}
    assert Job(**base, inputs=["front.jpg", "side.jpg"]).method == "meshy"
    with pytest.raises(ValueError):
        Job(**base, inputs=[f"p{i}.jpg" for i in range(5)])
    with pytest.raises(ValueError):
        Job(**base, inputs=["model.glb"])
