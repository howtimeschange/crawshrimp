import json
import os
import tempfile
import unittest
from pathlib import Path

from core.agent.attachments import AttachmentService, AttachmentValidationError
from core.agent.models import ModelRef
from core.agent.store import AgentStore


class AgentAttachmentTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.sources = self.root / "sources"
        self.sources.mkdir()
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.service = AttachmentService(self.store, self.root)
        self.session = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.store.create_turn(self.session["session_id"], "inspect files", "auto", self.session["model_ref"])

    def tearDown(self):
        self.temp_dir.cleanup()

    def write_file(self, name: str, data: bytes) -> Path:
        path = self.sources / name
        path.write_bytes(data)
        return path

    def test_stages_allowed_types_with_sanitized_renderer_safe_dtos_and_hashes(self):
        samples = [
            ("../bad name.png", b"\x89PNG\r\n\x1a\n" + b"a" * 32, "image/png"),
            ("photo.jpeg", b"\xff\xd8\xff\xe0" + b"JFIF\x00" + b"a" * 32, "image/jpeg"),
            ("asset.webp", b"RIFF\x1c\x00\x00\x00WEBPVP8 " + b"a" * 16, "image/webp"),
            ("doc.pdf", b"%PDF-1.7\n1 0 obj\n", "application/pdf"),
            ("notes.md", b"# hello\nplain text\n", "text/markdown"),
            ("table.csv", b"sku,qty\nA,1\n", "text/csv"),
            ("book.xlsx", b"PK\x03\x04" + b"a" * 64, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ]
        paths = [self.write_file(Path(name).name, body) for name, body, _media_type in samples]

        staged = self.service.stage_paths(self.session["session_id"], paths)

        self.assertEqual(len(staged), len(samples))
        serialized = json.dumps(staged, ensure_ascii=False)
        self.assertNotIn(str(self.sources), serialized)
        self.assertNotIn("relative_path", serialized)
        for item, (_name, _body, media_type) in zip(staged, samples):
            self.assertRegex(item["attachment_id"], r"^att_[A-Za-z0-9_-]{20,}$")
            self.assertEqual(item["session_id"], self.session["session_id"])
            self.assertEqual(item["media_type"], media_type)
            self.assertEqual(item["state"], "staged")
            self.assertNotIn("/", item["sanitized_name"])
            self.assertNotIn("\\", item["sanitized_name"])
            self.assertEqual(len(item["sha256"]), 64)

    def test_rejects_disguised_executable_folder_symlink_oversize_and_count(self):
        bad_png = self.write_file("fake.png", b"MZ\x90\x00evil")
        script = self.write_file("run.sh", b"#!/bin/sh\nexit 0\n")
        folder = self.sources / "folder.pdf"
        folder.mkdir()
        link = self.sources / "linked.txt"
        try:
            link.symlink_to(self.write_file("real.txt", b"hello"))
        except (OSError, NotImplementedError):
            link = None
        oversize = self.write_file("huge.txt", b"")
        with oversize.open("wb") as handle:
            handle.truncate(20 * 1024 * 1024 + 1)

        for path in [bad_png, script, folder, oversize, *( [link] if link else [] )]:
            with self.subTest(path=path):
                with self.assertRaises(AttachmentValidationError):
                    self.service.stage_paths(self.session["session_id"], [path])

        eleven = [self.write_file(f"ok-{idx}.txt", b"ok") for idx in range(11)]
        with self.assertRaises(AttachmentValidationError):
            self.service.stage_paths(self.session["session_id"], eleven)

    def test_persists_restart_binds_to_turn_once_and_rejects_cross_session(self):
        staged = self.service.stage_paths(self.session["session_id"], [self.write_file("safe.txt", b"hello")])
        attachment_id = staged[0]["attachment_id"]
        self.store.close()

        reopened = AgentStore(self.root / "agent-runtime.db")
        service = AttachmentService(reopened, self.root)
        self.assertEqual(service.list_session_attachments(self.session["session_id"])[0]["attachment_id"], attachment_id)

        refs = service.bind_turn_attachments(
            self.session["session_id"],
            self.turn["turn_id"],
            [attachment_id],
            worker_token_ref="worker-token-ref",
        )
        self.assertEqual(refs[0]["attachment_id"], attachment_id)
        self.assertEqual(refs[0]["turn_id"], self.turn["turn_id"])
        self.assertNotIn("path", json.dumps(refs[0], ensure_ascii=False).lower())

        second_turn = reopened.create_turn(self.session["session_id"], "reuse", "auto", self.session["model_ref"])
        with self.assertRaises(AttachmentValidationError):
            service.bind_turn_attachments(self.session["session_id"], second_turn["turn_id"], [attachment_id])

        other_session = reopened.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        with self.assertRaises(AttachmentValidationError):
            service.bind_turn_attachments(other_session["session_id"], second_turn["turn_id"], [attachment_id])

    def test_worker_read_requires_turn_token_and_only_extracts_bounded_supported_content(self):
        staged = self.service.stage_paths(self.session["session_id"], [self.write_file("safe.txt", b"hello worker")])
        attachment_id = staged[0]["attachment_id"]
        token = "worker-test-token"
        self.store.save_worker_token(token, self.session["session_id"], self.turn["turn_id"], "worker-1")
        self.service.bind_turn_attachments(
            self.session["session_id"],
            self.turn["turn_id"],
            [attachment_id],
            worker_token_ref="worker-token-ref",
        )

        inspected = self.service.inspect_for_worker(attachment_id, self.turn["turn_id"], token, max_bytes=64)

        self.assertEqual(inspected["attachment_id"], attachment_id)
        self.assertEqual(inspected["content"]["kind"], "text")
        self.assertEqual(inspected["content"]["text"], "hello worker")
        self.assertNotIn(str(self.sources), json.dumps(inspected, ensure_ascii=False))

        other_turn = self.store.create_turn(self.session["session_id"], "other", "auto", self.session["model_ref"])
        with self.assertRaises(PermissionError):
            self.service.inspect_for_worker(attachment_id, other_turn["turn_id"], token, max_bytes=64)

    def test_terminal_cleanup_removes_unbound_staging_but_keeps_bound_files_until_turn_terminal(self):
        unbound = self.service.stage_paths(self.session["session_id"], [self.write_file("unbound.txt", b"unused")])[0]
        bound = self.service.stage_paths(self.session["session_id"], [self.write_file("bound.txt", b"used")])[0]
        self.service.bind_turn_attachments(self.session["session_id"], self.turn["turn_id"], [bound["attachment_id"]])

        removed = self.service.cleanup_session_staging(self.session["session_id"], keep_turn_ids=[self.turn["turn_id"]])

        self.assertIn(unbound["attachment_id"], removed["removed"])
        self.assertNotIn(bound["attachment_id"], removed["removed"])
        self.assertEqual(self.service.get_attachment(bound["attachment_id"])["state"], "bound")

        terminal = self.service.cleanup_terminal_turn(self.turn["turn_id"])
        self.assertIn(bound["attachment_id"], terminal["removed"])
        self.assertEqual(self.service.get_attachment(bound["attachment_id"])["state"], "deleted")

