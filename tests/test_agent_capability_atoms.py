import unittest

from core import adapter_loader
from core.agent.capabilities.capability_atoms import catalog_capability_atoms, task_to_capability_atom


def get_value(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def find_task(adapter_id: str, task_id: str):
    for adapter in adapter_loader.scan_all() or []:
        if str(get_value(adapter, "id") or "") != adapter_id:
            continue
        for task in get_value(adapter, "tasks", []) or []:
            if str(get_value(task, "id") or "") == task_id:
                return adapter, task
    raise AssertionError(f"missing task {adapter_id}/{task_id}")


class CapabilityAtomTests(unittest.TestCase):
    def test_semir_download_atom_has_platform_actions_objects_and_inputs(self):
        adapter, task = find_task("semir-cloud-drive", "batch_image_download")
        atom = task_to_capability_atom(adapter, task)

        self.assertEqual(atom["capability_id"], "script:semir-cloud-drive/batch_image_download")
        self.assertIn("semir-cloud-drive", atom["platform_atoms"])
        self.assertIn("search", atom["action_atoms"])
        self.assertIn("download", atom["action_atoms"])
        self.assertIn("item_code", atom["object_atoms"])
        self.assertIn("image_folder", atom["object_atoms"])
        required = {item["id"] for item in atom["input_atoms"] if item["required"]}
        self.assertIn("cloud_path", required)
        self.assertIn("item_codes", required)
        self.assertIn("file_folder", [item["type"] for item in atom["output_atoms"]])
        self.assertTrue(atom["catalog_revision"])
        self.assertTrue(atom["examples"])
        self.assertIn("208326102205", " ".join(atom["examples"]))

    def test_temu_goods_atom_has_export_spreadsheet_shape(self):
        atoms = catalog_capability_atoms()
        temu_atoms = [item for item in atoms if item["adapter_id"] == "temu" and item["task_id"] == "goods_data"]
        self.assertEqual(len(temu_atoms), 1)
        atom = temu_atoms[0]
        self.assertIn("temu", atom["platform_atoms"])
        self.assertIn("export", atom["action_atoms"])
        self.assertIn("spreadsheet", [item["type"] for item in atom["output_atoms"]])

    def test_mop_cloud_folder_does_not_claim_semir_cloud_drive_platform(self):
        adapter, task = find_task("mop-ops-assistant", "cloud_folder_download")
        atom = task_to_capability_atom(adapter, task)

        self.assertIn("mop-ops-assistant", atom["platform_atoms"])
        self.assertNotIn("semir-cloud-drive", atom["platform_atoms"])
        self.assertNotIn("森马云盘", atom["platform_atoms"])

    def test_atom_uses_profile_actions_outputs_and_examples(self):
        adapter, task = find_task("semir-cloud-drive", "batch_image_download")
        profile = {
            "capability_id": "script:semir-cloud-drive/batch_image_download",
            "platform_aliases": ["semir-cloud-drive", "森马云盘"],
            "supported_actions": ["search", "download"],
            "supported_entities": ["item_code", "image_folder"],
            "required_inputs": [{"id": "item_codes", "type": "textarea", "required": True}],
            "optional_inputs": [{"id": "mode", "type": "radio", "required": False, "default": "current"}],
            "outputs": [{"type": "file_folder", "delivery": ["chat_attachment"]}],
            "preconditions": ["logged_in_browser_session"],
            "side_effects": ["read_remote", "download_local"],
            "risk": "L2",
            "examples": ["下载款号 208326102205 的模拍原图和平拍原图"],
        }

        atom = task_to_capability_atom(adapter, task, profile=profile)

        self.assertIn("download", atom["action_atoms"])
        self.assertIn("item_code", atom["object_atoms"])
        self.assertIn("item_codes", [item["id"] for item in atom["input_atoms"]])
        self.assertIn("file_folder", [item["type"] for item in atom["output_atoms"]])
        self.assertIn("208326102205", " ".join(atom["examples"]))

    def test_catalog_atoms_cover_every_installed_task(self):
        atoms = catalog_capability_atoms()
        self.assertGreaterEqual(len(atoms), 60)
        for atom in atoms:
            self.assertTrue(atom["capability_id"].startswith("script:"))
            self.assertTrue(atom["platform_atoms"], atom["capability_id"])
            self.assertTrue(atom["action_atoms"], atom["capability_id"])
            self.assertIn(atom["risk"], {"L0", "L1", "L2", "L3"})


if __name__ == "__main__":
    unittest.main()
