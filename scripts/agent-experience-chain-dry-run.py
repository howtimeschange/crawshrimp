#!/usr/bin/env python3
"""Dry-run the product UX chain for script, observe/author, and analysis flows.

This is intentionally not a direct business-script invocation. It exercises the
Agent Gateway surfaces the desktop worker uses: scripts.search/inspect/run,
prepared approval, Browser Workspace request events, result-file attachment DTOs,
observe/author review handoff, and data tools reading an output_ref.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.agent.capabilities import scripts as scripts_module
from core.agent.event_dto import public_agent_event
from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.agent.tool_harness import build_explore_author_skill, public_tool_definitions
from core.agent.trust import default_trust_profile


DEFAULT_REPORT = ROOT / "docs/superpowers/verification/2026-07-14-agent-experience-chain-dry-run-report.json"
FORBIDDEN_PUBLIC_TEXT = ("9222", "ws://", "/Users/", "C:\\Users", "手动 open Chrome", "真实 Chrome")


class FakeRuntimeBridge:
    def __init__(self, task_run_id: int = 8801):
        self.task_run_id = task_run_id
        self.prepared: list[dict] = []
        self.dispatched: list[str] = []
        self._seq = 0

    async def prepare_run(self, adapter_id, task_id, params, task_execution_fingerprint):
        self._seq += 1
        prepared_id = f"ux-dry-prepared-{self._seq}"
        payload = {
            "prepared_id": prepared_id,
            "adapter_id": adapter_id,
            "task_id": task_id,
            "params": params,
            "task_execution_fingerprint": task_execution_fingerprint,
            "task_run_id": self.task_run_id,
            "run_uid": f"ux-dry-run-{self._seq}",
            "browser_binding_id": f"ux-browser-binding-{self._seq}",
            "adapter_label": adapter_id,
            "task_label": task_id,
        }
        self.prepared.append(payload)
        return payload

    async def capture_approval_evidence(self, prepared_id):
        return {
            "evidence_hash": f"sha256:evidence-{prepared_id}",
            "artifact_hash": f"sha256:evidence-{prepared_id}",
            "url": "https://semir.example.test/cloud-drive",
            "captured_at": "2026-07-14T00:00:00+00:00",
        }

    async def dispatch_prepared_run(self, prepared_id):
        self.dispatched.append(prepared_id)
        return {
            "run_id": f"instance::{prepared_id}",
            "run_uid": f"uid-{prepared_id}",
            "task_run_id": self.task_run_id,
            "browser_binding_id": "ux-browser-binding-dispatched",
            "status": "completed",
            "terminal": True,
            "success": True,
        }

    async def wait_run_terminal(self, runtime_handle, timeout=None):
        return {
            "run_id": (runtime_handle or {}).get("run_id") or "run",
            "run_uid": (runtime_handle or {}).get("run_uid") or "",
            "task_run_id": (runtime_handle or {}).get("task_run_id") or self.task_run_id,
            "status": "completed",
            "terminal": True,
            "success": True,
        }

    async def cancel_prepared_run(self, prepared_id, status="cancelled", error=""):
        return {"ok": True}


def _read_table(path: str, sheet_name=None, header_row: int = 1) -> dict:
    del sheet_name, header_row
    target = Path(path)
    if target.suffix.lower() != ".csv":
        return {"error": f"unsupported test table: {target.suffix}"}
    with target.open("r", encoding="utf-8", newline="") as handle:
        rows = [dict(row) for row in csv.DictReader(handle)]
    return {"rows": rows}


def _is_allowed_output(root: Path, candidate: str) -> bool:
    try:
        return Path(candidate).resolve().is_relative_to(root.resolve())
    except Exception:
        return False


async def _wait_for_pending_approval(store: AgentStore, turn_id: str) -> dict:
    for _ in range(120):
        approvals = [item for item in store.list_approvals_for_turn(turn_id) if item["state"] == "pending"]
        if approvals:
            return approvals[-1]
        await asyncio.sleep(0.01)
    raise TimeoutError("timed out waiting for pending approval")


def _event_type(event: dict) -> str:
    return str(event.get("type") or event.get("event_type") or "")


def _public_json(events: list[dict]) -> str:
    return json.dumps([public_agent_event(event) for event in events], ensure_ascii=False, sort_keys=True)


def _contains_forbidden_public_text(events: list[dict]) -> bool:
    public = _public_json(events)
    return any(item in public for item in FORBIDDEN_PUBLIC_TEXT)


def _seed_explore_prerequisites(store: AgentStore, candidate_turn: dict, suffix: str) -> None:
    turn_id = candidate_turn["turn_id"]
    store.append_event_once(
        turn_id,
        "explore_binding_acquired",
        {"browser_binding_id": f"ux-binding-{suffix}", "run_uid": f"explore:{turn_id}", "state": "active"},
        f"explore-binding-acquired:{turn_id}:{suffix}",
    )
    for index, tool_name in enumerate(("browser.observe", "knowledge.search"), start=1):
        tool_call_id = f"ux-{suffix}-{index}"
        args = {
            "browser_binding_id": f"ux-binding-{suffix}",
            "run_uid": f"explore:{turn_id}",
        } if tool_name == "browser.observe" else {}
        store.begin_tool_call(turn_id, tool_call_id, tool_name, args, f"idem-{tool_call_id}")
        store.complete_tool_call(tool_call_id, {"ok": True})


def _author_adapter_files(adapter_id: str) -> dict[str, str]:
    return {
        "manifest.yaml": "\n".join([
            f"id: {adapter_id}",
            "name: Dry Run Agent",
            "version: 1.0.0",
            "entry_url: https://example.test/app",
            "tasks:",
            "  - id: export",
            "    name: Export",
            "    script: scripts/export.js",
            "    trigger:",
            "      type: manual",
        ]),
        "scripts/export.js": ";(async () => ({ success: true, data: [], meta: { has_more: false } }))()",
    }


async def run_existing_script_flow(service: AgentService, store: AgentStore, output_file: Path) -> dict:
    session = service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
    turn = service.create_turn(
        session["session_id"],
        "用森马云盘下载款号 208326102205 的模拍原图和平拍原图",
        "auto",
        session["model_ref"],
    )
    bridge = service.runtime_bridge

    search = await service.execute_tool(
        turn["turn_id"],
        "ux-search-semir",
        "scripts_search",
        {"query": "森马云盘 款号 208326102205 下载 模拍 平拍 原图", "limit": 10},
        "ux-search-semir",
    )
    search_output = search.get("output") or {}
    hits = search_output.get("top_hits") or search_output.get("results") or []
    matched = any(
        item.get("adapter_id") == "semir-cloud-drive" and item.get("task_id") == "batch_image_download"
        for item in hits
    )

    inspected = await service.execute_tool(
        turn["turn_id"],
        "ux-inspect-semir",
        "scripts_inspect",
        {
            "search_token": search_output.get("search_token"),
            "adapter_id": "semir-cloud-drive",
            "task_id": "batch_image_download",
        },
        "ux-inspect-semir",
    )
    inspect_output = inspected.get("output") or {}
    params = {
        "mode": "current",
        "cloud_path": "Bala product new arrival",
        "item_codes": "208326102205",
        "spu_match_mode": "color_skc_all",
        "duplicate_mode": "first_per_stem",
        "package_layout": "by_code",
    }

    pending = asyncio.create_task(
        service.execute_tool(
            turn["turn_id"],
            "ux-run-semir",
            "scripts_run",
            {"capability_ref": inspect_output.get("capability_ref"), "params": params},
            "ux-run-semir",
        )
    )
    approval = await _wait_for_pending_approval(store, turn["turn_id"])
    early_events = store.list_events(turn["turn_id"], 0)
    browser_events = [event for event in early_events if _event_type(event) == "browser_workspace_request"]
    binding_ids = [
        str((event.get("payload") or {}).get("browser_binding_id") or "")
        for event in browser_events
        if (event.get("payload") or {}).get("browser_binding_id")
    ]

    with patch(
        "core.data_sink.get_run",
        return_value={
            "id": 8801,
            "adapter_id": "semir-cloud-drive",
            "task_id": "batch_image_download",
            "run_uid": "ux-dry-run-1",
            "output_files": json.dumps([str(output_file.resolve())]),
        },
    ):
        await service.decide_approval(approval["approval_id"], "allow_once")
        result = await asyncio.wait_for(pending, timeout=5)

    events = store.list_events(turn["turn_id"], 0)
    result_events = [event for event in events if _event_type(event) == "result_files"]
    public_result_payloads = [public_agent_event(event)["payload"] for event in result_events]
    result_files = ((result.get("output") or {}).get("result_files") or [])
    output_ref = str((result_files[0] if result_files else {}).get("output_ref") or "")
    public_result_json = json.dumps(public_result_payloads, ensure_ascii=False, sort_keys=True)

    checks = {
        "search_found_semir_download": matched,
        "inspect_returned_capability_ref": bool(inspect_output.get("capability_ref")),
        "runtime_prepare_called": bool(getattr(bridge, "prepared", [])),
        "approval_required_before_dispatch": bool(approval.get("approval_id")),
        "browser_workspace_request_emitted": bool(browser_events),
        "browser_binding_id_visible": bool(binding_ids),
        "dispatch_after_approval": bool(getattr(bridge, "dispatched", [])),
        "run_terminal_success": bool((result.get("output") or {}).get("success")),
        "result_files_event_emitted": bool(result_events),
        "chat_attachment_has_output_ref": output_ref.startswith("outref-"),
        "analysis_context_emitted": bool(public_result_payloads and public_result_payloads[0].get("analysis_context")),
        "public_payload_has_no_path_or_external_browser": not _contains_forbidden_public_text(events)
        and "path" not in public_result_json,
    }
    return {
        "scenario": "existing_script_execution",
        "status": "passed" if all(checks.values()) else "failed",
        "checks": checks,
        "public_artifact": {
            "filename": (result_files[0] if result_files else {}).get("filename", ""),
            "output_ref": output_ref,
            "browser_binding_ids": binding_ids,
        },
        "_session_id": session["session_id"],
    }


async def run_no_match_observe_author_flow(service: AgentService, store: AgentStore) -> dict:
    session = service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
    trust_profile = default_trust_profile("developer_workspace", service.data_root)
    store.upsert_trust_profile(session["session_id"], trust_profile)

    turn = service.create_turn(session["session_id"], "探查一个当前没有脚本的新站点自动化任务", "auto", session["model_ref"])
    _seed_explore_prerequisites(store, turn, "one-off")
    with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[]):
        search = await service.execute_tool(
            turn["turn_id"],
            "ux-search-no-match",
            "scripts_search",
            {"query": "一个仓库里完全没有的新站点自动化任务", "limit": 5},
            "ux-search-no-match",
        )
    review = store.get_explore_review_for_turn(turn["turn_id"])
    explore_events = [event for event in store.list_events(turn["turn_id"]) if _event_type(event).startswith("explore_")]
    one_off = service.choose_explore_review(
        turn["turn_id"],
        session["session_id"],
        review["review_id"],
        "one_off",
    ) if review else {}

    skill_text = build_explore_author_skill()
    tool_names = {
        tool["name"]
        for tool in public_tool_definitions("auto", development_zone=True, trust_profile=trust_profile)
    }
    public_text = _public_json(explore_events)
    result_count = (search.get("output") or {}).get("result_count")
    explore_event_types = [_event_type(event) for event in explore_events]
    checks = {
        "no_match_search_result": int(result_count if result_count is not None else -1) == 0,
        "explore_review_created": bool(review and review.get("state") == "exploring"),
        "review_events_visible": "explore_binding_acquired" in explore_event_types
        and explore_event_types[-3:] == ["explore_started", "explore_findings", "explore_choice_required"],
        "one_off_choice_completes_without_install": one_off.get("state") == "one_off_completed",
        "author_tools_available": {"author_draft_adapter", "author_validate_adapter", "author_install_adapter"}.issubset(tool_names),
        "packaged_crawshrimp_skills_available": (
            "crawshrimp-probe-skill" in skill_text
            or "web-automation-skill" in skill_text
            or "crawshrimp-adapter-skill" in skill_text
        ),
        "explore_public_payload_redacted": not any(item in public_text for item in ("ws://", "/Users/", "C:\\Users")),
    }
    return {
        "scenario": "no_match_observe_author",
        "status": "passed" if all(checks.values()) else "failed",
        "checks": checks,
        "choices": {
            "one_off_state": one_off.get("state", ""),
        },
    }


async def run_solidify_cancel_before_install_flow(service: AgentService, store: AgentStore) -> dict:
    adapter_id = "dry-run-solidified-agent"
    session = service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
    store.upsert_trust_profile(
        session["session_id"], default_trust_profile("developer_workspace", service.data_root)
    )
    turn = service.create_turn(
        session["session_id"], "把新站点探查结果固化成抓虾脚本", "auto", session["model_ref"]
    )
    _seed_explore_prerequisites(store, turn, "solidify-cancel")
    with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[]):
        await service.execute_tool(
            turn["turn_id"],
            "ux-search-solidify-cancel",
            "scripts_search",
            {"query": "另一个仓库里完全没有的新站点自动化任务", "limit": 5},
            "ux-search-solidify-cancel",
        )
    review = store.get_explore_review_for_turn(turn["turn_id"])
    solidify = service.choose_explore_review(
        turn["turn_id"], session["session_id"], review["review_id"], "solidify"
    )
    drafted = await service.execute_tool(
        turn["turn_id"],
        "ux-author-draft-solidify-cancel",
        "author_draft_adapter",
        {"files": _author_adapter_files(adapter_id)},
        "ux-author-draft-solidify-cancel",
    )
    artifact_ref = str((drafted.get("output") or {}).get("artifact_ref") or "")
    validated = await service.execute_tool(
        turn["turn_id"],
        "ux-author-validate-solidify-cancel",
        "author_validate_adapter",
        {"artifact_ref": artifact_ref},
        "ux-author-validate-solidify-cancel",
    )
    install_task = asyncio.create_task(service.execute_tool(
        turn["turn_id"],
        "ux-author-install-solidify-cancel",
        "author_install_adapter",
        {"artifact_ref": artifact_ref},
        "ux-author-install-solidify-cancel",
    ))
    approval = await _wait_for_pending_approval(store, turn["turn_id"])
    pending_before_cancel = approval["state"] == "pending" and not install_task.done()
    cancelled = await service.cancel_turn(turn["turn_id"])
    install_error = ""
    try:
        await asyncio.wait_for(install_task, timeout=2)
    except RuntimeError as exc:
        install_error = str(exc)
    approval_after = store.get_approval(approval["approval_id"])
    installed_dir = Path(service.data_root) / "adapters" / adapter_id
    events = store.list_events(turn["turn_id"])
    checks = {
        "solidify_routes_to_author_draft": solidify.get("next_tool") == "author.draft_adapter",
        "draft_completed": drafted.get("status") == "completed" and bool(artifact_ref),
        "validation_completed_and_valid": validated.get("status") == "completed"
        and (validated.get("output") or {}).get("valid") is True,
        "install_waited_for_approval": pending_before_cancel,
        "cancellation_terminalized_turn": cancelled.get("status") == "cancelled",
        "pending_approval_cancelled": approval_after.get("state") == "cancelled",
        "install_waiter_received_cancel_reason": "user_cancelled" in install_error,
        "adapter_was_not_installed": not installed_dir.exists(),
        "no_install_provenance_before_approval": store.get_author_install_provenance(artifact_ref) is None,
        "no_installed_progress_event": not any(_event_type(event) == "explore_installed" for event in events),
    }
    return {
        "scenario": "solidify_cancel_before_install",
        "status": "passed" if all(checks.values()) else "failed",
        "checks": checks,
        "approval_id": approval["approval_id"],
        "artifact_ref_present": bool(artifact_ref),
    }


async def run_data_analysis_flow(service: AgentService, output_ref: str, session_id: str) -> dict:
    turn = service.create_turn(session_id, "分析此结果", "auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))

    summary = await service.execute_tool(
        turn["turn_id"],
        "ux-data-summary",
        "data_summarize_output",
        {"output_ref": output_ref},
        "ux-data-summary",
    )
    preview = await service.execute_tool(
        turn["turn_id"],
        "ux-data-preview",
        "data_preview_table",
        {"output_ref": output_ref, "max_rows": 20},
        "ux-data-preview",
    )
    summary_output = summary.get("output") or {}
    preview_output = preview.get("output") or {}
    report_text = (
        f"Result {output_ref} has {summary_output.get('row_count', 0)} rows "
        f"and fields: {', '.join(summary_output.get('fields') or [])}."
    )
    checks = {
        "summary_tool_reads_output_ref": int(summary_output.get("row_count") or 0) >= 1,
        "summary_has_fields": bool(summary_output.get("fields")),
        "analysis_report_text_generated": "fields:" in report_text and output_ref in report_text,
        "preview_gate_is_explicit": preview_output.get("requires_approval") is True,
        "raw_path_rejected_from_report": "/Users/" not in report_text and "C:\\Users" not in report_text,
    }
    return {
        "scenario": "data_analysis_from_result",
        "status": "passed" if all(checks.values()) else "failed",
        "checks": checks,
        "summary": summary_output,
        "preview_policy": preview_output,
        "analysis_text_sample": report_text,
    }


async def run_all() -> dict:
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        output_root = root / "outputs"
        output_root.mkdir()
        output_file = output_root / "semir-download-result.csv"
        output_file.write_text(
            "item_code,asset_type,status\n"
            "208326102205,model_original,downloaded\n"
            "208326102205,flat_original,downloaded\n",
            encoding="utf-8",
        )
        store = AgentStore(root / "agent-runtime.db")
        bridge = FakeRuntimeBridge()
        service = AgentService(
            store,
            data_root=root,
            runtime_bridge=bridge,
            table_reader=_read_table,
            output_path_checker=lambda candidate: _is_allowed_output(output_root, candidate),
            development_zone=True,
        )
        service.script_execution_snapshot_provider = (
            lambda adapter, task: scripts_module.build_task_execution_snapshot(adapter, task)
        )
        try:
            existing = await run_existing_script_flow(service, store, output_file)
            output_ref = existing.get("public_artifact", {}).get("output_ref", "")
            session_id = existing.pop("_session_id", "")
            no_match = await run_no_match_observe_author_flow(service, store)
            solidify_cancel = await run_solidify_cancel_before_install_flow(service, store)
            analysis = await run_data_analysis_flow(service, output_ref, session_id)
        finally:
            service.close()
            store.close()

    scenarios = [existing, no_match, solidify_cancel, analysis]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "execution_kind": "agent_gateway_fake_runtime_dry_run",
        "scope": [
            "existing script routes through scripts.search -> inspect -> scripts.run",
            "script execution emits built-in Browser Workspace binding and result-file attachment",
            "no-match flow enters observe/author review with packaged Crawshrimp skills",
            "solidify drafts and validates an adapter, then cancellation stops pending installation",
            "data tools consume the result output_ref for analysis context",
        ],
        "status": "passed" if all(item["status"] == "passed" for item in scenarios) else "failed",
        "scenarios": scenarios,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write-report", default=str(DEFAULT_REPORT), help="Path for the JSON report.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    report = asyncio.run(run_all())
    report_path = Path(args.write_report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "report": str(report_path), "scenarios": len(report["scenarios"])}, ensure_ascii=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
