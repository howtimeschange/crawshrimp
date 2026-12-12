"""Offline regressions for task identity, interrupted submissions and scheduler startup."""
import asyncio
import json
from pathlib import Path
import subprocess
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from PIL import Image

from core import adapter_loader, api_server as api, data_sink as db, one_xm_image as xm
from core.cloud_machine_agent import CloudMachineAgent
from test_tmall_ai_image_chain_script import load_script


@pytest.fixture
def chain(tmp_path, monkeypatch):
    monkeypatch.setattr("core.runtime_paths.data_root", lambda: tmp_path)
    db.init_db()
    module = load_script()
    monkeypatch.setattr(api, "_load_tmall_ai_image_chain_module", lambda: module)
    monkeypatch.setattr(module, "resolve_one_xm_settings", lambda: {"4k": "fake", "2k": "fake"})
    monkeypatch.setattr(module, "maybe_sync_approval_batch_to_cloud", Mock())
    monkeypatch.setattr(module, "notify_approval_batch", Mock())
    monkeypatch.setattr(module, "notify_tmall_submission_result", Mock())
    return module


class Provider:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.creates = []
        self.gets = []
        self.ready = False
        self.clock = 0

    def create_task(self, payload, **options):
        self.creates.append(options["idempotency_key"])
        reply = next(self.responses)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def get_task(self, url, **_):
        self.gets.append(url)
        return ({"status": "completed", "result_url": "https://example.invalid/done.jpg"}
                if self.ready else {"status": "running"})

    def sleep(self, seconds):
        self.clock += seconds


def use_provider(monkeypatch, provider):
    monkeypatch.setattr(api, "create_image_client", lambda *a, **kw: provider)
    monkeypatch.setattr(api, "run_image_task_until_done", lambda *a, **kw: xm.run_image_task_until_done(
        *a, **kw, sleep_fn=provider.sleep, monotonic_fn=lambda: provider.clock))


def generate(row):
    return api._run_one_xm_generation_row(row, {"compensate_attempts": 2}, {"2k": "unit", "4k": "unit"})


@pytest.mark.parametrize("reply", [{"status": "running", "task_id": "remote"}, {"status": "queued"}, TimeoutError()])
def test_poll_timeout_and_unknown_submit_never_create_a_second_order(monkeypatch, reply):
    provider = Provider(reply)
    use_provider(monkeypatch, provider)
    result = generate({"最终提示词": "test", "__1xm_idempotency_key": "first"})
    assert result["执行结果"] in ("待查询", "待核对")
    assert result["__1xm_receipt"]["idempotency_key"] == "first"
    provider.ready = True
    recovered = generate(result)
    assert provider.creates == ["first"]
    if provider.gets:
        assert set(provider.gets) == {"/images/tasks/remote"}
        assert recovered["执行结果"] == "已生成"
        assert recovered["1XM任务ID"] == "remote"
    else:
        assert recovered["执行结果"] == "待核对"


def test_explicit_failure_then_lost_compensation_receipt_tracks_the_new_key(monkeypatch):
    provider = Provider({"task_id": "old", "status": "failed"}, TimeoutError())
    use_provider(monkeypatch, provider)
    row = generate({"最终提示词": "test", "__1xm_idempotency_key": "first"})
    assert provider.creates == ["first", "first-retry2"]
    assert row["执行结果"] == "待核对"
    assert not row["1XM任务ID"]
    assert row["__1xm_receipt"]["idempotency_key"] == "first-retry2"
    assert "first-retry2" in row["备注"]
    generate(row)
    assert not provider.gets and len(provider.creates) == 2


