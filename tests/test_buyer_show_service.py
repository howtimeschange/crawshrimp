import threading
import time
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

from core import ai_image_service, buyer_show_service, data_sink
from core.one_xm_image import OneXMImageClient


PNG_1X1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000a49444154789c6360000002000154a24f5d00000000"
    "49454e44ae426082"
)
JPEG_HEADER_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


def png_header_with_size(width: int, height: int) -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR"
        + int(width).to_bytes(4, "big")
        + int(height).to_bytes(4, "big")
        + b"\x08\x06\x00\x00\x00"
    )


class BuyerShowServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        patcher = patch("core.runtime_paths.data_root", return_value=self.root / "data")
        patcher.start()
        self.addCleanup(patcher.stop)
        home_patcher = patch("pathlib.Path.home", return_value=self.root / "home")
        home_patcher.start()
        self.addCleanup(home_patcher.stop)
        data_sink.init_db()

    def _source_rows(self, style_color_code="208326102205-00316", unique_value="ORD-1208326102205-00316"):
        model = self.root / "runtime" / "model.jpg"
        flat = self.root / "runtime" / "flat.jpg"
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_bytes(PNG_1X1)
        flat.write_bytes(PNG_1X1)
        return [{
            "表格行号": 2,
            "订单号": "ORD-1",
            "款色号": style_color_code,
            "货号": "",
            "尺码": "120",
            "唯一值": unique_value,
            "AI素材库路径": "巴拉搜索渠道-淘系//买家秀图库/冬季/上装/女/",
            "AI图包文件夹命名": unique_value,
            "存放地址": "巴拉搜索渠道-淘系//AI后买家秀图包/",
            "模拍文件": "model.jpg",
            "模拍云盘路径": "买家秀图库/冬季/上装/女/model.jpg",
            "模拍下载结果": "已下载",
            "模拍本地文件": str(model),
            "平铺参考图": "208326102205-00316.jpg",
            "平铺云盘路径": "平铺图库/208326102205-00316.jpg",
            "平铺下载结果": "已下载",
            "平铺本地文件": str(flat),
            "生图结果": "待生成",
        }]

    def test_resume_queries_the_original_paid_receipt_after_three_failed_rounds(self):
        url = "https://images.example/original.png"
        creates, queries = [], []

        def transport(method, request_url, *, headers, **_kwargs):
            if method == "POST":
                creates.append(headers["Idempotency-Key"])
                return 200, {"id": "paid-buyer-show", "status": "queued", "poll_url": "/custom/paid-buyer-show"}
            current_job = data_sink.list_ai_image_jobs()[0]
            receipt = current_job["summary"]["buyer_show_submission"]
            self.assertEqual(receipt["task_id"], "paid-buyer-show")
            self.assertEqual(receipt["poll_url"], "/custom/paid-buyer-show")
            self.assertEqual(receipt["idempotency_key"], creates[0])
            queries.append(request_url)
            if len(queries) <= 9:
                return 502, {"error": "temporary gateway failure"}
            return 200, {"id": "paid-buyer-show", "status": "completed", "data": [{"url": url}]}

        first_client = OneXMImageClient("mock-key", base_url="https://provider.example", transport=transport)
        second_client = OneXMImageClient("mock-key", base_url="https://provider.example", transport=transport)
        local_result = self.root / "original.png"
        local_result.write_bytes(PNG_1X1)
        run_params = {"export_folder": str(self.root / "exports"), "package_name": "回执恢复"}

        def finalize(params):
            return buyer_show_service.finalize_buyer_show_outputs(
                data_rows=self._source_rows(), runtime_files=[], exported_files=[], run_params=params,
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://provider.example", "4k": "mock-key"}, log=lambda _: None,
            )

        original_runner = ai_image_service.run_job_with_one_xm

        def run_without_delays(uid, **options):
            def runner(*args, **kwargs):
                return ai_image_service.run_image_task_until_done(*args, **kwargs, sleep_fn=lambda _: None)
            return original_runner(uid, runner=runner, **options)

        with patch.object(ai_image_service, "create_image_client", side_effect=[first_client, second_client, second_client, second_client]), \
                patch.object(ai_image_service, "run_job_with_one_xm", side_effect=run_without_delays), \
                patch.object(buyer_show_service.time, "sleep"), \
                patch.object(ai_image_service, "materialize_remote_image", return_value={"ok": True, "path": str(local_result)}):
            first = finalize(run_params)
            pending = data_sink.list_ai_image_jobs()[0]
            self.assertEqual(pending["status"], "pending_query")
            self.assertEqual(len(queries), 9)
            data_sink.init_db()
            final = finalize({**run_params, "execute_mode": "resume", "resume_package_dir": first[0]})
        recovered = data_sink.get_ai_image_job(pending["job_uid"])
        self.assertEqual(recovered["status"], "completed")
        self.assertEqual(recovered["summary"]["image_urls"], [url])
        self.assertEqual(len(recovered["summary"]["runs"]), 1)
        self.assertEqual(len(creates), 1)
        self.assertEqual(len(queries), 10)
        self.assertEqual(len(list(Path(final[0]).rglob("*AI买家秀.png"))), 1)

    def test_success_receipt_without_urls_only_polls_the_original_task(self):
        for initial in ("queued", "completed"):
            with self.subTest(initial=initial):
                row = self._source_rows()[0]
                job = buyer_show_service._create_buyer_show_job(row, {}, "prompt", self.root / initial)
                calls = []
                def transport(method, _url, **kwargs):
                    calls.append(method)
                    if method == "POST":
                        return 200, {"id": "original", "status": initial, "data": []}
                    urls = [] if calls.count("GET") == 1 else [{"url": "https://image.example/result.png"}]
                    return 200, {"id": "original", "status": "completed", "data": urls}
                client = OneXMImageClient("mock", base_url="https://provider.example", transport=transport)
                runner = ai_image_service.run_job_with_one_xm
                def run_fast(uid, **options):
                    return runner(uid, runner=lambda *a, **kw: ai_image_service.run_image_task_until_done(
                        *a, **kw, sleep_fn=lambda _: None), **options)
                with (patch.object(ai_image_service, "create_image_client", return_value=client),
                      patch.object(ai_image_service, "run_job_with_one_xm", side_effect=run_fast),
                      patch.object(buyer_show_service.time, "sleep")):
                    result = buyer_show_service._run_buyer_show_ai_job_with_retry(
                        job["job_uid"], settings={"base_url": "https://provider.example", "4k": "mock"},
                        log=lambda _: None, label="empty result",
                    )
                self.assertTrue(result["ok"], result["summary"].get("error"))
                self.assertEqual(calls, ["POST", "GET", "GET"])
                self.assertEqual(len(data_sink.get_ai_image_job(job["job_uid"])["summary"]["runs"]), 1)

    def test_legacy_failed_package_resumes_by_handle_or_keeps_unknown_receipt(self):
        cases = [("old-task", "upstream HTTP 502"), ("", "upstream HTTP 502"), ("", "Bad Gateway")]
        for index, (handle, message) in enumerate(cases):
            with self.subTest(handle=handle, message=message):
                row = self._source_rows()[0]
                target = self.root / f"old-{index}"
                row["本地图包文件夹"] = str(target)
                job = buyer_show_service._create_buyer_show_job(row, {}, "legacy prompt", target)
                uid = job["job_uid"]
                old = {"run_uid": "original-run", "task_id": handle, "poll_url": "", "error": message}
                data_sink.update_ai_image_job(uid, {"status": "failed", "summary": {**old, "runs": [old]}})
                self.assertFalse(buyer_show_service._prepare_buyer_show_resume_row(row, run_params={}, log=lambda _: None))
                self.assertEqual(row["__resume_ai_job_uid"], uid)
                calls = []
                def transport(method, url, **options):
                    calls.append((method, url))
                    return 200, {"id": handle, "status": "completed", "data": [{"url": "https://example.invalid/a.png"}]}
                client = OneXMImageClient("mock", base_url="https://provider.example", transport=transport)
                with patch.object(ai_image_service, "create_image_client", return_value=client):
                    result = ai_image_service.run_job_with_one_xm(uid, settings={"base_url": "https://provider.example", "4k": "mock"},
                        runner=lambda *a, **kw: ai_image_service.run_image_task_until_done(*a, **kw, sleep_fn=lambda _: None))
                self.assertEqual([method for method, url in calls], ["GET"] if handle else [])
                self.assertEqual(result["ok"], bool(handle))
                if not handle:
                    self.assertEqual(result["summary"]["error_code"], "UNKNOWN_SUBMIT_RESULT")

    def test_unknown_submission_is_preserved_for_review_on_package_resume(self):
        row = self._source_rows()[0]
        targets = self.root / "original-package"
        row["本地图包文件夹"] = str(targets)
        job = buyer_show_service._create_buyer_show_job(row, {}, "test prompt", targets)
        seen = []

        def lost_response(method, _url, *, headers, **_kwargs):
            seen.append((method, headers.get("Idempotency-Key")))
            return 502, {"error": "lost provider receipt"}

        client = OneXMImageClient("mock-key", base_url="https://provider.example", transport=lost_response)
        settings = {"base_url": "https://provider.example", "4k": "mock-key"}
        with patch.object(ai_image_service, "create_image_client", return_value=client):
            first = buyer_show_service._run_buyer_show_ai_job_with_retry(
                job["job_uid"], settings=settings, log=lambda _: None, label="unknown",
            )
            data_sink.init_db()
            self.assertFalse(buyer_show_service._prepare_buyer_show_resume_row(row, run_params={}, log=lambda _: None))
            recovered = buyer_show_service._prepare_buyer_show_generation_row(
                row, run_params={}, settings=settings, log=lambda _: None,
            )

        self.assertEqual(first["summary"]["error_code"], "UNKNOWN_SUBMIT_RESULT")
        self.assertEqual(recovered["生图结果"], "待核对")
        self.assertEqual(recovered["AI任务ID"], job["job_uid"])
        self.assertEqual(data_sink.get_ai_image_job(job["job_uid"])["status"], "pending_review")
        self.assertEqual(seen, [("POST", first["summary"]["buyer_show_submission"]["idempotency_key"])])

    def test_finalize_generates_package_zip_summary_and_usage_record(self):
        generated = self.root / "generated.png"
        generated.write_bytes(PNG_1X1)
        created_jobs = []

        def fake_run(job_uid, settings=None):
            created_jobs.append(job_uid)
            return {
                "ok": True,
                "job_uid": job_uid,
                "summary": {
                    "task_id": "1xm-task-1",
                    "image_urls": ["https://cdn.example/generated.png"],
                    "runs": [{"task_id": "1xm-task-1", "image_urls": ["https://cdn.example/generated.png"]}],
                },
            }

        with (
            patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm", side_effect=fake_run),
            patch("core.buyer_show_service.ai_image_service.materialize_remote_image", return_value={
                "ok": True,
                "path": str(generated),
                "url": "https://cdn.example/generated.png",
            }),
        ):
            refs = buyer_show_service.finalize_buyer_show_outputs(
                data_rows=self._source_rows(),
                runtime_files=[],
                exported_files=[],
                run_params={"export_folder": str(self.root / "exports"), "package_name": "AI买家秀测试"},
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=lambda _msg: None,
            )

        package_root = Path(refs[0])
        zip_path = Path(refs[1])
        summary_path = Path(refs[2])
        usage_path = Path(refs[3])
        self.assertTrue(package_root.is_dir())
        self.assertTrue(zip_path.is_file())
        self.assertTrue(summary_path.is_file())
        self.assertTrue(usage_path.is_file())
        output_files = list(package_root.rglob("*AI买家秀.png"))
        self.assertEqual(len(output_files), 1)
        self.assertIn("ORD-1208326102205-00316_001_208326102205-00316_AI买家秀", output_files[0].name)
        with zipfile.ZipFile(zip_path) as archive:
            self.assertIn(output_files[0].relative_to(package_root.parent).as_posix(), archive.namelist())

        wb = load_workbook(summary_path)
        values = list(wb.active.iter_rows(values_only=True))
        headers = list(values[0])
        row = dict(zip(headers, values[1]))
        self.assertEqual(row["生图结果"], "已生成")
        self.assertEqual(row["AI任务ID"], created_jobs[0])
        self.assertEqual(row["1XM任务ID"], "1xm-task-1")

        usage_rows = data_sink.list_buyer_show_material_usage()
        self.assertEqual(len(usage_rows), 1)
        self.assertEqual(usage_rows[0]["style_code"], "208326102205")
        self.assertEqual(usage_rows[0]["model_cloud_path"], "买家秀图库/冬季/上装/女/model.jpg")
        self.assertIn(str(output_files[0]), usage_rows[0]["output_file"])

    def test_finalize_nests_outputs_under_model_subfolders(self):
        generated_a = self.root / "generated-a.png"
        generated_b = self.root / "generated-b.png"
        generated_a.write_bytes(PNG_1X1)
        generated_b.write_bytes(PNG_1X1)
        rows = [
            self._source_rows(style_color_code="208326102205-00316", unique_value="ORD-SAME")[0],
            self._source_rows(style_color_code="208326102205-00317", unique_value="ORD-SAME")[0],
        ]
        rows[0]["模拍细分文件夹"] = "模特A/正面"
        rows[1]["模拍细分文件夹"] = "模特B"
        rows[1]["模拍文件"] = "look-b.jpg"
        rows[1]["模拍云盘路径"] = "买家秀图库/208326102205/模特B/look-b.jpg"

        with (
            patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm", return_value={
                "ok": True,
                "summary": {"task_id": "1xm-task-subfolder", "image_urls": ["https://cdn.example/generated.png"]},
            }),
            patch("core.buyer_show_service.ai_image_service.materialize_remote_image", side_effect=[
                {"ok": True, "path": str(generated_a), "url": "https://cdn.example/generated-a.png"},
                {"ok": True, "path": str(generated_b), "url": "https://cdn.example/generated-b.png"},
            ]),
        ):
            refs = buyer_show_service.finalize_buyer_show_outputs(
                data_rows=rows,
                runtime_files=[],
                exported_files=[],
                run_params={
                    "export_folder": str(self.root / "exports"),
                    "package_name": "AI买家秀细分文件夹测试",
                    "ai_generation_concurrency": 1,
                    "ai_result_download_concurrency": 1,
                    "usage_record_mode": "ignore",
                },
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=lambda _msg: None,
            )

        package_root = Path(refs[0])
        nested_a = package_root / "ORD-SAME" / "模特A" / "正面"
        nested_b = package_root / "ORD-SAME" / "模特B"
        self.assertEqual(len(list(nested_a.glob("*AI买家秀.png"))), 1)
        self.assertEqual(len(list(nested_b.glob("*AI买家秀.png"))), 1)
        self.assertTrue(any("_001_208326102205-00316_AI买家秀" in path.name for path in nested_a.glob("*.png")))
        self.assertTrue(any("_001_208326102205-00317_AI买家秀" in path.name for path in nested_b.glob("*.png")))
        with zipfile.ZipFile(Path(refs[1])) as archive:
            names = archive.namelist()
        self.assertTrue(any("/ORD-SAME/模特A/正面/" in f"/{name}" for name in names))
        self.assertTrue(any("/ORD-SAME/模特B/" in f"/{name}" for name in names))

        wb = load_workbook(Path(refs[2]))
        values = list(wb.active.iter_rows(values_only=True))
        summary_rows = [dict(zip(values[0], value)) for value in values[1:]]
        self.assertEqual(summary_rows[0]["模拍细分文件夹"], "模特A/正面")
        self.assertEqual(summary_rows[0]["本地图包文件夹"], str(nested_a))
        self.assertEqual(summary_rows[1]["模拍细分文件夹"], "模特B")
        self.assertEqual(summary_rows[1]["本地图包文件夹"], str(nested_b))

    def test_finalize_skips_model_image_already_used_for_same_style_color(self):
        data_sink.create_buyer_show_material_usage({
            "style_code": "208326102205",
            "style_color_code": "208326102205-00316",
            "model_cloud_path": "买家秀图库/冬季/上装/女/model.jpg",
            "model_filename": "model.jpg",
        })
        with patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm") as run_job:
            refs = buyer_show_service.finalize_buyer_show_outputs(
                data_rows=self._source_rows(),
                runtime_files=[],
                exported_files=[],
                run_params={"export_folder": str(self.root / "exports"), "package_name": "AI买家秀测试"},
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=lambda _msg: None,
            )

        run_job.assert_not_called()
        summary_path = Path(refs[2])
        wb = load_workbook(summary_path)
        values = list(wb.active.iter_rows(values_only=True))
        headers = list(values[0])
        row = dict(zip(headers, values[1]))
        self.assertEqual(row["生图结果"], "已跳过")
        self.assertIn("使用记录已存在", row["备注"])

    def test_finalize_allows_same_model_image_for_different_style_color(self):
        data_sink.create_buyer_show_material_usage({
            "style_code": "208326102205",
            "style_color_code": "208326102205-00316",
            "model_cloud_path": "买家秀图库/冬季/上装/女/model.jpg",
            "model_filename": "model.jpg",
        })
        generated = self.root / "generated-different-color.png"
        generated.write_bytes(PNG_1X1)

        with (
            patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm", return_value={
                "ok": True,
                "summary": {"task_id": "1xm-task-different-color", "image_urls": ["https://cdn.example/generated.png"]},
            }) as run_job,
            patch("core.buyer_show_service.ai_image_service.materialize_remote_image", return_value={
                "ok": True,
                "path": str(generated),
                "url": "https://cdn.example/generated.png",
            }),
        ):
            refs = buyer_show_service.finalize_buyer_show_outputs(
                data_rows=self._source_rows(
                    style_color_code="208326102205-90001",
                    unique_value="ORD-1208326102205-90001",
                ),
                runtime_files=[],
                exported_files=[],
                run_params={"export_folder": str(self.root / "exports"), "package_name": "AI买家秀测试"},
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=lambda _msg: None,
            )

        run_job.assert_called_once()
        summary_path = Path(refs[2])
        wb = load_workbook(summary_path)
        values = list(wb.active.iter_rows(values_only=True))
        headers = list(values[0])
        row = dict(zip(headers, values[1]))
        self.assertEqual(row["生图结果"], "已生成")

    def test_finalize_retries_transient_generation_and_result_materialization(self):
        generated = self.root / "generated-after-retry.png"
        generated.write_bytes(PNG_1X1)
        transient = "[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol"

        with (
            patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm", side_effect=[
                {"ok": False, "summary": {"error": transient, "image_urls": []}},
                {"ok": True, "summary": {"task_id": "1xm-after-retry", "image_urls": ["https://proxy.example/image.png"]}},
            ]) as run_job,
            patch("core.buyer_show_service.ai_image_service.materialize_remote_image", side_effect=[
                RuntimeError(transient),
                {"ok": True, "path": str(generated), "url": "https://proxy.example/image.png"},
            ]) as materialize,
            patch("core.buyer_show_service.time.sleep"),
        ):
            refs = buyer_show_service.finalize_buyer_show_outputs(
                data_rows=self._source_rows(),
                runtime_files=[],
                exported_files=[],
                run_params={"export_folder": str(self.root / "exports"), "package_name": "AI买家秀重试测试"},
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=lambda _msg: None,
            )

        self.assertEqual(run_job.call_count, 2)
        self.assertEqual(materialize.call_count, 2)
        package_root = Path(refs[0])
        output_files = list(package_root.rglob("*AI买家秀.png"))
        self.assertEqual(len(output_files), 1)

    def test_finalize_retries_non_transient_generation_failure_up_to_three_attempts(self):
        generated = self.root / "generated-after-non-transient-retry.png"
        generated.write_bytes(PNG_1X1)

        with (
            patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm", side_effect=[
                {"ok": False, "summary": {"error": "provider rejected first attempt", "image_urls": []}},
                {"ok": False, "summary": {"error": "provider rejected second attempt", "image_urls": []}},
                {"ok": True, "summary": {"task_id": "1xm-third-attempt", "image_urls": ["https://proxy.example/image.png"]}},
            ]) as run_job,
            patch("core.buyer_show_service.ai_image_service.materialize_remote_image", return_value={
                "ok": True,
                "path": str(generated),
                "url": "https://proxy.example/image.png",
            }),
            patch("core.buyer_show_service.time.sleep"),
        ):
            refs = buyer_show_service.finalize_buyer_show_outputs(
                data_rows=self._source_rows(),
                runtime_files=[],
                exported_files=[],
                run_params={"export_folder": str(self.root / "exports"), "package_name": "AI买家秀非临时失败重试"},
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=lambda _msg: None,
            )

        self.assertEqual(run_job.call_count, 3)
        package_root = Path(refs[0])
        output_files = list(package_root.rglob("*AI买家秀.png"))
        self.assertEqual(len(output_files), 1)

    def test_finalize_runs_ai_generation_with_configured_concurrency_window(self):
        source_rows = []
        for index in range(5):
            row = self._source_rows(
                style_color_code=f"208326102205-0031{index}",
                unique_value=f"ORD-{index}",
            )[0]
            row["表格行号"] = index + 2
            row["模拍文件"] = f"model-{index}.jpg"
            row["模拍云盘路径"] = f"买家秀图库/冬季/上装/女/model-{index}.jpg"
            source_rows.append(row)

        active = 0
        max_active = 0
        lock = threading.Lock()

        def fake_prepare(row, **_kwargs):
            nonlocal active, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.05)
            with lock:
                active -= 1
            row["生图结果"] = "待落图"
            row["AI任务ID"] = f"job-{row['表格行号']}"
            row["__generation_urls"] = [f"https://proxy.example/{row['表格行号']}.png"]
            row["__generation_prompt"] = "prompt"
            return row

        def fake_materialize(row, **_kwargs):
            row["生图结果"] = "已生成"
            row["生图文件"] = ""
            row["__usage_record_time"] = "2026-08-21T15:00:00"
            return row

        logs = []
        with (
            patch("core.buyer_show_service._prepare_buyer_show_generation_row", side_effect=fake_prepare) as prepare,
            patch("core.buyer_show_service._materialize_buyer_show_generation_row", side_effect=fake_materialize) as materialize,
        ):
            buyer_show_service.finalize_buyer_show_outputs(
                data_rows=source_rows,
                runtime_files=[],
                exported_files=[],
                run_params={
                    "export_folder": str(self.root / "exports"),
                    "package_name": "AI买家秀并发测试",
                    "ai_generation_concurrency": 3,
                    "ai_result_download_concurrency": 2,
                    "usage_record_mode": "ignore",
                },
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=logs.append,
            )

        self.assertEqual(prepare.call_count, 5)
        self.assertEqual(materialize.call_count, 5)
        self.assertGreaterEqual(max_active, 2)
        self.assertTrue(any("AI 生图并发窗口：3" in line for line in logs))
        self.assertTrue(any("AI 结果落图并发窗口：2" in line for line in logs))

    def test_finalize_downloads_ready_results_before_all_generation_links_are_collected(self):
        source_rows = []
        for index in range(6):
            row = self._source_rows(
                style_color_code=f"208326102205-0032{index}",
                unique_value=f"ORD-link-{index}",
            )[0]
            row["表格行号"] = index + 2
            row["模拍文件"] = f"model-link-{index}.jpg"
            row["模拍云盘路径"] = f"买家秀图库/冬季/上装/女/model-link-{index}.jpg"
            source_rows.append(row)

        events = []
        lock = threading.Lock()
        materialize_started = threading.Event()

        def fake_prepare(row, **_kwargs):
            with lock:
                events.append(f"prepare-{row['表格行号']}")
            if row["表格行号"] != 2:
                materialize_started.wait(2)
            row["生图结果"] = "待落图"
            row["AI任务ID"] = f"job-{row['表格行号']}"
            row["__generation_urls"] = [f"https://proxy.example/{row['表格行号']}.png"]
            row["__generation_prompt"] = "prompt"
            return row

        def fake_materialize(row, **_kwargs):
            with lock:
                events.append(f"materialize-{row['表格行号']}")
            materialize_started.set()
            row["生图结果"] = "已生成"
            row["生图文件"] = ""
            row["__usage_record_time"] = "2026-08-21T15:00:00"
            return row

        with (
            patch("core.buyer_show_service._prepare_buyer_show_generation_row", side_effect=fake_prepare),
            patch("core.buyer_show_service._materialize_buyer_show_generation_row", side_effect=fake_materialize),
        ):
            buyer_show_service.finalize_buyer_show_outputs(
                data_rows=source_rows,
                runtime_files=[],
                exported_files=[],
                run_params={
                    "export_folder": str(self.root / "exports"),
                    "package_name": "AI买家秀流水线落图测试",
                    "ai_generation_concurrency": 2,
                    "ai_result_download_concurrency": 2,
                    "usage_record_mode": "ignore",
                },
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=lambda _msg: None,
            )

        first_materialize = next(index for index, event in enumerate(events) if event.startswith("materialize-"))
        last_prepare = max(index for index, event in enumerate(events) if event.startswith("prepare-"))
        self.assertLess(first_materialize, last_prepare)

    def test_finalize_marks_materialization_failure_without_usage_record(self):
        with (
            patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm", return_value={
                "ok": True,
                "summary": {"task_id": "1xm-task-download-fail", "image_urls": ["https://cdn.example/generated.png"]},
            }),
            patch("core.buyer_show_service.ai_image_service.materialize_remote_image", side_effect=RuntimeError("download failed")),
        ):
            refs = buyer_show_service.finalize_buyer_show_outputs(
                data_rows=self._source_rows(),
                runtime_files=[],
                exported_files=[],
                run_params={"export_folder": str(self.root / "exports"), "package_name": "AI买家秀落图失败测试"},
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=lambda _msg: None,
            )

        package_root = Path(refs[0])
        self.assertFalse(list(package_root.rglob("*AI买家秀.png")))
        self.assertEqual(data_sink.list_buyer_show_material_usage(), [])
        wb = load_workbook(Path(refs[2]))
        values = list(wb.active.iter_rows(values_only=True))
        row = dict(zip(values[0], values[1]))
        self.assertEqual(row["生图结果"], "落图失败")
        self.assertIn("download failed", row["备注"])

    def test_resume_mode_reuses_existing_package_output_without_ai_or_download(self):
        package_root = self.root / "exports" / "AI买家秀测试"
        target_dir = package_root / "ORD-1208326102205-00316"
        target_dir.mkdir(parents=True, exist_ok=True)
        existing_output = target_dir / "ORD-1208326102205-00316_001_208326102205-00316_AI买家秀.png"
        existing_output.write_bytes(PNG_1X1)
        stale_summary = package_root / f"{package_root.name}_执行结果.xlsx"
        stale_summary.write_text("old", encoding="utf-8")
        stale_zip = package_root.parent / f"{package_root.name}.zip"
        stale_zip.write_bytes(b"old zip")

        with (
            patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm") as run_job,
            patch("core.buyer_show_service.ai_image_service.materialize_remote_image") as materialize,
        ):
            refs = buyer_show_service.finalize_buyer_show_outputs(
                data_rows=self._source_rows(),
                runtime_files=[],
                exported_files=[],
                run_params={
                    "export_folder": str(package_root.parent),
                    "package_name": package_root.name,
                    "execute_mode": "resume",
                    "resume_package_dir": str(package_root),
                    "usage_record_mode": "ignore",
                },
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=lambda _msg: None,
            )

        run_job.assert_not_called()
        materialize.assert_not_called()
        self.assertEqual(Path(refs[0]), package_root)
        self.assertEqual(Path(refs[1]), stale_zip)
        self.assertEqual(Path(refs[2]), stale_summary)
        self.assertFalse((package_root / f"{package_root.name}_执行结果_2.xlsx").exists())
        self.assertFalse((package_root.parent / f"{package_root.name}_2.zip").exists())
        self.assertEqual(sorted(path.name for path in target_dir.glob("*AI买家秀*.png")), [existing_output.name])

        wb = load_workbook(stale_summary)
        values = list(wb.active.iter_rows(values_only=True))
        row = dict(zip(values[0], values[1]))
        self.assertEqual(row["生图结果"], "已生成")
        self.assertEqual(row["生图文件"], str(existing_output))
        self.assertIn("续跑复用原图包已有成品", row["备注"])

    def test_resume_mode_reuses_completed_ai_job_url_when_output_is_missing(self):
        package_root = self.root / "exports" / "AI买家秀测试"
        package_root.mkdir(parents=True, exist_ok=True)
        source_row = self._source_rows()[0]
        generated = self.root / "generated-from-reused-url.png"
        generated.write_bytes(PNG_1X1)

        data_sink.create_ai_image_job({
            "job_uid": "buyer-show-done-job",
            "title": "done buyer show job",
            "prompt": "stored prompt",
            "model_key": "gpt-image-2",
            "status": "completed",
            "output_dir": str(package_root / source_row["唯一值"]),
            "params": {
                "workflow": buyer_show_service.BUYER_SHOW_TASK_ID,
                "style_color_code": source_row["款色号"],
                "main_image_path": source_row["模拍本地文件"],
                "reference_image_paths": [source_row["平铺本地文件"]],
            },
            "summary": {
                "task_id": "1xm-reused-task",
                "image_urls": ["https://cdn.example/reused.png"],
            },
        })

        with (
            patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm") as run_job,
            patch("core.buyer_show_service.ai_image_service.materialize_remote_image", return_value={
                "ok": True,
                "path": str(generated),
                "url": "https://cdn.example/reused.png",
            }) as materialize,
        ):
            refs = buyer_show_service.finalize_buyer_show_outputs(
                data_rows=[source_row],
                runtime_files=[],
                exported_files=[],
                run_params={
                    "export_folder": str(package_root.parent),
                    "package_name": package_root.name,
                    "execute_mode": "recover",
                    "resume_package_dir": str(package_root),
                    "usage_record_mode": "ignore",
                },
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=lambda _msg: None,
            )

        run_job.assert_not_called()
        materialize.assert_called_once()
        package_outputs = list(Path(refs[0]).rglob("*AI买家秀.png"))
        self.assertEqual(len(package_outputs), 1)
        self.assertIn("_001_208326102205-00316_AI买家秀", package_outputs[0].name)

        wb = load_workbook(Path(refs[2]))
        values = list(wb.active.iter_rows(values_only=True))
        row = dict(zip(values[0], values[1]))
        self.assertEqual(row["生图结果"], "已生成")
        self.assertEqual(row["AI任务ID"], "buyer-show-done-job")
        self.assertEqual(row["1XM任务ID"], "1xm-reused-task")
        self.assertIn("续跑复用已完成 AI 生图链接", row["备注"])

    def test_resume_mode_derives_ordinals_from_full_row_order(self):
        package_root = self.root / "exports" / "AI买家秀测试"
        target_dir = package_root / "ORD-SAME"
        target_dir.mkdir(parents=True, exist_ok=True)
        first_existing = target_dir / "ORD-SAME_001_208326102205-00310_AI买家秀.png"
        first_existing.write_bytes(PNG_1X1)
        generated = self.root / "generated-second-row.png"
        generated.write_bytes(PNG_1X1)
        rows = [
            self._source_rows(style_color_code="208326102205-00310", unique_value="ORD-SAME")[0],
            self._source_rows(style_color_code="208326102205-00311", unique_value="ORD-SAME")[0],
        ]
        rows[1]["模拍文件"] = "model-second.jpg"
        rows[1]["模拍云盘路径"] = "买家秀图库/冬季/上装/女/model-second.jpg"

        with (
            patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm", return_value={
                "ok": True,
                "summary": {"task_id": "1xm-second", "image_urls": ["https://cdn.example/second.png"]},
            }),
            patch("core.buyer_show_service.ai_image_service.materialize_remote_image", return_value={
                "ok": True,
                "path": str(generated),
                "url": "https://cdn.example/second.png",
            }),
        ):
            refs = buyer_show_service.finalize_buyer_show_outputs(
                data_rows=rows,
                runtime_files=[],
                exported_files=[],
                run_params={
                    "export_folder": str(package_root.parent),
                    "package_name": package_root.name,
                    "execute_mode": "resume",
                    "resume_package_dir": str(package_root),
                    "usage_record_mode": "ignore",
                },
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=lambda _msg: None,
            )

        output_names = sorted(path.name for path in Path(refs[0]).rglob("*AI买家秀.png"))
        self.assertIn("ORD-SAME_001_208326102205-00310_AI买家秀.png", output_names)
        self.assertIn("ORD-SAME_002_208326102205-00311_AI买家秀.png", output_names)

    def test_result_url_candidates_prefer_proxy_before_direct_image(self):
        url = (
            "https://one-xm-proxy.crawshrimp.com/v1/proxy-image"
            "?url=https%3A%2F%2Fimg.1xm.ai%2Fgenerated%2Ftask_1_0.png"
        )

        self.assertEqual(buyer_show_service._candidate_result_urls(url), [
            url,
            "https://img.1xm.ai/generated/task_1_0.png",
        ])

    def test_finalize_records_parent_style_code_for_joined_style_color(self):
        generated = self.root / "generated-joined.png"
        generated.write_bytes(PNG_1X1)

        with (
            patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm", return_value={
                "ok": True,
                "summary": {"task_id": "1xm-task-joined", "image_urls": ["https://cdn.example/generated-joined.png"]},
            }),
            patch("core.buyer_show_service.ai_image_service.materialize_remote_image", return_value={
                "ok": True,
                "path": str(generated),
                "url": "https://cdn.example/generated-joined.png",
            }),
        ):
            buyer_show_service.finalize_buyer_show_outputs(
                data_rows=self._source_rows(
                    style_color_code="20842610420180915",
                    unique_value="120842610420180915",
                ),
                runtime_files=[],
                exported_files=[],
                run_params={"export_folder": str(self.root / "exports"), "package_name": "AI买家秀测试"},
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=lambda _msg: None,
            )

        usage_rows = data_sink.list_buyer_show_material_usage()
        self.assertEqual(len(usage_rows), 1)
        self.assertEqual(usage_rows[0]["style_code"], "208426104201")
        self.assertEqual(usage_rows[0]["style_color_code"], "20842610420180915")

    def test_finalize_derives_generation_size_from_model_image_ratio(self):
        rows = self._source_rows()
        Path(rows[0]["模拍本地文件"]).write_bytes(png_header_with_size(900, 1600))
        generated = self.root / "generated-source-ratio.png"
        generated.write_bytes(PNG_1X1)
        captured = {}

        def fake_run(job_uid, settings=None):
            job = data_sink.get_ai_image_job(job_uid) or {}
            captured["job_model_key"] = job.get("model_key")
            captured.update(job.get("params") or {})
            return {
                "ok": True,
                "summary": {"task_id": "1xm-source-ratio", "image_urls": ["https://cdn.example/generated.png"]},
            }

        with (
            patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm", side_effect=fake_run),
            patch("core.buyer_show_service.ai_image_service.materialize_remote_image", return_value={
                "ok": True,
                "path": str(generated),
                "url": "https://cdn.example/generated.png",
            }),
        ):
            buyer_show_service.finalize_buyer_show_outputs(
                data_rows=rows,
                runtime_files=[],
                exported_files=[],
                run_params={"export_folder": str(self.root / "exports"), "package_name": "AI买家秀原图比例测试"},
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=lambda _msg: None,
            )

        self.assertEqual(captured["size"], "2160x3840")
        self.assertEqual(captured["job_model_key"], "gpt-image-2")
        self.assertEqual(captured["model_id"], "gpt-image-4k")
        self.assertEqual(captured["model"], "gpt-image-2")
        self.assertEqual(captured["model_key_tier"], "4k")
        self.assertEqual(captured["ratio"], "9:16")
        self.assertEqual(captured["source_image_width"], 900)
        self.assertEqual(captured["source_image_height"], 1600)
        self.assertEqual(captured["source_image_ratio"], "9:16")
        self.assertEqual(captured["image_size_strategy"], "source_ratio")

    def test_finalize_uses_selected_gpt_2k_model_tier_for_source_ratio(self):
        rows = self._source_rows()
        Path(rows[0]["模拍本地文件"]).write_bytes(png_header_with_size(900, 1600))
        generated = self.root / "generated-source-ratio-2k.png"
        generated.write_bytes(PNG_1X1)
        captured = {}

        def fake_run(job_uid, settings=None):
            job = data_sink.get_ai_image_job(job_uid) or {}
            captured["job_model_key"] = job.get("model_key")
            captured.update(job.get("params") or {})
            return {
                "ok": True,
                "summary": {"task_id": "1xm-source-ratio-2k", "image_urls": ["https://cdn.example/generated-2k.png"]},
            }

        with (
            patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm", side_effect=fake_run),
            patch("core.buyer_show_service.ai_image_service.materialize_remote_image", return_value={
                "ok": True,
                "path": str(generated),
                "url": "https://cdn.example/generated-2k.png",
            }),
        ):
            buyer_show_service.finalize_buyer_show_outputs(
                data_rows=rows,
                runtime_files=[],
                exported_files=[],
                run_params={
                    "export_folder": str(self.root / "exports"),
                    "package_name": "AI买家秀2K模型测试",
                    "model_id": "gpt-image-2k",
                },
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "2k": "secret"},
                log=lambda _msg: None,
            )

        self.assertEqual(captured["size"], "1152x2048")
        self.assertEqual(captured["job_model_key"], "gpt-image-2")
        self.assertEqual(captured["model_id"], "gpt-image-2k")
        self.assertEqual(captured["model"], "gpt-image-2")
        self.assertEqual(captured["model_key_tier"], "2k")
        self.assertEqual(captured["ratio"], "9:16")

    def test_finalize_uses_selected_gemini_model_with_source_ratio_payload(self):
        rows = self._source_rows()
        Path(rows[0]["模拍本地文件"]).write_bytes(png_header_with_size(900, 1600))
        generated = self.root / "generated-gemini.png"
        generated.write_bytes(PNG_1X1)
        captured = {}

        def fake_run(job_uid, settings=None):
            job = data_sink.get_ai_image_job(job_uid) or {}
            assets = data_sink.list_ai_image_assets(job_uid)
            captured["job_model_key"] = job.get("model_key")
            captured.update(job.get("params") or {})
            captured["payload"] = ai_image_service.build_one_xm_payload(
                job,
                assets,
                file_to_data_url_fn=lambda _path: "data:image/png;base64,AA==",
            )
            return {
                "ok": True,
                "summary": {"task_id": "1xm-gemini", "image_urls": ["https://cdn.example/generated-gemini.png"]},
            }

        with (
            patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm", side_effect=fake_run),
            patch("core.buyer_show_service.ai_image_service.materialize_remote_image", return_value={
                "ok": True,
                "path": str(generated),
                "url": "https://cdn.example/generated-gemini.png",
            }),
        ):
            buyer_show_service.finalize_buyer_show_outputs(
                data_rows=rows,
                runtime_files=[],
                exported_files=[],
                run_params={
                    "export_folder": str(self.root / "exports"),
                    "package_name": "AI买家秀Gemini模型测试",
                    "model_id": "gemini-3-pro-image-preview",
                },
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={
                    "base_url": "https://api.example",
                    "ai.1xm.gemini_3_pro_image_preview_key": "secret",
                },
                log=lambda _msg: None,
            )

        self.assertEqual(captured["job_model_key"], "gemini-3-pro-image-preview")
        self.assertEqual(captured["model_id"], "gemini-3-pro-image-preview")
        self.assertEqual(captured["model"], "gemini-3-pro-image-preview")
        self.assertEqual(captured["model_key_tier"], "ai.1xm.gemini_3_pro_image_preview_key")
        self.assertEqual(captured["resolution"], "2K")
        self.assertEqual(captured["ratio"], "9:16")
        self.assertEqual(captured["source_image_ratio"], "9:16")
        self.assertEqual(captured["payload"]["model"], "gemini-3-pro-image-preview")
        self.assertEqual(captured["payload"]["size"], "9:16")
        self.assertEqual(captured["payload"]["quality"], "2K")
        self.assertNotIn("n", captured["payload"])

    def test_finalize_uses_actual_image_header_for_package_extension(self):
        generated = self.root / "generated-mislabeled.png"
        generated.write_bytes(JPEG_HEADER_BYTES)

        with (
            patch("core.buyer_show_service.ai_image_service.run_job_with_one_xm", return_value={
                "ok": True,
                "summary": {"task_id": "1xm-task-jpeg", "image_urls": ["https://cdn.example/generated.png"]},
            }),
            patch("core.buyer_show_service.ai_image_service.materialize_remote_image", return_value={
                "ok": True,
                "path": str(generated),
                "url": "https://cdn.example/generated.png",
            }),
        ):
            refs = buyer_show_service.finalize_buyer_show_outputs(
                data_rows=self._source_rows(),
                runtime_files=[],
                exported_files=[],
                run_params={"export_folder": str(self.root / "exports"), "package_name": "AI买家秀测试"},
                runtime_artifact_dir=str(self.root / "runtime"),
                settings={"base_url": "https://api.example", "4k": "secret"},
                log=lambda _msg: None,
            )

        package_root = Path(refs[0])
        output_files = list(package_root.rglob("*AI买家秀.jpg"))
        self.assertEqual(len(output_files), 1)
        self.assertFalse(list(package_root.rglob("*AI买家秀.png")))

    def test_default_prompt_treats_sets_as_full_outfit_replacement(self):
        prompt = buyer_show_service.build_buyer_show_prompt({
            "AI素材库路径": "巴拉搜索渠道-淘系//买家秀图库/冬季/套装/婴幼童-长袖长裤两件套/男/",
            "款色号": "20842610420180915",
        }, {})

        self.assertIn("完整套装商品", prompt)
        self.assertIn("上衣、下装", prompt)
        self.assertIn("不要只替换上衣或只替换裤子", prompt)
        self.assertIn("不要保留原模拍图里原有服装的颜色和款式", prompt)

    def test_download_only_packages_downloaded_materials_for_review(self):
        refs = buyer_show_service.finalize_buyer_show_outputs(
            data_rows=self._source_rows(),
            runtime_files=[],
            exported_files=[],
            run_params={
                "export_folder": str(self.root / "exports"),
                "package_name": "AI买家秀测试",
                "execute_mode": "download_only",
            },
            runtime_artifact_dir=str(self.root / "runtime"),
            settings={"base_url": "https://api.example", "4k": "secret"},
            log=lambda _msg: None,
        )

        package_root = Path(refs[0])
        copied = sorted(path.name for path in package_root.rglob("*") if path.is_file() and "AI买家秀" not in path.name)
        self.assertEqual(len(copied), 2)
        self.assertTrue(all(name.endswith(".png") for name in copied))
        self.assertTrue(any("模拍原图" in name for name in copied))
        self.assertTrue(any("平铺参考图" in name for name in copied))
        wb = load_workbook(Path(refs[2]))
        values = list(wb.active.iter_rows(values_only=True))
        row = dict(zip(values[0], values[1]))
        self.assertEqual(row["生图结果"], "待生成")
        self.assertIn("已打包下载素材 2 个", row["备注"])

    def test_default_output_root_is_downloads_full_batch_folder(self):
        refs = buyer_show_service.finalize_buyer_show_outputs(
            data_rows=self._source_rows(),
            runtime_files=[],
            exported_files=[],
            run_params={
                "package_name": "AI买家秀默认目录",
                "execute_mode": "download_only",
            },
            runtime_artifact_dir=str(self.root / "runtime"),
            settings={"base_url": "https://api.example", "4k": "secret"},
            log=lambda _msg: None,
        )

        package_root = Path(refs[0])
        self.assertEqual(package_root.parent, self.root / "home" / "Downloads" / "AI 买家秀全量测试")
        self.assertTrue(package_root.is_dir())


if __name__ == "__main__":
    unittest.main()
