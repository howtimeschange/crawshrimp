import json
import os
import tempfile
import unittest
from unittest.mock import patch

from core import data_sink, digital_employee_service
from core.config import DEFAULT_CONFIG


class DigitalEmployeeServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = patch.dict(os.environ, {"CRAWSHRIMP_DATA": self.tmp.name}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        data_sink.init_db()

    def test_default_config_has_no_real_digital_employee_secret(self):
        cfg = DEFAULT_CONFIG["digital_employee"]

        self.assertEqual(cfg["source_system_code"], "src_2090015032182059008")
        self.assertEqual(cfg["source_system_name"], "抓虾")
        self.assertEqual(cfg["api_key"], "")
        self.assertEqual(cfg["platform_id_map_json"], "{}")
        self.assertFalse(cfg["enabled"])
        self.assertFalse(cfg["report_enabled"])

    def test_public_settings_redacts_digital_employee_api_key(self):
        from core import api_server

        with patch("core.api_server.load_config", return_value={
            "digital_employee": {
                "enabled": True,
                "report_enabled": True,
                "source_system_code": "src_2090015032182059008",
                "source_system_name": "抓虾",
                "api_key": "unit-secret-key",
            }
        }):
            public = api_server._public_settings()

        self.assertTrue(public["digital_employee"]["api_key_configured"])
        self.assertNotIn("api_key", public["digital_employee"])

    def test_catalog_maps_semir_cloud_drive_to_three_org_employees(self):
        items = [
            item for item in digital_employee_service.CATALOG
            if "semir-cloud-drive/batch_image_download" in item.task_refs
        ]

        self.assertEqual(len(items), 3)
        self.assertEqual({item.first_org_code for item in items}, {"705713702", "709798010", "846011004"})

    def test_find_employee_prefers_profile_org_match(self):
        employee = digital_employee_service.find_employee(
            "semir-cloud-drive",
            "batch_image_download",
            {"firstOrgCode": "846011004", "secondOrgCode": "846004034"},
        )

        self.assertIsNotNone(employee)
        self.assertEqual(employee.employee, "森马云盘素材整理员工2")

    def test_extract_profile_does_not_treat_user_id_as_org_code(self):
        profile = digital_employee_service._extract_profile({
            "data": {
                "entity": {
                    "idt_user__id": "1999000000000000000",
                    "orgs": [
                        {
                            "idt_user_org_link__user_id": "1999000000000000000",
                            "idt_user_org_link__dept_id": "705713702",
                            "idt_user_org_link__org_code": "998485001",
                        }
                    ],
                }
            }
        })

        self.assertEqual(profile["userId"], "1999000000000000000")
        self.assertEqual(profile["firstOrgCode"], "705713702")
        self.assertEqual(profile["secondOrgCode"], "998485001")

    def test_extract_profile_ignores_unknown_internal_org_codes(self):
        profile = digital_employee_service._extract_profile({
            "data": {
                "entity": {
                    "idt_user__id": "1999000000000000000",
                    "orgs": [
                        {
                            "idt_user_org_link__dept_id": "1699951",
                            "idt_user_org_link__org_code": "2289559332201633147",
                        }
                    ],
                }
            }
        })

        self.assertEqual(profile["firstOrgCode"], "")
        self.assertEqual(profile["secondOrgCode"], "")

    def test_build_report_payload_uses_platform_ids_and_required_fields(self):
        run_id = data_sink.begin_run("semir-cloud-drive", "batch_image_download")
        data_sink.finish_run(run_id, 2, ["/tmp/result.xlsx"])
        run = data_sink.get_task_run(run_id)
        employee = digital_employee_service.find_employee("semir-cloud-drive", "batch_image_download", {})

        platform_map = {
            employee.record_id: {
                "externalWorkItemId": "2089983034263220224",
                "externalAiAssetId": "2089983034414215168",
            }
        }
        with patch("core.digital_employee_service.load_config", return_value={
            "digital_employee": {"platform_id_map_json": json.dumps(platform_map)}
        }):
            payload = digital_employee_service.build_report_payload(
                run,
                employee,
                {"userId": "u-1", "firstOrgCode": "705713702", "secondOrgCode": "998485001"},
            )

        self.assertEqual(payload["reportEventId"], f"crawshrimp:{run_id}:{employee.record_id}")
        self.assertEqual(payload["externalWorkItemId"], "2089983034263220224")
        self.assertEqual(payload["externalAiAssetId"], "2089983034414215168")
        self.assertEqual(payload["user"]["userId"], "u-1")
        self.assertEqual(payload["executeStatus"], 1)
        self.assertEqual(payload["adoptionRate"], 1)

    def test_capture_report_skips_without_platform_ids(self):
        run_id = data_sink.begin_run("semir-cloud-drive", "batch_image_download")
        data_sink.finish_run(run_id, 1, [])
        data_sink.save_digital_employee_profile({"userId": "u-1"})

        with patch("core.digital_employee_service.load_config", return_value={
            "digital_employee": {"enabled": True, "report_enabled": True, "api_key": "unit-key"}
        }):
            result = digital_employee_service.capture_task_run_report(
                run_id, "semir-cloud-drive", "batch_image_download", "done"
            )

        self.assertTrue(result["skipped"])
        self.assertEqual(result["reason"], "platform_ids_missing")
        reports = data_sink.list_digital_employee_reports(limit=10)
        self.assertEqual(reports[0]["status"], "skipped")
        self.assertEqual(reports[0]["last_error"], "Platform work item / AI asset ID missing")

    def test_report_outbox_is_idempotent_by_report_event_id(self):
        event_id = "crawshrimp:1:lx3M1q7kMd"

        first = data_sink.save_digital_employee_report(
            event_id,
            1,
            "semir-cloud-drive",
            "batch_image_download",
            {"reportEventId": event_id, "value": 1},
        )
        second = data_sink.save_digital_employee_report(
            event_id,
            1,
            "semir-cloud-drive",
            "batch_image_download",
            {"reportEventId": event_id, "value": 2},
        )

        self.assertEqual(first["report_event_id"], event_id)
        self.assertEqual(second["payload"]["value"], 2)
        self.assertEqual(len(data_sink.list_digital_employee_reports(limit=10)), 1)

    def test_sync_catalog_reports_creation_unsupported_and_returns_id_template(self):
        result = digital_employee_service.sync_catalog(dry_run=True)

        self.assertFalse(result["ok"])
        self.assertTrue(result["unsupported"])
        self.assertEqual(len(result["platformIdTemplate"]), 29)
        self.assertEqual(result["platformIdTemplate"][0]["externalWorkItemId"], "")


if __name__ == "__main__":
    unittest.main()