def test_missing_corrupt_and_valid_reference_images_and_text_only(tmp_path, monkeypatch):
    source = tmp_path / "valid.png"
    Image.new("RGB", (3, 3)).save(source)
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    ready = {"status": "completed", "result_url": "https://example.invalid/generated.png"}
    client = Provider(ready, ready)
    use_provider(monkeypatch, client)
    for path in [tmp_path / "gone.png", bad]:
        for invalid in [
            {"__1xm_reference_paths": [str(source), str(path)]},
            {"__1xm_payload": {"main_image_path": str(path)}},
            {"__1xm_payload": {"reference_image_paths": [str(path)]}},
        ]:
            row = generate({"最终提示词": "test", **invalid})
            assert row["执行结果"] == "参数缺失"
            assert path.name in row["备注"]
    assert not client.creates
    for paths in ([], [str(source)]):
        assert generate({"最终提示词": "test", "__1xm_reference_paths": paths})["执行结果"] == "已生成"
    assert len(client.creates) == 2


def make_batch(module, root):
    path = root / "batch.json"
    batch = {"batch_id": "batch", "json_path": str(path), "artifact_dir": str(root), "token": "test",
             "status": module.GENERATION_CONFIRMATION_STATUS, "run_params": {"approval_notify_channel": "none"},
             "items": [{"id": "i", "style_code": "A", "item_id": "100", "assets": [],
                        "generation_prompts": [{"id": "p", "prompt": "test", "image_count": 1}]}]}
    module.save_approval_batch(batch)
    return path


def test_double_confirmation_uses_the_reserved_prompt_key_and_keeps_completed_assets(chain, tmp_path, monkeypatch):
    path = make_batch(chain, tmp_path)
    monkeypatch.setattr(api, "_find_tmall_approval_batch_path", lambda _: path)
    started, release = threading.Event(), threading.Event()
    calls = []

    def create(row, *_):
        calls.append(row["__1xm_idempotency_key"])
        started.set()
        assert release.wait(5)
        return {**row, "执行结果": "已生成"}

    monkeypatch.setattr(chain, "run_one_xm_generation_row", create)
    monkeypatch.setattr(chain, "download_generated_images", lambda *_: [str(tmp_path / "generated.png")])

    async def confirm():
        return await api.submit_tmall_ai_image_generation_confirmation("batch", api.TmallApprovalGenerationConfirmRequest(), "test")

    async def run():
        initial = await confirm()
        assert initial["accepted"]
        try:
            assert await asyncio.to_thread(started.wait, 3)
            duplicate = await confirm()
            assert duplicate["duplicate"] and not duplicate["accepted"]
            row = duplicate["batch"]["items"][0]["generation_prompts"][0]["generation_row"]
            assert calls == [row["__1xm_idempotency_key"]]
        finally:
            release.set()
        for _ in range(300):
            if json.loads(path.read_text())["status"] == "pending_approval":
                break
            await asyncio.sleep(0.01)
        finished = await confirm()
        assert finished["duplicate"] and finished["status"] == "pending_approval"
        assert finished["batch"]["items"][0]["assets"][0]["path"].endswith("generated.png")
        assert len(calls) == 1

    asyncio.run(run())


