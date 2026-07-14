from pathlib import Path
import unittest

import yaml


MANIFEST_PATH = Path("adapters/semir-cloud-drive/manifest.yaml")


class SemirCloudDriveManifestTests(unittest.TestCase):
    def test_batch_image_download_declares_browser_workspace(self):
        manifest = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
        task = next(item for item in manifest["tasks"] if item["id"] == "batch_image_download")

        self.assertTrue(task["browser_workspace"])
        self.assertEqual(task["browser_concurrency"]["mode"], "read_safe")
        self.assertEqual(task["browser_concurrency"]["site_scope"], "semir-cloud-drive")
        self.assertFalse(task["browser_concurrency"]["requires_foreground"])

    def test_manifest_declares_tmall_material_new_624_task(self):
        manifest = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
        task = next(item for item in manifest["tasks"] if item["id"] == "tmall_material_new_624")
        params = {item["id"]: item for item in task["params"]}

        self.assertEqual(task["name"], "森马-天猫AI生图参考素材准备")
        self.assertEqual(task["script"], "tmall-material-match-buy.js")
        self.assertEqual(params["asset_rule"]["default"], "new_624")
        self.assertTrue(params["asset_rule"]["hidden"])
        self.assertEqual(params["skc_codes"]["type"], "textarea")
        self.assertTrue(params["skc_codes"]["required"])
        self.assertNotIn("input_file", params)
        self.assertNotIn("match_dimension", params)
        self.assertIn("26Q3/模特/服饰/AI", params["cloud_path"]["default"])
        self.assertEqual(params["package_name"]["default"], "天猫素材新624图片包")

    def test_batch_image_download_declares_agent_atoms_contract(self):
        from core.agent.capabilities.capability_atoms import task_to_capability_atom

        adapter = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
        task = next(item for item in adapter["tasks"] if item["id"] == "batch_image_download")
        atom = task_to_capability_atom(adapter, task)

        self.assertIn("semir-cloud-drive", atom["platform_atoms"])
        self.assertIn("download", atom["action_atoms"])
        self.assertIn("item_code", atom["object_atoms"])
        self.assertIn("image_folder", atom["object_atoms"])
        self.assertIn("spreadsheet", [item["type"] for item in atom["output_atoms"]])
        self.assertIn("file_folder", [item["type"] for item in atom["output_atoms"]])
        self.assertTrue(any(item["id"] == "cloud_path" and item["required"] for item in atom["input_atoms"]))
        self.assertTrue(any(item["id"] == "item_codes" and item["required"] for item in atom["input_atoms"]))

if __name__ == "__main__":
    unittest.main()
