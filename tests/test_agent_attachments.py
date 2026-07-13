import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from core.agent.attachments import AttachmentService, AttachmentValidationError, MAX_ATTACHMENT_BYTES
from core.agent.models import ModelRef
from core.agent.service import AgentService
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

    def write_pdf_fixture(self, name: str, text: str) -> Path:
        path = self.sources / name
        code = """
import sys
import fitz

pdf_path = sys.argv[1]
text = sys.argv[2]
doc = fitz.open()
page = doc.new_page()
page.insert_text((72, 72), text)
doc.save(pdf_path)
doc.close()
"""
        result = subprocess.run(
            [
                sys.executable,
                "-W",
                "ignore:.*builtin type.*has no __module__ attribute.*:DeprecationWarning",
                "-c",
                code,
                str(path),
                text,
            ],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if result.returncode != 0:
            self.fail(result.stderr)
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

    def test_terminal_cleanup_does_not_delete_other_same_session_attachment_files(self):
        turn_b = self.store.create_turn(self.session["session_id"], "other", "auto", self.session["model_ref"])
        first = self.service.stage_paths(self.session["session_id"], [self.write_file("first.txt", b"first")])[0]
        second = self.service.stage_paths(self.session["session_id"], [self.write_file("second.txt", b"second")])[0]
        self.service.bind_turn_attachments(self.session["session_id"], self.turn["turn_id"], [first["attachment_id"]])
        self.service.bind_turn_attachments(self.session["session_id"], turn_b["turn_id"], [second["attachment_id"]])
        second_record = self.store.get_attachment(second["attachment_id"])
        second_path = self.service._resolve_relative(second_record["relative_path"])

        self.service.cleanup_terminal_turn(self.turn["turn_id"])

        self.assertTrue(second_path.is_file())
        self.assertEqual(second_path.read_bytes(), b"second")
        self.assertEqual(self.store.get_attachment(second["attachment_id"])["state"], "bound")

    def test_delete_staged_attachment_removes_file_and_is_idempotent_for_same_session(self):
        staged = self.service.stage_paths(self.session["session_id"], [self.write_file("remove.txt", b"remove me")])[0]
        record = self.store.get_attachment(staged["attachment_id"])
        path = self.service._resolve_relative(record["relative_path"])
        self.assertTrue(path.is_file())

        first = self.service.delete_staged_attachment(self.session["session_id"], staged["attachment_id"])
        second = self.service.delete_staged_attachment(self.session["session_id"], staged["attachment_id"])

        self.assertEqual(first["state"], "deleted")
        self.assertEqual(second["state"], "deleted")
        self.assertFalse(path.exists())
        self.assertEqual(self.store.get_attachment(staged["attachment_id"])["state"], "deleted")

    def test_delete_staged_attachment_rejects_cross_session_and_bound_attachments(self):
        other = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        staged = self.service.stage_paths(self.session["session_id"], [self.write_file("owned.txt", b"owned")])[0]
        owned_path = self.service._resolve_relative(self.store.get_attachment(staged["attachment_id"])["relative_path"])

        with self.assertRaises(AttachmentValidationError):
            self.service.delete_staged_attachment(other["session_id"], staged["attachment_id"])

        self.assertTrue(owned_path.is_file())
        self.service.bind_turn_attachments(self.session["session_id"], self.turn["turn_id"], [staged["attachment_id"]])
        with self.assertRaises(AttachmentValidationError):
            self.service.delete_staged_attachment(self.session["session_id"], staged["attachment_id"])

        self.assertTrue(owned_path.is_file())
        self.assertEqual(self.store.get_attachment(staged["attachment_id"])["state"], "bound")

    def test_delete_staged_attachment_rejects_bound_row_after_terminal_cleanup(self):
        staged = self.service.stage_paths(self.session["session_id"], [self.write_file("terminal-bound.txt", b"bound")])[0]
        attachment_id = staged["attachment_id"]
        self.service.bind_turn_attachments(self.session["session_id"], self.turn["turn_id"], [attachment_id])
        terminal = self.service.cleanup_terminal_turn(self.turn["turn_id"])
        self.assertIn(attachment_id, terminal["removed"])
        self.assertEqual(self.store.get_attachment(attachment_id)["state"], "deleted")

        with self.assertRaises(AttachmentValidationError):
            self.service.delete_staged_attachment(self.session["session_id"], attachment_id)

    def test_cleanup_old_staged_attachments_deletes_only_expired_staged_rows(self):
        old = self.service.stage_paths(self.session["session_id"], [self.write_file("old.txt", b"old")])[0]
        fresh = self.service.stage_paths(self.session["session_id"], [self.write_file("fresh.txt", b"fresh")])[0]
        bound = self.service.stage_paths(self.session["session_id"], [self.write_file("bound-gc.txt", b"bound")])[0]
        self.service.bind_turn_attachments(self.session["session_id"], self.turn["turn_id"], [bound["attachment_id"]])
        old_path = self.service._resolve_relative(self.store.get_attachment(old["attachment_id"])["relative_path"])
        fresh_path = self.service._resolve_relative(self.store.get_attachment(fresh["attachment_id"])["relative_path"])
        bound_path = self.service._resolve_relative(self.store.get_attachment(bound["attachment_id"])["relative_path"])
        with sqlite3.connect(self.root / "agent-runtime.db") as conn:
            conn.execute(
                "UPDATE agent_attachments SET created_at=?, updated_at=? WHERE attachment_id=?",
                ("2000-01-01T00:00:00+00:00", "2000-01-01T00:00:00+00:00", old["attachment_id"]),
            )
            conn.execute(
                "UPDATE agent_attachments SET created_at=?, updated_at=? WHERE attachment_id=?",
                ("2000-01-01T00:00:00+00:00", "2000-01-01T00:00:00+00:00", bound["attachment_id"]),
            )

        removed = self.service.cleanup_old_staged_attachments(ttl_seconds=60, limit=10)

        self.assertEqual(removed["removed"], [old["attachment_id"]])
        self.assertFalse(old_path.exists())
        self.assertTrue(fresh_path.is_file())
        self.assertTrue(bound_path.is_file())
        self.assertEqual(self.store.get_attachment(old["attachment_id"])["state"], "deleted")
        self.assertEqual(self.store.get_attachment(bound["attachment_id"])["state"], "bound")

    def test_batch_stage_rolls_back_all_rows_and_files_when_any_file_is_invalid(self):
        good = self.write_file("good.txt", b"good")
        bad = self.write_file("bad.png", b"not really png")

        with self.assertRaises(AttachmentValidationError):
            self.service.stage_paths(self.session["session_id"], [good, bad])

        self.assertEqual(self.store.list_session_attachments(self.session["session_id"]), [])
        staged_files = list((self.root / "agent-attachments").rglob("*"))
        self.assertFalse([path for path in staged_files if path.is_file()])

    def test_structured_stage_keeps_valid_files_and_rolls_back_only_failed_file(self):
        good = self.write_file("good.txt", b"good")
        bad = self.write_file("bad.png", b"not really png")
        image = self.write_file("preview.png", b"\x89PNG\r\n\x1a\n" + b"a" * 16)

        result = self.service.stage_paths_structured(self.session["session_id"], [good, bad, image])

        self.assertEqual([item["sanitized_name"] for item in result["attachments"]], ["good.txt", "preview.png"])
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["errors"][0]["name"], "bad.png")
        self.assertNotIn(str(self.sources), json.dumps(result, ensure_ascii=False))
        staged_records = self.store.list_session_attachments(self.session["session_id"])
        self.assertEqual(len(staged_records), 2)
        self.assertTrue(all(self.service._resolve_relative(record["relative_path"]).is_file() for record in staged_records))

    def test_batch_stage_rolls_back_copied_file_if_database_insert_fails(self):
        good = self.write_file("good.txt", b"good")

        with patch.object(self.store, "create_attachment", side_effect=RuntimeError("db down")):
            with self.assertRaises(RuntimeError):
                self.service.stage_paths(self.session["session_id"], [good])

        staged_files = list((self.root / "agent-attachments").rglob("*"))
        self.assertFalse([path for path in staged_files if path.is_file()])

    def test_copy_uses_actual_bytes_when_file_grows_after_validation(self):
        growing = self.write_file("growing.txt", b"a")
        original_validate = self.service._validate_source

        def validate_then_grow(path):
            item = original_validate(path)
            with Path(path).open("ab") as handle:
                handle.write(b"b" * 2047)
            return item

        with patch.object(self.service, "_validate_source", side_effect=validate_then_grow):
            staged = self.service.stage_paths(self.session["session_id"], [growing])[0]

        record = self.store.get_attachment(staged["attachment_id"])
        destination = self.service._resolve_relative(record["relative_path"])
        self.assertEqual(record["size"], 2048)
        self.assertEqual(destination.stat().st_size, 2048)
        self.assertEqual(staged["size"], 2048)

    def test_copy_rejects_growth_over_max_and_rolls_back_rows_and_files(self):
        growing = self.write_file("too-big.txt", b"a")
        original_validate = self.service._validate_source

        def validate_then_grow_past_limit(path):
            item = original_validate(path)
            with Path(path).open("ab") as handle:
                handle.truncate(MAX_ATTACHMENT_BYTES + 1)
            return item

        with patch.object(self.service, "_validate_source", side_effect=validate_then_grow_past_limit):
            with self.assertRaises(AttachmentValidationError):
                self.service.stage_paths(self.session["session_id"], [growing])

        self.assertEqual(self.store.list_session_attachments(self.session["session_id"]), [])
        staged_files = list((self.root / "agent-attachments").rglob("*"))
        self.assertFalse([path for path in staged_files if path.is_file()])

    def test_copy_revalidates_actual_magic_after_valid_png_is_replaced(self):
        swapped = self.write_file("swapped.png", b"\x89PNG\r\n\x1a\n" + b"a" * 16)
        original_validate = self.service._validate_source

        def validate_then_replace_with_executable(path):
            item = original_validate(path)
            Path(path).write_bytes(b"MZ\x90\x00not-a-png")
            return item

        with patch.object(self.service, "_validate_source", side_effect=validate_then_replace_with_executable):
            with self.assertRaises(AttachmentValidationError):
                self.service.stage_paths(self.session["session_id"], [swapped])

        self.assertEqual(self.store.list_session_attachments(self.session["session_id"]), [])
        staged_files = list((self.root / "agent-attachments").rglob("*"))
        self.assertFalse([path for path in staged_files if path.is_file()])

    def test_copy_revalidates_actual_text_after_valid_txt_becomes_binary(self):
        swapped = self.write_file("swapped.txt", b"plain text")
        original_validate = self.service._validate_source

        def validate_then_replace_with_binary(path):
            item = original_validate(path)
            Path(path).write_bytes(b"\x00\xff\x00binary")
            return item

        with patch.object(self.service, "_validate_source", side_effect=validate_then_replace_with_binary):
            with self.assertRaises(AttachmentValidationError):
                self.service.stage_paths(self.session["session_id"], [swapped])

        self.assertEqual(self.store.list_session_attachments(self.session["session_id"]), [])
        staged_files = list((self.root / "agent-attachments").rglob("*"))
        self.assertFalse([path for path in staged_files if path.is_file()])

    def test_copy_io_error_rolls_back_partial_temp_file(self):
        large = self.write_file("large.txt", b"a" * (2 * 1024 * 1024 + 1))
        real_read = os.read
        copy_reads = 0

        def flaky_read(fd, size):
            nonlocal copy_reads
            if size == 1024 * 1024:
                copy_reads += 1
                if copy_reads == 2:
                    raise OSError("copy failed")
            return real_read(fd, size)

        with patch("core.agent.attachments.os.read", side_effect=flaky_read):
            with self.assertRaises(OSError):
                self.service.stage_paths(self.session["session_id"], [large])

        self.assertEqual(self.store.list_session_attachments(self.session["session_id"]), [])
        staged_files = list((self.root / "agent-attachments").rglob("*"))
        self.assertFalse([path for path in staged_files if path.is_file()])

    def test_concurrent_create_turn_with_same_attachment_leaves_no_queued_unattached_turn(self):
        staged = self.service.stage_paths(self.session["session_id"], [self.write_file("race.txt", b"race")])[0]
        service = AgentService(self.store, data_root=self.root)
        barrier = threading.Barrier(2)
        original_validate = service.attachments.validate_for_new_turn
        results = []
        lock = threading.Lock()

        def delayed_validate(session_id, attachment_ids):
            original_validate(session_id, attachment_ids)
            barrier.wait(timeout=5)

        def create(index: int):
            try:
                turn = service.create_turn(
                    self.session["session_id"],
                    f"race {index}",
                    "auto",
                    self.session["model_ref"],
                    [staged["attachment_id"]],
                )
                outcome = ("ok", turn["turn_id"])
            except Exception as exc:
                outcome = ("error", type(exc).__name__)
            with lock:
                results.append(outcome)

        with patch.object(service.attachments, "validate_for_new_turn", side_effect=delayed_validate):
            threads = [threading.Thread(target=create, args=(idx,)) for idx in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)

        self.assertEqual([item[0] for item in results].count("ok"), 1)
        turns = self.store.list_active_turns()
        unattached_race_turns = [
            turn for turn in turns
            if str(turn["content"]).startswith("race") and not self.store.list_turn_attachments(turn["turn_id"])
        ]
        self.assertEqual(unattached_race_turns, [])

    def test_image_inspect_is_bounded_and_reports_truncation(self):
        png = self.write_file("image.png", b"\x89PNG\r\n\x1a\n" + b"a" * 2048)
        staged = self.service.stage_paths(self.session["session_id"], [png])[0]
        self.service.bind_turn_attachments(self.session["session_id"], self.turn["turn_id"], [staged["attachment_id"]])
        token = "worker-image-token"
        self.store.save_worker_token(token, self.session["session_id"], self.turn["turn_id"], "worker-1")

        inspected = self.service.inspect_for_worker(staged["attachment_id"], self.turn["turn_id"], token, max_bytes=1)

        self.assertEqual(inspected["content"]["kind"], "binary")
        self.assertEqual(inspected["content"]["data"], "iQ==")
        self.assertTrue(inspected["content"]["truncated"])

    def test_pdf_and_xlsx_inspect_return_controlled_bounded_content(self):
        from openpyxl import Workbook

        for module_name in list(sys.modules):
            if module_name == "fitz" or module_name == "pymupdf" or module_name.startswith("pymupdf."):
                sys.modules.pop(module_name, None)

        pdf_path = self.write_pdf_fixture("report.pdf", "PDF hello controlled extraction")

        xlsx_path = self.sources / "book.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "Data"
        ws["A1"] = "sku"
        ws["B1"] = "qty"
        ws["A2"] = "A100"
        ws["B2"] = 3
        ws["C2"] = "=1+1"
        wb.save(xlsx_path)

        staged = self.service.stage_paths(self.session["session_id"], [pdf_path, xlsx_path])
        self.service.bind_turn_attachments(self.session["session_id"], self.turn["turn_id"], [item["attachment_id"] for item in staged])
        token = "worker-doc-token"
        self.store.save_worker_token(token, self.session["session_id"], self.turn["turn_id"], "worker-1")

        pdf = self.service.inspect_for_worker(staged[0]["attachment_id"], self.turn["turn_id"], token, max_bytes=4096)
        sheet = self.service.inspect_for_worker(staged[1]["attachment_id"], self.turn["turn_id"], token, max_bytes=4096)

        self.assertEqual(pdf["content"]["kind"], "pdf_text")
        self.assertIn("PDF hello controlled extraction", pdf["content"]["text"])
        self.assertEqual(pdf["content"]["page_count"], 1)
        self.assertEqual(sheet["content"]["kind"], "spreadsheet_preview")
        self.assertEqual(sheet["content"]["sheets"][0]["name"], "Data")
        self.assertEqual(sheet["content"]["sheets"][0]["rows"][1][:3], ["A100", 3, None])
        imported_pdf_modules = [
            module_name for module_name in sys.modules
            if module_name == "fitz" or module_name == "pymupdf" or module_name.startswith("pymupdf.")
        ]
        self.assertEqual(imported_pdf_modules, [])

    def test_pdf_extract_accepts_known_swig_child_stderr(self):
        completed = subprocess.CompletedProcess(
            args=["python"],
            returncode=0,
            stdout=json.dumps({"kind": "pdf_text", "text": "child text", "page_count": 1, "truncated": False}),
            stderr=(
                "<frozen importlib._bootstrap>:488: DeprecationWarning: builtin type SwigPyPacked has no __module__ attribute\n"
                "sys:1: DeprecationWarning: builtin type swigvarlink has no __module__ attribute\n"
            ),
        )

        pdf_path = self.write_file("safe.pdf", b"%PDF-1.7\n")
        with patch("core.agent.attachments.subprocess.run", return_value=completed):
            extracted = self.service._extract_pdf_text(pdf_path, max_bytes=4096)

        self.assertEqual(extracted, {"kind": "pdf_text", "text": "child text", "page_count": 1, "truncated": False})

    def test_pdf_extract_fails_closed_for_child_process_errors(self):
        pdf_path = self.write_file("secret.pdf", b"%PDF-1.7\n")
        cases = [
            subprocess.TimeoutExpired(cmd=["python"], timeout=0.01),
            subprocess.CompletedProcess(args=["python"], returncode=2, stdout="", stderr=f"boom {self.sources / 'secret.pdf'}"),
            subprocess.CompletedProcess(args=["python"], returncode=0, stdout="{not-json", stderr=""),
            subprocess.CompletedProcess(args=["python"], returncode=0, stdout="x" * (1024 * 1024 + 1), stderr=""),
            subprocess.CompletedProcess(
                args=["python"],
                returncode=0,
                stdout=json.dumps({"kind": "pdf_text", "text": "child text", "page_count": 1, "truncated": False}),
                stderr="unexpected child stderr",
            ),
        ]

        for case in cases:
            with self.subTest(case=type(case).__name__ if isinstance(case, Exception) else case.stderr[:24]):
                if isinstance(case, Exception):
                    patcher = patch("core.agent.attachments.subprocess.run", side_effect=case)
                else:
                    patcher = patch("core.agent.attachments.subprocess.run", return_value=case)
                with patcher as run_mock:
                    extracted = self.service._extract_pdf_text(pdf_path, max_bytes=4096)

                serialized = json.dumps(extracted, ensure_ascii=False)
                self.assertTrue(run_mock.called)
                self.assertEqual(extracted["kind"], "pdf_text")
                self.assertEqual(extracted["text"], "")
                self.assertEqual(extracted["page_count"], 0)
                self.assertTrue(extracted["truncated"])
                self.assertIn("error", extracted)
                self.assertNotIn(str(self.sources), serialized)
                self.assertNotIn("unexpected child stderr", serialized)
                self.assertNotIn("boom", serialized)

    def test_xlsx_zip_bomb_is_rejected_during_controlled_extract(self):
        xlsx_path = self.sources / "bomb.xlsx"
        with zipfile.ZipFile(xlsx_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("xl/worksheets/sheet1.xml", "x" * (12 * 1024 * 1024))
        staged = self.service.stage_paths(self.session["session_id"], [xlsx_path])[0]
        self.service.bind_turn_attachments(self.session["session_id"], self.turn["turn_id"], [staged["attachment_id"]])
        token = "worker-bomb-token"
        self.store.save_worker_token(token, self.session["session_id"], self.turn["turn_id"], "worker-1")

        inspected = self.service.inspect_for_worker(staged["attachment_id"], self.turn["turn_id"], token, max_bytes=4096)

        self.assertEqual(inspected["content"]["kind"], "spreadsheet_preview")
        self.assertTrue(inspected["content"]["truncated"])
        self.assertIn("zip", inspected["content"]["reason"])

    def test_terminal_turn_rejects_new_worker_inspect_after_cleanup(self):
        staged = self.service.stage_paths(self.session["session_id"], [self.write_file("done.txt", b"done")])[0]
        self.service.bind_turn_attachments(self.session["session_id"], self.turn["turn_id"], [staged["attachment_id"]])
        token = "worker-terminal-token"
        self.store.save_worker_token(token, self.session["session_id"], self.turn["turn_id"], "worker-1")
        self.service.cleanup_terminal_turn(self.turn["turn_id"])

        with self.assertRaises(PermissionError):
            self.service.inspect_for_worker(staged["attachment_id"], self.turn["turn_id"], token, max_bytes=64)