def test_recover_interrupted_batch_only_polls_and_preserves_already_completed_prompts(chain, tmp_path, monkeypatch):
    path = make_batch(chain, tmp_path)
    batch = json.loads(path.read_text())
    item = batch["items"][0]
    item["generation_prompts"].append({"id": "p2", "prompt": "two", "image_count": 1})
    chain.prepare_generation_confirmation_placeholders(batch)
    item["generation_prompts"][0]["status"] = "generated"
    first = item["assets"][0]
    first.update(placeholder=False, path="first.png", status="approved")
    batch["generation_summary"]["generated"] = 1
    row = item["generation_prompts"][1]["generation_row"]
    row["__1xm_receipt"] = {"task_id": "original", "model": "gpt-image-2", "size": "1024x1024",
                            "idempotency_key": row["__1xm_idempotency_key"]}
    batch["generation_owner"] = "previous-process"
    chain.save_approval_batch(batch)
    monkeypatch.setattr(api, "_find_tmall_approval_batch_path", lambda _: path)
    provider = Provider()
    provider.ready = True
    use_provider(monkeypatch, provider)
    monkeypatch.setattr(chain, "download_generated_images", lambda *_: ["second.png"])

    async def run():
        assert api.get_tmall_ai_image_approval_batch("batch", "test")["status"] == "generation_pending"
        board = api.get_tmall_ai_image_approval_board("batch", "test")
        assert "查询原生图任务" in board.body.decode()
        response = await api.submit_tmall_ai_image_generation_confirmation(
            "batch", api.TmallApprovalGenerationConfirmRequest(query_pending=True), "test")
        assert response["accepted"]
        for _ in range(300):
            data = json.loads(path.read_text())
            if data["status"] != "generating":
                break
            await asyncio.sleep(0.01)
        assert data["status"] == "pending_approval"
        assert data["generation_summary"]["generated"] == 2
        assert [a["path"] for a in data["items"][0]["assets"]] == ["first.png", "second.png"]
        assert not provider.creates and provider.gets == ["/images/tasks/original"]

    asyncio.run(run())


def test_live_board_ignores_stale_html_and_exposes_unknown_request_without_resubmitting(chain, tmp_path, monkeypatch):
    path = make_batch(chain, tmp_path)
    batch = json.loads(path.read_text())
    chain.prepare_generation_confirmation_placeholders(batch)
    board = tmp_path / "board.html"
    board.write_text("old-generating-snapshot")
    batch["board_path"] = str(board)
    batch["generation_owner"] = "stopped"
    row = batch["items"][0]["generation_prompts"][0]["generation_row"]
    key = row["__1xm_idempotency_key"]
    path.write_text(json.dumps(batch))
    monkeypatch.setattr(api, "_find_tmall_approval_batch_path", lambda _: path)
    before = path.read_bytes()
    data = api.get_tmall_ai_image_approval_batch("batch", "test")
    assert data["manual_generation_checks"] == [f"A · Prompt 1 · 请求号 {key}"]
    with pytest.raises(api.HTTPException) as rejected:
        api.get_tmall_ai_image_approval_board("batch", "bad-token")
    assert rejected.value.status_code == 403
    response = api.get_tmall_ai_image_approval_board("batch", "test")
    page = response.body.decode()
    assert response.headers["cache-control"] == "no-store"
    assert "刷新核对状态" in page and f"请求号 {key}" in page
    assert "old-generating-snapshot" not in page
    assert path.read_bytes() == before and board.read_text() == "old-generating-snapshot"


def test_readback_requires_item_identity_complete_materials_and_a_unique_task(chain):
    def check(ids, urls, **extra):
        payload = {"item_id": "100", "expected_test_images": 3, **extra}
        script = """
        const ids = IDS;
        const images = URLS.map((imageUrl, index) => ({imageUrl, imageId: String(index+1)}));
        const list = ids.map(experimentTaskId => ({source:'common_search',testStatus:'1',experimentTaskId,
          testImageMetrics:{images}}));
        global.window = {mtop:{request:async()=>({data:{list:[{itemId:'100',testData:{dataList:list}}]}})}};
        """.replace("IDS", json.dumps(ids)).replace("URLS", json.dumps(urls))
        script += ';' + chain.js_call(chain.TMALL_SUBMISSION_READBACK_JS, payload) + '.then(r=>console.log(JSON.stringify(r.data[0])))'
        result = json.loads(subprocess.check_output(["node", "-e", script]))
        return chain.tmall_submission_success(result)[0]

    urls = ["https://img.example/a", "https://img.example/b", "https://img.example/c"]
    for old in ([], ["https://img.example/old"], urls):
        assert not check(["old"], old)
        assert not check(["old"], old, previous_task_ids=["old"], material_urls=urls)
    assert not check(["new"], urls[:2], task_id="new", material_urls=urls)
    assert not check(["new"], [*urls[:2], "https://img.example/old"], task_id="new", material_urls=urls)
    assert not check(["new", "second"], urls, previous_task_ids=[], material_urls=urls)
    assert check(["new", "old"], urls, previous_task_ids=["old"], material_urls=urls)
    assert check(["reused"], urls[::-1], task_id="reused", previous_task_ids=["reused"], material_urls=urls)


