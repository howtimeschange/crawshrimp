import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.parse import urlparse

from openpyxl import Workbook

from core import adapter_loader, api_server, data_sink
from core.js_runner import JSResult, JSRunner


class PrecheckRunTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.adapters_root = Path(__file__).resolve().parents[1] / "adapters"
        self.calls = []
        self.phase_calls = []
        self.loader_id = "initial-document"
        self.session_cookie = "first-shop"
        self.cookies_by_host = None
        self.seller_ids_by_host = {}
        self.dasen_account = "simulated-dasen-account"
        self.cookie_hosts = []
        self.auth_enabled = False
        self.logged_in = True
        self.target = None
        self.runtime_patch("core.runtime_paths.data_root", return_value=self.root)
        self.runtime_patch("core.api_server._run_status", {})
        self.runtime_patch("core.api_server._run_logs", {})
        self.runtime_patch("core.api_server._run_controls", {})
        self.runtime_patch("core.api_server._task_locks", {})
        self.runtime_patch("core.api_server.runtime_install_guard", api_server.RuntimeInstallGuard())
        self.runtime_patch("core.api_server._require_enabled_adapter")
        self.runtime_patch("core.adapter_loader.scan_all")
        self.runtime_patch("core.adapter_loader.get_adapter", side_effect=self.load_manifest)
        self.runtime_patch("core.adapter_loader.resolve_adapter_file", side_effect=self.resolve_adapter_file)
        self.runtime_patch("core.api_server._bridge_get_tabs", AsyncMock(side_effect=self.get_tabs))
        self.runtime_patch("core.api_server._bridge_new_tab", AsyncMock(side_effect=self.new_tab))
        self.runtime_patch("core.api_server._bridge_get_tab", AsyncMock(side_effect=self.get_tab))
        self.runtime_patch("core.api_server.get_bridge")
        self.runtime_patch("core.js_runner.JSRunner", side_effect=self.fake_runner)
        data_sink.init_db()

    def runtime_patch(self, target, *args, **kwargs):
        patcher = patch(target, *args, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def load_manifest(self, adapter_id):
        manifest = adapter_loader._load_manifest(self.adapters_root / adapter_id)
        return manifest if self.auth_enabled else manifest.model_copy(update={"auth": None})

    def resolve_adapter_file(self, adapter_id, filename):
        return self.adapters_root / adapter_id / filename

    async def new_tab(self, url):
        self.target = {"id": "precheck-tab", "url": url, "type": "page"}
        return self.target

    async def get_tab(self, tab_id):
        return self.target if self.target and self.target["id"] == tab_id else None

    async def get_tabs(self):
        return [self.target] if self.target else []

    def fake_runner(self, _websocket, *, tab_id, tab_url, artifact_dir):
        case = self

        class Runner(JSRunner):
            evaluate = AsyncMock()
            evaluate.return_value.success = True
            evaluate.return_value.meta = {"logged_in": case.logged_in}
            evaluate.return_value.data = []

            async def _cdp_send(self, method, cdp_params):
                if method == "Network.getCookies":
                    urls = cdp_params["urls"]
                    case.cookie_hosts.extend(urlparse(url).hostname for url in urls)
                    cookies = []
                    for url in urls:
                        host = urlparse(url).hostname
                        if case.cookies_by_host is None:
                            name = "lzd_sid" if ".lazada." in host else "tracknick"
                            entries = [(name, case.session_cookie)]
                        else:
                            entries = case.cookies_by_host.get(host, [])
                        cookies.extend({"name": name, "domain": host, "value": value} for name, value in entries)
                    return {"result": {"cookies": cookies}}
                if method == "Runtime.evaluate":
                    host = urlparse(tab_url).hostname
                    account = case.dasen_account if "authStorage" in cdp_params["expression"] else case.seller_ids_by_host.get(host, "")
                    return {"result": {"result": {"value": account}}}
                assert method == "Page.getFrameTree"
                return {"result": {"frameTree": {"frame": {
                    "url": tab_url, "loaderId": case.loader_id,
                }}}}

            async def run_script_file(self, script, *, params, **kwargs):
                case.calls.append((script.name, tab_id, artifact_dir, dict(params)))
                return await super().run_script_file(script, params=params, **kwargs)

            async def _persist_run_params(self, *_args):
                pass

            async def _clear_run_params(self, *_args):
                pass

            async def _refresh_ws_url(self):
                pass

            async def evaluate_with_reconnect(self, expression, **kwargs):
                embedded = re.search(r"const __crawshrimpParamsPayload = (.+);", expression)
                params = json.loads(json.loads(embedded.group(1)))
                case.phase_calls.append((self.last_runtime_phase, params))
                if params["execute_mode"] != "plan" and self.last_runtime_phase == "main":
                    return JSResult(success=True, data=[], meta={
                        "action": "next_phase", "next_phase": "fixture_live_phase", "sleep_ms": 0,
                    })
                rows = [{"状态": "ready_for_live", "执行结果": "预检通过"}]
                if params["execute_mode"] == "plan" and ".lazada." in tab_url:
                    site_hosts = {"TH": "sellercenter.lazada.co.th", "SG": "sellercenter.lazada.sg", "MY": "sellercenter.lazada.com.my"}
                    rows = [
                        {**rows[0], "home_url": f"https://{site_hosts[row['站点']]}/"}
                        for row in params["input_file"]["rows"]
                    ]
                return JSResult(success=True, data=rows)

        return Runner("ws://example.invalid", tab_id=tab_id, tab_url=tab_url, artifact_dir=artifact_dir)

    def write_workbook(self, path, amount, sites=("TH",)):
        workbook = Workbook()
        vouchers = workbook.active
        vouchers.title = "Vouchers"
        voucher = {
            "唯一键": "REGULAR_TH_001", "站点": "TH", "优惠工具": "Regular Voucher",
            "促销名称": f"TH Regular Voucher {amount}%", "领取生效类型": "FIXED_TIME",
            "券生效开始时间": "2099-01-01 00:00:00", "券生效结束时间": "2099-01-02 23:59:00",
            "适用范围": "ENTIRE_SHOP", "折扣类型": "PERCENT_OFF", "折扣值": amount,
            "最低消费金额": 500, "最高优惠金额": 250, "每人限用次数": 1, "总发行量": 2,
        }
        vouchers.append(list(voucher))
        for site in sites:
            vouchers.append(list({**voucher, "站点": site, "唯一键": f"REGULAR_{site}_001"}.values()))
        tiers = workbook.create_sheet("FlexiTiers")
        tiers.append(["amount"])
        tiers.append([amount * 2])
        workbook.save(path)
        workbook.close()

    async def stage(self, uid, execute_mode, params, plan_run_id=None):
        response = await api_server.run_task_instance(uid, api_server.RunTaskRequest(
            precheck_stage="plan" if execute_mode == "plan" else "live",
            precheck_run_id=plan_run_id,
            params={**params, "execute_mode": execute_mode},
        ))
        job = api_server._run_controls[api_server._instance_jid(uid)]["task"]
        await job
        detail = api_server.get_task_instance_endpoint(uid)
        status = api_server.task_instance_run_status(uid)["live"]
        self.assertEqual(status["run_id"], response["run_id"])
        return status, detail

    async def test_direct_entry_rejects_a_staged_request_without_an_instance(self):
        request = api_server.RunTaskRequest(params={"execute_mode": "live"}, precheck_stage="live", precheck_run_id=1)
        with self.assertRaises(api_server.HTTPException) as caught:
            await api_server.run_task("lazada-plus-v1", "voucher_batch_create", request)
        self.assertEqual(caught.exception.status_code, 400)
        self.assertEqual(self.calls, [])

    async def test_all_seven_manifest_tasks_use_fresh_bound_runs_and_frozen_inputs(self):
        tested = []
        workbook = self.root / "input.xlsx"
        self.write_workbook(workbook, 20)
        for adapter_id in ["lazada-plus-v1", "mop-ops-assistant", "dasen-ops-assistant"]:
            for task in self.load_manifest(adapter_id).tasks:
                if task.execution_ui_mode != "precheck_before_live":
                    continue
                with self.subTest(task_id=task.id):
                    tested.append(task.id)
                    params = {"mode": "new", "title": "same target"}
                    has_workbook = any(param.id == "input_file" for param in task.params)
                    if has_workbook:
                        params["input_file"] = {"path": str(workbook)}
                    instance = data_sink.create_task_instance(adapter_id, task.id, task.name, params)
                    uid = instance["instance_uid"]
                    plan, detail = await self.stage(uid, "plan", params)
                    self.assertEqual(plan["status"], "done", plan.get("error"))
                    self.assertTrue(plan["precheck_complete"])
                    artifacts = [item for item in detail["artifacts"] if item["meta"]["run_id"] == plan["run_id"]]
                    self.assertEqual(len(artifacts), 1)
                    self.assertTrue(artifacts[0]["path"].endswith(".xlsx"))

                    mode = next(
                        option.value for param in task.params if param.id == "execute_mode"
                        for option in param.options if option.value != "plan"
                    )
                    live, _ = await self.stage(uid, mode, params, plan["run_id"])
                    self.assertEqual(live["status"], "done", live.get("error"))
                    self.assertNotEqual(live["run_id"], plan["run_id"])
                    plan_call, live_call = self.calls[-2:]
                    self.assertEqual(plan_call[1], live_call[1])
                    self.assertNotEqual(plan_call[2], live_call[2])
                    self.assertEqual(live_call[3]["__crawshrimp_runtime_artifact_dir"], live_call[2])
                    self.assertEqual(live_call[3]["execute_mode"], mode)
                    self.assertEqual(self.phase_calls[-2:], [
                        ("main", live_call[3]), ("fixture_live_phase", live_call[3]),
                    ])
                    if has_workbook:
                        self.assertEqual(plan_call[3]["input_file"], live_call[3]["input_file"])
                        self.assertEqual(live_call[3]["input_file"]["rows"][0]["折扣值"], "20")
                        self.assertEqual(live_call[3]["input_file"]["sheets"]["FlexiTiers"]["rows"], [{"amount": "40"}])
        self.assertEqual(len(tested), 7)

    async def test_same_path_workbook_replacement_and_new_document_both_block_live(self):
        path = self.root / "input.xlsx"
        self.write_workbook(path, 20)
        params = {"mode": "new", "input_file": {"path": str(path)}}
        uid = data_sink.create_task_instance("lazada-plus-v1", "voucher_batch_create", "Fixture", params)["instance_uid"]
        first, _ = await self.stage(uid, "plan", params)
        self.write_workbook(path, 30)
        failed, _ = await self.stage(uid, "live", params, first["run_id"])
        self.assertEqual(failed["status"], "error")
        self.assertIn("预检输入已变化", failed["error"])
        self.assertEqual(len(self.calls), 1)

        second, detail = await self.stage(uid, "plan", params)
        output_ids = [item["meta"]["run_id"] for item in detail["artifacts"]]
        self.assertEqual(output_ids, [first["run_id"], second["run_id"]])
        self.loader_id = "replacement-document"
        failed, _ = await self.stage(uid, "live", params, second["run_id"])
        self.assertEqual(failed["status"], "error")
        self.assertIn("目标页面已变化", failed["error"])
        self.assertEqual(len(self.calls), 2)

        with self.assertRaisesRegex(Exception, "找不到本次预检"):
            await self.stage(uid, "live", params, first["run_id"])

        third, _ = await self.stage(uid, "plan", params)
        self.session_cookie = "second-shop"
        failed, _ = await self.stage(uid, "live", params, third["run_id"])
        self.assertEqual(failed["status"], "error")
        self.assertIn("目标页面已变化", failed["error"])
        self.assertEqual(len(self.calls), 3)

    async def test_current_tab_live_stops_if_the_existing_login_is_lost(self):
        workbook = self.root / "input.xlsx"
        self.write_workbook(workbook, 20)
        self.auth_enabled = True
        self.target = {"id": "precheck-tab", "url": "https://sellercenter.lazada.sg/", "type": "page"}
        params = {"mode": "current", "input_file": {"path": str(workbook)}}
        uid = data_sink.create_task_instance("lazada-plus-v1", "voucher_batch_create", "Fixture", params)["instance_uid"]
        plan, _ = await self.stage(uid, "plan", params)
        self.assertEqual(plan["status"], "done", plan.get("error"))

        self.logged_in = False
        failed, _ = await self.stage(uid, "live", params, plan["run_id"])
        self.assertEqual(failed["status"], "error")
        self.assertIn("登录状态已变化", failed["error"])
        self.assertEqual(len(self.calls), 1)

    async def test_missing_target_site_evidence_blocks_live_despite_another_signed_in_site(self):
        path = self.root / "input.xlsx"
        self.write_workbook(path, 20)
        self.cookies_by_host = {"sellercenter.lazada.sg": [("SC_sellerId", "other-shop")]}
        params = {"mode": "new", "input_file": {"path": str(path)}}
        uid = data_sink.create_task_instance("lazada-plus-v1", "voucher_batch_create", "Fixture", params)["instance_uid"]
        plan, _ = await self.stage(uid, "plan", params)
        self.assertEqual(plan["status"], "done", plan.get("error"))
        failed, _ = await self.stage(uid, "live", params, plan["run_id"])
        self.assertEqual(failed["status"], "error")
        self.assertIn("无法核对预检目标站点的登录会话", failed["error"])
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("sellercenter.lazada.com.my", self.cookie_hosts)

    async def test_participating_sites_check_their_own_identity_or_session(self):
        path = self.root / "input.xlsx"
        self.write_workbook(path, 20, sites=("SG", "TH"))
        self.seller_ids_by_host = {"sellercenter.lazada.sg": "seller-123"}
        self.cookies_by_host = {
            "sellercenter.lazada.sg": [("SC_sellerId", "seller-123")],
            "sellercenter.lazada.co.th": [("lzd_sid", "th-first-shop")],
        }
        params = {"mode": "new", "input_file": {"path": str(path)}}
        uid = data_sink.create_task_instance("lazada-plus-v1", "voucher_batch_create", "Fixture", params)["instance_uid"]
        plan, _ = await self.stage(uid, "plan", params)
        self.assertEqual(plan["status"], "done", plan.get("error"))
        self.cookies_by_host["sellercenter.lazada.co.th"] = [("lzd_sid", "th-second-shop")]
        failed, _ = await self.stage(uid, "live", params, plan["run_id"])
        self.assertEqual(failed["status"], "error")
        self.assertIn("登录会话不一致", failed["error"])
        self.assertEqual(len(self.calls), 1)

        plan, _ = await self.stage(uid, "plan", params)
        live, _ = await self.stage(uid, "live", params, plan["run_id"])
        self.assertEqual(live["status"], "done", live.get("error"))
        self.assertEqual(len(self.calls), 3)

    async def test_current_mode_uses_page_seller_identity_without_another_region_login(self):
        path = self.root / "input.xlsx"
        self.write_workbook(path, 20, sites=("SG",))
        self.auth_enabled = True
        self.target = {"id": "precheck-tab", "url": "https://sellercenter.lazada.sg/", "type": "page"}
        self.seller_ids_by_host = {"sellercenter.lazada.sg": "seller-123"}
        self.cookies_by_host = {}
        params = {"mode": "current", "input_file": {"path": str(path)}}
        uid = data_sink.create_task_instance("lazada-plus-v1", "voucher_batch_create", "Fixture", params)["instance_uid"]
        plan, _ = await self.stage(uid, "plan", params)
        self.assertEqual(plan["status"], "done", plan.get("error"))
        live, _ = await self.stage(uid, "live", params, plan["run_id"])
        self.assertEqual(live["status"], "done", live.get("error"))
        self.assertEqual(self.cookie_hosts, [])

        plan, _ = await self.stage(uid, "plan", params)
        self.seller_ids_by_host["sellercenter.lazada.sg"] = "seller-456"
        failed, _ = await self.stage(uid, "live", params, plan["run_id"])
        self.assertIn("登录会话不一致", failed["error"])
        self.assertEqual(len(self.calls), 3)

    async def test_mop_can_use_its_session_ticket_and_blocks_when_it_disappears(self):
        self.cookies_by_host = {"qn.taobao.com": [("_m_h5_tk", "mop-ticket")]}
        params = {"mode": "new", "title": "Fixture"}
        uid = data_sink.create_task_instance(
            "mop-ops-assistant", "dress_collocation_material_draft", "Fixture", params,
        )["instance_uid"]
        plan, _ = await self.stage(uid, "plan", params)
        live, _ = await self.stage(uid, "live", params, plan["run_id"])
        self.assertEqual(live["status"], "done", live.get("error"))

        plan, _ = await self.stage(uid, "plan", params)
        self.cookies_by_host = {}
        failed, _ = await self.stage(uid, "live", params, plan["run_id"])
        self.assertIn("无法核对预检目标站点的登录会话", failed["error"])
        self.assertEqual(len(self.calls), 3)

    async def test_dasen_without_auth_storage_identity_blocks_live(self):
        self.dasen_account = ""
        workbook = self.root / "input.xlsx"
        self.write_workbook(workbook, 20)
        params = {"mode": "new", "input_file": {"path": str(workbook)}}
        uid = data_sink.create_task_instance(
            "dasen-ops-assistant", "batch_create_showcase", "Fixture", params,
        )["instance_uid"]
        plan, _ = await self.stage(uid, "plan", params)
        self.assertEqual(plan["status"], "done", plan.get("error"))
        failed, _ = await self.stage(uid, "live", params, plan["run_id"])
        self.assertIn("无法核对预检目标站点的登录会话", failed["error"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.cookie_hosts, [])
