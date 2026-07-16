from __future__ import annotations

import runpy
import unittest
from pathlib import Path

from core import adapter_loader
from core.agent.capabilities.script_profiles import (
    build_script_capability_profile,
    compact_capability_profile,
    profile_hash,
)


class ScriptCapabilityProfileTests(unittest.TestCase):
    def test_profile_extracts_manifest_and_script_runtime_signals(self):
        adapter = {
            "id": "weak-adapter",
            "name": "运营助手",
            "description": "内部运营自动化",
            "entry_url": "https://fmp.semirapp.com/web/index#/home/file",
        }
        task = {
            "id": "task_01",
            "name": "执行任务",
            "description": "按款号下载云盘图片并导出结果",
            "script": "task.js",
            "skip_auth": False,
            "browser_workspace": True,
            "params": [
                {"id": "cloud_path", "type": "text", "required": True, "label": "云盘路径"},
                {"id": "item_codes", "type": "textarea", "required": True, "label": "款号"},
            ],
            "output": [{"type": "excel", "filename": "下载结果_{timestamp}.xlsx"}],
            "risk": {"level": "L2"},
        }
        script = b"""
        const params = window.__CRAWSHRIMP_PARAMS__ || {}
        const cloudPath = params.cloud_path
        const codes = String(params.item_codes || '').split(/\n+/)
        return { action: 'download_urls', items: urls, next_phase: 'finalize' }
        return { action: 'complete', data: rows }
        """

        profile = build_script_capability_profile(
            adapter,
            task,
            executable_files={"task.js": script},
            manifest_sha256="sha256-manifest",
        )

        self.assertEqual(profile["capability_id"], "script:weak-adapter/task_01")
        self.assertIn("download", profile["supported_actions"])
        self.assertIn("item_code", profile["supported_entities"])
        self.assertIn("cloud_path", [item["id"] for item in profile["required_inputs"]])
        self.assertIn("item_codes", [item["id"] for item in profile["required_inputs"]])
        self.assertIn("download_urls", profile["runtime_actions"])
        self.assertIn("complete", profile["success_signals"])
        self.assertIn("file_folder", [item["type"] for item in profile["outputs"]])
        self.assertIn("spreadsheet", [item["type"] for item in profile["outputs"]])
        self.assertIn("logged_in_browser_session", profile["preconditions"])
        self.assertTrue(profile["evidence"])
        self.assertEqual(profile["fingerprints"]["manifest_sha256"], "sha256-manifest")
        self.assertTrue(profile_hash(profile))

    def test_compact_profile_keeps_ai_useful_fields_without_raw_source(self):
        profile = build_script_capability_profile(
            {"id": "a", "name": "A"},
            {
                "id": "t",
                "name": "下载图片",
                "description": "按款号下载图片",
                "script": "task.js",
                "params": [{"id": "item_codes", "required": True}],
                "output": [],
            },
            executable_files={"task.js": b"const secret='authorization: Bearer abc'; return { action: 'download_urls' }"},
        )

        compact = compact_capability_profile(profile)

        self.assertIn("purpose_summary", compact)
        self.assertIn("supported_actions", compact)
        self.assertNotIn("raw_source", compact)
        self.assertNotIn("Bearer abc", str(compact))
        self.assertNotIn("authorization", str(compact).lower())


class SemirGoldenProfileTests(unittest.TestCase):
    def test_semir_batch_image_download_profile_explains_actual_capability(self):
        adapter = next(item for item in adapter_loader.scan_all() if getattr(item, "id", "") == "semir-cloud-drive")
        task = next(item for item in adapter.tasks if item.id == "batch_image_download")
        adapter_dir = adapter_loader.get_adapter_dir("semir-cloud-drive")
        script_bytes = (Path(adapter_dir) / "batch-image-download.js").read_bytes()

        profile = build_script_capability_profile(
            adapter,
            task,
            executable_files={"batch-image-download.js": script_bytes},
        )

        joined = str(profile)
        self.assertEqual("script:semir-cloud-drive/batch_image_download", profile["capability_id"])
        self.assertIn("search", profile["supported_actions"])
        self.assertIn("download", profile["supported_actions"])
        self.assertNotIn("upload", profile["supported_actions"])
        self.assertNotIn("generate", profile["supported_actions"])
        self.assertIn("item_code", profile["supported_entities"])
        self.assertIn("cloud_path", [item["id"] for item in profile["required_inputs"]])
        self.assertIn("item_codes", [item["id"] for item in profile["required_inputs"]])
        self.assertIn("download_urls", profile["runtime_actions"])
        self.assertIn("next_phase", profile["runtime_actions"])
        self.assertIn("complete", profile["runtime_actions"])
        self.assertIn("browser_workspace", profile["browser_requirements"])
        self.assertIn("https://fmp.semirapp.com", profile["browser_requirements"]["entry_url"])
        self.assertIn("file_folder", [item["type"] for item in profile["outputs"]])
        self.assertIn("spreadsheet", [item["type"] for item in profile["outputs"]])
        self.assertIn("logged_in_browser_session", profile["preconditions"])
        self.assertNotIn("/Users/", joined)
        self.assertNotIn("authorization", joined.lower())

    def test_mop_cloud_folder_profile_does_not_claim_semir_platform(self):
        adapter = next(item for item in adapter_loader.scan_all() if getattr(item, "id", "") == "mop-ops-assistant")
        task = next(item for item in adapter.tasks if item.id == "cloud_folder_download")
        profile = build_script_capability_profile(adapter, task, executable_files={})

        self.assertNotIn("semir-cloud-drive", profile["platform_aliases"])
        self.assertNotIn("森马云盘", str(profile["platform_aliases"]))


class ScriptCapabilityProfileReportSchemaTests(unittest.TestCase):
    def test_matrix_runner_rejects_an_invalid_report_against_adjacent_draft_2020_schema(self):
        runner = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts" / "agent-script-capability-profile-matrix.py"))
        validate_report = runner.get("validate_report")
        self.assertTrue(callable(validate_report), "matrix runner must expose report schema validation")

        invalid_report = {
            "generated_at": "2026-07-15T00:00:00+00:00",
            "total_tasks": 0,
            "profile_ok": True,
            "failures": [],
            "profiles": [],
        }
        with self.assertRaisesRegex(ValueError, r"\$\.total_tasks"):
            validate_report(invalid_report)


if __name__ == "__main__":
    unittest.main()