def test_cloud_submit_unknown_after_unparseable_create_is_read_only_on_another_machine(chain, tmp_path, monkeypatch):
    monkeypatch.setattr(chain, "CDPBridge", lambda *_: SimpleNamespace(is_available=lambda **_: True))
    monkeypatch.setattr(chain, "get_runner", AsyncMock(return_value=SimpleNamespace()))
    monkeypatch.setattr(chain, "wait_for_tmall_api_ready", AsyncMock())
    monkeypatch.setattr(chain, "write_submit_result_artifacts", lambda *a, **kw: ("", ""))
    lookup = AsyncMock(return_value=None)
    monkeypatch.setattr(chain, "recover_tmall_submission_by_readback", lookup)
    checkpoints, uploads = [], []
    evidence = {"material_urls": ["https://img.example/a"], "previous_task_ids": ["old"]}

    async def submit(*args, **kwargs):
        uploads.append(args[1].style_code)
        kwargs["on_prepared"](evidence)
        return {"error": "未解析到 COMMON_SEARCH 任务 ID", "createResult": {"ok": True}}

    monkeypatch.setattr(chain, "upload_and_create_tmall_task", submit)

    def save(style, status, task_id, details):
        assert style == 10
        checkpoints.append({"status": status, "task_id": task_id, "evidence": dict(details)})

    def run():
        item = {"style_code": "A", "item_id": "100", "cloud_style_id": 10,
                "cloud_submit_checkpoint": checkpoints[-1] if checkpoints else {},
                "assets": [{"kind": "ai", "status": "approved", "path": "file.jpg"}]}
        batch = {"items": [item], "artifact_dir": str(tmp_path)}
        return asyncio.run(chain.upload_approved_tmall_batch(batch, submit_checkpoint=save))

    assert not run()["ok"]
    assert checkpoints[-1] == {"status": "unknown", "task_id": "", "evidence": evidence}
    assert not run()["ok"]
    assert len(uploads) == 1 and lookup.await_count == 2
    assert lookup.await_args.kwargs["evidence"] == evidence
    lookup.return_value = {"onlineResult": {"recoveredByReadback": True}, "batchPayload": {"experimentTaskId": "new"}}
    assert run()["ok"]
    assert len(uploads) == 1 and checkpoints[-1]["status"] == "succeeded" and checkpoints[-1]["task_id"] == "new"


def test_stop_during_heartbeat_blocks_claim_and_reports_draining(monkeypatch):
    started, release = threading.Event(), threading.Event()
    worker = api.CloudMachineLoopController()
    agent = CloudMachineAgent(None)
    monkeypatch.setattr(api, "cloud_machine_controller", worker)
    monkeypatch.setattr(api, "patch_config", Mock())
    monkeypatch.setattr(api, "_cloud_approval_status", lambda: {"running": worker.is_running()})
    monkeypatch.setattr(agent, "flush_pending_completions", Mock())
    monkeypatch.setattr(agent, "heartbeat", lambda *_: (started.set(), release.wait(6)))
    claim = Mock(return_value={})
    monkeypatch.setattr(agent, "claim_once", claim)
    worker.start(agent)
    try:
        assert started.wait(2)
        result = api.stop_cloud_machine()
        assert result["stopping"] and not result["ok"] and worker.is_stopping()
    finally:
        release.set()
        worker.stop()
    assert not worker.is_running()
    claim.assert_not_called()


@pytest.mark.parametrize("error", [PermissionError("read-only output"), OSError(28, "no space")])
def test_schedule_initialization_failure_terminates_all_records(chain, monkeypatch, error):
    manifest = adapter_loader._load_manifest(Path("adapters/tmall-ops-assistant"))
    monkeypatch.setattr(api.sched_module, "register_task_schedule", Mock())
    monkeypatch.setattr(adapter_loader, "scan_all", Mock())
    monkeypatch.setattr(adapter_loader, "get_adapter", lambda _: manifest)
    monkeypatch.setattr(adapter_loader, "is_disabled", lambda _: False)
    monkeypatch.setattr(db, "prepare_artifact_dir", Mock(side_effect=error))
    monkeypatch.setattr(api, "_run_status", {})
    monkeypatch.setattr(api, "_run_controls", {})
    record = api.create_task_schedule_endpoint(api.TaskScheduleCreateRequest(
        title="test", frequency="daily", time_of_day="09:00", notify_channel="none"))
    uid = record["schedule_uid"]
    asyncio.run(api._run_task_schedule(uid))
    schedule = db.get_task_schedule_detail(uid)
    instance = db.list_task_instances()[0]
    run = db.get_latest_run(record["adapter_id"], record["task_id"])
    live = api.task_status(record["adapter_id"], record["task_id"])["live"]
    assert (schedule["last_status"], instance["status"], run["status"], live["status"]) == ("failed", "failed", "error", "error")
    assert live["run_id"] == run["id"] and run["finished_at"]
    assert str(error) in live["error"] and str(error) in run["error"]


def test_manual_image_submission_resumes_the_accepted_order_instead_of_creating_another(chain, tmp_path, monkeypatch):
    path = make_batch(chain, tmp_path)
    main = tmp_path / "main.png"
    Image.new("RGB", (3, 3)).save(main)
    provider = Provider({"task_id": "accepted", "status": "running"})
    use_provider(monkeypatch, provider)
    monkeypatch.setattr(chain, "download_generated_images", lambda *_: ["result.jpg"])

    def request():
        return chain.generate_approval_asset_for_item(
            json.loads(path.read_text()), item_id="i", prompt="one", main_image_path=str(main))

    with pytest.raises(RuntimeError, match="继续查询原任务"):
        request()
    saved = json.loads(path.read_text())["items"][0]["pending_image_request"]["__1xm_receipt"]
    assert saved["task_id"] == "accepted"
    provider.ready = True
    asset = request()
    assert asset["path"] == "result.jpg" and len(provider.creates) == 1
    assert "pending_image_request" not in json.loads(path.read_text())["items"][0]


def test_prepare_materials_before_live_mutation_and_do_not_replay_on_cdp_loss(chain, tmp_path):
    upload = tmp_path / "source.png"
    Image.new("RGB", (6, 8)).save(upload)
    evidence = []
    url = "https://img.example/identity.jpg"
    uploaded = {"uploaded": [{"url": url, "role": "ai"}], "previousTaskIds": ["old"]}
    runner = SimpleNamespace(evaluate_with_reconnect=AsyncMock(side_effect=[
        SimpleNamespace(success=True, data=[uploaded]),
        SimpleNamespace(success=False, error="timeout"),
    ]))
    item = chain.WorkflowItem(2, "A", "100", "", "")
    with pytest.raises(RuntimeError, match="timeout"):
        asyncio.run(chain.upload_and_create_tmall_task(
            runner, item, "", [str(upload)], live_create=True, live_upload=True,
            live_online=True, on_prepared=evidence.append,
        ))
    assert evidence == [{"material_urls": [url], "previous_task_ids": ["old"]}]
    first, second = runner.evaluate_with_reconnect.await_args_list
    assert '"prepare_submission": true' in first.args[0]
    assert '"prepared_uploads": [' in second.args[0] and '"files": []' in second.args[0]
    assert not first.kwargs["allow_navigation_retry"] and not second.kwargs["allow_navigation_retry"]
