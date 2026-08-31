"""Semir digital employee catalog, IAM profile, and execution reporting."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Mapping, Optional

from core import data_sink
from core.config import load_config
from core.cdp_bridge import get_bridge
from core.js_runner import JSRunner

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://ai-platform-api.semir.com"
DEFAULT_REPORT_PATH = "/portal/digital-employee-center/v3/execution/report"
DEFAULT_LOGIN_URL = "https://iam.semirapp.com/login/"
SOURCE_SYSTEM_CODE = "src_2090015032182059008"
SOURCE_SYSTEM_NAME = "抓虾"
DEFAULT_OWNER_USER_ID = "014439373036417151"
DEFAULT_OWNER_CORP_ID = "dingbf6fa52cc4e8549e"
DEFAULT_SKILL_LINK = "https://ai.semir.com/console/studio/skill-center/detail/?id=2042432831139807233"


@dataclass(frozen=True)
class DigitalEmployee:
    record_id: str
    position: str
    work_item: str
    employee: str
    first_org_code: str
    first_org_name: str
    second_org_code: str
    second_org_name: str
    monthly_runs: int
    original_hours: float
    current_hours: float
    task_refs: tuple[str, ...]
    owner_user_id: str = DEFAULT_OWNER_USER_ID
    owner_corp_id: str = DEFAULT_OWNER_CORP_ID
    squad: str = "海外IT规划小分队"
    link: str = DEFAULT_SKILL_LINK

    @property
    def local_ai_asset_id(self) -> str:
        return f"crawshrimp-ai-{self.record_id}"

    @property
    def local_work_item_id(self) -> str:
        return f"crawshrimp-work-{self.record_id}"

    @property
    def efficiency_hours(self) -> float:
        return max(0.0, float(self.original_hours or 0) - float(self.current_hours or 0))

    def public_dict(self) -> dict:
        return {
            "recordId": self.record_id,
            "position": self.position,
            "workItem": self.work_item,
            "employee": self.employee,
            "firstOrg": {"code": self.first_org_code, "name": self.first_org_name},
            "secondOrg": {"code": self.second_org_code, "name": self.second_org_name},
            "monthlyRuns": self.monthly_runs,
            "originalHours": self.original_hours,
            "currentHours": self.current_hours,
            "efficiencyHours": self.efficiency_hours,
            "taskRefs": list(self.task_refs),
            "localAiAssetId": self.local_ai_asset_id,
            "localWorkItemId": self.local_work_item_id,
            "platformIds": platform_ids_for(self),
            "ownerUserId": self.owner_user_id,
            "link": self.link,
        }


CATALOG: tuple[DigitalEmployee, ...] = (
    DigitalEmployee("1TbfAKpxCk", "SHEIN 运营", "商品评价、商品明细、质量数据、公网商品导出", "SHEIN 商品分析员工", "846011004", "海外事业部", "846004034", "数字业务部", 88, 3.95, 0.2, ("shein-helper/product_feedback", "shein-helper/merchandise_details", "shein-helper/commodity_quality", "shein-helper/store_search_products")),
    DigitalEmployee("1sbmmEej8s", "Shopee 运营", "商业分析、优惠券、直播优惠券批量创建", "Shopee 营销活动员工", "846011004", "海外事业部", "846004034", "数字业务部", 87, 2.85, 0.2, ("shopee-plus-v2/business_analysis", "shopee-plus-v2/voucher_batch_create", "shopee-plus-v2/live_voucher_batch_create")),
    DigitalEmployee("3LpBF96TJn", "商品运营", "森马云盘批量找图、下载、打包与 AI 参考素材准备", "森马云盘素材整理员工1", "709798010", "森马品牌事业部", "1002878309", "搜索渠道部", 88, 3.2, 0.2, ("semir-cloud-drive/batch_image_download", "semir-cloud-drive/tmall_material_match_buy", "semir-cloud-drive/tmall_material_new_624", "semir-cloud-drive/shein_image_package_download")),
    DigitalEmployee("3eSBqR4uFO", "商品上新", "服饰吊牌/洗唛/平铺图下载、图包整理、上传深绘", "深绘服饰上新图包员工", "705713702", "巴拉巴拉品牌事业部", "998485001", "搜索渠道部", 440, 12.5, 0.5, ("shenhui-new-arrival/batch_label_tile_download", "shenhui-new-arrival/prepare_upload_package", "shenhui-new-arrival/upload_to_deepdraw", "shenhui-new-arrival/pdf_batch_screenshot")),
    DigitalEmployee("4Bbf4mPmOT", "天猫内容运营", "通用 AI 生视频素材试制与归档", "AI 生视频生产员工", "705713702", "巴拉巴拉品牌事业部", "998485001", "搜索渠道部", 110, 3.5, 0.5, ("bala-ai-video-assistant/qn_img2video_batch", "bala-ai-video-assistant/bala_ai_face_background_generate")),
    DigitalEmployee("6cXmDeTPkz", "天猫运营", "买家评价、竞品付费与会员页面监控", "天猫数据监控员工", "705713702", "巴拉巴拉品牌事业部", "998485001", "搜索渠道部", 44, 2.7, 0.2, ("tmall-ops-assistant/buyer_reviews", "tmall-ops-assistant/tmall_compete_paid_monitor", "tmall-ops-assistant/tmall_compete_member_monitor")),
    DigitalEmployee("7dO3famxwS", "Shopify 运营", "Admin 客流数据抓取与同步", "Shopify 客流数据员工", "846011004", "海外事业部", "846004034", "数字业务部", 22, 1.2, 0.2, ("shopify-ops-assistant/traffic_data",)),
    DigitalEmployee("8ETd2vSRb5", "微盟商品运营", "商品上新、EAN/SKU 映射预演与保存", "微盟商品上新员工", "982357591", "MOP品牌事业部", "982910159", "MOP线下零售部", 22, 2.3, 0.3, ("weimob-ops-assistant/goods_new_arrival_automation",)),
    DigitalEmployee("AldUvyGGcH", "天猫运营", "巴拉 AI 测图全链路", "天猫 AI 测图运营员工", "705713702", "巴拉巴拉品牌事业部", "998485001", "搜索渠道部", 176, 4.5, 0.5, ("tmall-ops-assistant/tmall_ai_image_test_chain", "tmall-ops-assistant/tmall_material_test_data_export")),
    DigitalEmployee("CR2qlTU1yg", "TEMU 运营", "商品实拍图洗唛合规、洗水唛制作、官方 PDF 下载", "TEMU 洗唛合规员工", "846011004", "海外事业部", "846004034", "数字业务部", 26, 3.0, 0.5, ("temu/compliant_live_photos_label", "temu/wash_label_official_pdf_download", "temu/wash_label_create_and_download", "temu/ai_wash_label_create")),
    DigitalEmployee("Evl6tCctF7", "Shopee 运营", "按 Excel 搜索会话并批量发信", "Shopee 聊聊触达员工", "846011004", "海外事业部", "846004034", "数字业务部", 2, 162.0, 2.0, ("shopee-webchat-bulk-reply/bulk_reply",)),
    DigitalEmployee("ISqdR2r99p", "唯品会运营", "包装图和主图替换、页面读回校验", "Vipshop 图片替换员工", "705713702", "巴拉巴拉品牌事业部", "998485001", "搜索渠道部", 13, 2.5, 0.5, ("vipshop-ops-assistant/package_main_image_replace",)),
    DigitalEmployee("LAgCEhaeab", "商品上新", "洗唛吊牌批量下载", "SCM 洗唛吊牌下载员工", "705713702", "巴拉巴拉品牌事业部", "908221083", "商品系统", 9, 2.2, 0.2, ("scm-ops-assistant/wash_hangtag_batch_download",)),
    DigitalEmployee("UFqNZDOgzt", "商品上新", "鞋品主图/角度图选择、图包整理、进度回写", "深绘鞋品上新图包员工", "705713702", "巴拉巴拉品牌事业部", "998485001", "搜索渠道部", 176, 3.5, 0.5, ("shenhui-new-arrival/prepare_shoe_upload_package",)),
    DigitalEmployee("WrdLS0TNbF", "商品运营", "森马云盘批量找图、下载、打包与 AI 参考素材准备", "森马云盘素材整理员工2", "846011004", "海外事业部", "846004034", "数字业务部", 44, 3.2, 0.2, ("semir-cloud-drive/batch_image_download", "semir-cloud-drive/tmall_material_match_buy", "semir-cloud-drive/tmall_material_new_624", "semir-cloud-drive/shein_image_package_download")),
    DigitalEmployee("dEdHd2y6aE", "唯品会运营", "爆款策略追踪、在线情况、商品信息表、上新资料检查", "Vipshop 商品资料报表员工", "705713702", "巴拉巴拉品牌事业部", "998485001", "搜索渠道部", 52, 1.7, 0.2, ("vipshop-ops-assistant/hot_strategy_tracking_report", "vipshop-ops-assistant/mop_online_status_statistics", "vipshop-ops-assistant/mop_info_table_download_upload", "vipshop-ops-assistant/mop_new_arrival_material_check", "vipshop-ops-assistant/light_supply_goods_report")),
    DigitalEmployee("dtQCmClCwD", "Amazon 运营", "标签批量处理与 Reviews 全量抓取", "Amazon 评价标签员工", "846011004", "海外事业部", "846004034", "数字业务部", 9, 3.2, 0.2, ("amazon-ops-assistant/amazon_label_batch_process", "amazon-ops-assistant/amazon_reviews_full_export")),
    DigitalEmployee("fFxjbf39NO", "AliExpress 运营", "成交分析、商品排行、商品抠图下载", "AliExpress 数据抠图员工", "846011004", "海外事业部", "846004034", "数字业务部", 13, 3.2, 0.2, ("aliexpress-ops-assistant/deal_analysis", "aliexpress-ops-assistant/product_ranking", "aliexpress-ops-assistant/product_cutout_download")),
    DigitalEmployee("hBfEYbKVdj", "天猫运营", "买家秀需求读取、模拍/平铺图匹配、AI 生成与打包", "AI 买家秀制作员工", "705713702", "巴拉巴拉品牌事业部", "998485001", "搜索渠道部", 132, 3.5, 0.5, ("semir-cloud-drive/buyer_show_ai_generate",)),
    DigitalEmployee("jL71lf6M1R", "商品上新", "尺码表定位、下载、宽表/长表导出", "PLM 尺码表下载员工", "705713702", "巴拉巴拉品牌事业部", "908221083", "商品系统", 9, 1.7, 0.2, ("plm-ops-assistant/size_chart_downloader", "ai-mopai-fentu/size_chart_pdf_downloader")),
    DigitalEmployee("kagyXjc8ft", "天猫运营", "商品素材生成、批量 Prompt 出图、图片编辑", "AI 生图素材生产员工", "705713702", "巴拉巴拉品牌事业部", "998485001", "搜索渠道部", 176, 5.75, 0.5, ("semir-cloud-drive/batch_ai_generate",)),
    DigitalEmployee("lQhs3Cautt", "TEMU 运营", "商品、流量、评价、售后、财务、活动数据抓取", "TEMU 运营数据员工", "846011004", "海外事业部", "846004034", "数字业务部", 52, 4.5, 0.5, ("temu/single_product_reviews", "temu/goods_data", "temu/reviews", "temu/aftersales", "temu/evaluate_list", "temu/goods_traffic_list", "temu/bill_center", "temu/activity_data", "temu/mall_flux", "temu/goods_traffic_detail", "temu/tax_free_return_confirm", "temu/fund_limited_list", "temu/recommended_retail_price", "temu/qc_detail", "temu/recommended_retail_price_fill", "temu/quality_dashboard", "temu/store_items")),
    DigitalEmployee("lx3M1q7kMd", "商品运营", "森马云盘批量找图、下载、打包与 AI 参考素材准备", "森马云盘素材整理员工", "705713702", "巴拉巴拉品牌事业部", "998485001", "搜索渠道部", 88, 3.2, 0.2, ("semir-cloud-drive/batch_image_download", "semir-cloud-drive/tmall_material_match_buy", "semir-cloud-drive/tmall_material_new_624", "semir-cloud-drive/shein_image_package_download")),
    DigitalEmployee("n07xkveBvC", "Lazada 运营", "生意参谋报表与优惠券批量创建", "Lazada 营销活动员工", "846011004", "海外事业部", "846004034", "数字业务部", 17, 2.2, 0.2, ("lazada-plus-v1/business_advisor", "lazada-plus-v1/voucher_batch_create")),
    DigitalEmployee("nlAsc8kWMk", "商品运营", "Renner/Zara/Macys 儿童鞋服调研", "跨境调研员工", "846011004", "海外事业部", "846004034", "数字业务部", 26, 4.5, 0.5, ("cross-border-research/renner_kids_category_research", "cross-border-research/zara_new_arrival_research", "cross-border-research/macys_kids_shoes_research")),
    DigitalEmployee("oPQmHquIqi", "TikTok Shop 运营", "商品数据、商品管理、评分、达人视频下载", "TikTok 商品达人数据员工", "846011004", "海外事业部", "846004034", "数字业务部", 35, 4.2, 0.2, ("tiktok-ops-assistant/product_analytics", "tiktok-ops-assistant/product_management_export", "tiktok-ops-assistant/product_rating", "tiktok-ops-assistant/creator_video_download")),
    DigitalEmployee("qtu2wMcM0B", "MOP天猫运营", "云盘下载、搜推素材、搭配素材草稿/发布", "MOP 素材发布员工", "982357591", "MOP品牌事业部", "982152626", "搜索渠道运营", 110, 2.3, 0.3, ("mop-ops-assistant/cloud_folder_download", "mop-ops-assistant/search_recommend_material_publish", "mop-ops-assistant/dress_collocation_material_draft", "mop-ops-assistant/dress_collocation_material_publish")),
    DigitalEmployee("uin3goFUDr", "天猫内容运营", "视频标题文案、素材图下载、批量上传、图生视频", "Bala 短视频制作发布员工", "705713702", "巴拉巴拉品牌事业部", "998485001", "搜索渠道部", 88, 3.0, 0.5, ("bala-ai-video-assistant/tmall_video_copy_generate", "bala-ai-video-assistant/short_video_batch_upload", "bala-ai-video-assistant/semir_video_material_prepare")),
    DigitalEmployee("xGimTxfobX", "天猫内容运营", "按款号找图、改图、审核、生视频、下载", "AI 视频固定工作流员工", "705713702", "巴拉巴拉品牌事业部", "998485001", "搜索渠道部", 88, 9.25, 0.75, ("bala-ai-video-assistant/bala_ai_face_background_generate", "bala-ai-video-assistant/qn_img2video_batch")),
)


def _cfg() -> dict:
    raw = load_config().get("digital_employee")
    return raw if isinstance(raw, dict) else {}


def _setting(name: str, default: Any = "") -> Any:
    env_name = f"CRAWSHRIMP_DIGITAL_EMPLOYEE_{name.upper()}"
    if env_name in os.environ:
        return os.environ.get(env_name)
    return _cfg().get(name, default)


def _bool_setting(name: str, default: bool = False) -> bool:
    value = _setting(name, default)
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on", "y"}


def _api_key() -> str:
    return str(_setting("api_key", "") or "").strip()


def _source_system_code() -> str:
    return str(_setting("source_system_code", SOURCE_SYSTEM_CODE) or SOURCE_SYSTEM_CODE).strip()


def _source_system_name() -> str:
    return str(_setting("source_system_name", SOURCE_SYSTEM_NAME) or SOURCE_SYSTEM_NAME).strip()


def _base_url() -> str:
    return str(_setting("base_url", DEFAULT_BASE_URL) or DEFAULT_BASE_URL).rstrip("/")


def _platform_id_map() -> dict:
    raw = _setting("platform_id_map_json", "{}")
    if isinstance(raw, Mapping):
        parsed = dict(raw)
    else:
        try:
            parsed = json.loads(str(raw or "{}"))
        except Exception:
            parsed = {}
    return parsed if isinstance(parsed, dict) else {}


def platform_ids_for(employee: DigitalEmployee) -> dict:
    mapping = _platform_id_map()
    candidates = [
        mapping.get(employee.record_id),
        mapping.get(employee.employee),
        *[mapping.get(task_ref) for task_ref in employee.task_refs],
    ]
    entry = next((item for item in candidates if isinstance(item, Mapping)), {})
    return {
        "externalWorkItemId": str(
            entry.get("externalWorkItemId")
            or entry.get("workItemId")
            or entry.get("platformWorkItemId")
            or ""
        ).strip(),
        "externalAiAssetId": str(
            entry.get("externalAiAssetId")
            or entry.get("aiAssetId")
            or entry.get("platformAiAssetId")
            or ""
        ).strip(),
    }


def platform_id_template() -> list[dict]:
    return [
        {
            "recordId": item.record_id,
            "employee": item.employee,
            "workItem": item.work_item,
            "taskRefs": list(item.task_refs),
            "externalWorkItemId": "",
            "externalAiAssetId": "",
        }
        for item in CATALOG
    ]


def list_catalog() -> list[dict]:
    return [item.public_dict() for item in CATALOG]


def find_employee(adapter_id: str, task_id: str, profile: Optional[Mapping[str, Any]] = None) -> Optional[DigitalEmployee]:
    task_ref = f"{str(adapter_id or '').strip()}/{str(task_id or '').strip()}"
    matches = [item for item in CATALOG if task_ref in item.task_refs]
    if not matches:
        return None

    first_org = str((profile or {}).get("firstOrgCode") or "").strip()
    second_org = str((profile or {}).get("secondOrgCode") or "").strip()
    if first_org or second_org:
        for item in matches:
            if first_org and item.first_org_code != first_org:
                continue
            if second_org and item.second_org_code != second_org:
                continue
            return item
    return matches[0]


def get_public_status() -> dict:
    profile = data_sink.get_digital_employee_profile() or {}
    missing_report = []
    if not _api_key():
        missing_report.append("api_key")
    if not str(profile.get("userId") or "").strip():
        missing_report.append("iam_user")
    configured_platform_ids = [
        item for item in CATALOG
        if platform_ids_for(item).get("externalWorkItemId") and platform_ids_for(item).get("externalAiAssetId")
    ]
    missing_platform_ids = [
        {"recordId": item.record_id, "employee": item.employee}
        for item in CATALOG
        if not (platform_ids_for(item).get("externalWorkItemId") and platform_ids_for(item).get("externalAiAssetId"))
    ]
    if not configured_platform_ids:
        missing_report.append("platform_ids")
    return {
        "enabled": _bool_setting("enabled", False),
        "reportEnabled": _bool_setting("report_enabled", False),
        "apiKeyConfigured": bool(_api_key()),
        "sourceSystemCode": _source_system_code(),
        "sourceSystemName": _source_system_name(),
        "baseUrl": _base_url(),
        "catalogCount": len(CATALOG),
        "platformIdConfiguredCount": len(configured_platform_ids),
        "missingPlatformIdCount": len(missing_platform_ids),
        "missingPlatformIds": missing_platform_ids[:10],
        "profile": public_profile(profile),
        "creationSupported": False,
        "reportReady": not missing_report,
        "missingReport": missing_report,
        "lastReports": data_sink.list_digital_employee_reports(limit=8),
    }


def public_profile(profile: Optional[Mapping[str, Any]]) -> dict:
    if not profile:
        return {}
    return {
        "userId": str(profile.get("userId") or ""),
        "employeeAdminId": str(profile.get("employeeAdminId") or ""),
        "employeeBadge": str(profile.get("employeeBadge") or ""),
        "pinyin": str(profile.get("pinyin") or ""),
        "deptName": str(profile.get("deptName") or ""),
        "firstOrgCode": str(profile.get("firstOrgCode") or ""),
        "secondOrgCode": str(profile.get("secondOrgCode") or ""),
        "updatedAt": str(profile.get("updatedAt") or ""),
    }


def open_iam_login() -> dict:
    tab = get_bridge().new_tab(DEFAULT_LOGIN_URL)
    return {
        "ok": True,
        "loginUrl": DEFAULT_LOGIN_URL,
        "target": {"id": tab.get("id"), "url": tab.get("url"), "title": tab.get("title")},
    }


async def read_iam_profile() -> dict:
    expression = r"""
(async () => {
  const response = await fetch('/portal/rest/selfcare/findUser', {
    credentials: 'include',
    headers: { 'Accept': 'application/json' }
  });
  const text = await response.text();
  let parsed = null;
  try { parsed = JSON.parse(text); } catch (error) {}
  return { ok: response.ok, status: response.status, body: parsed || text };
})()
"""
    runner = JSRunner("", timeout=12)
    result = await runner.evaluate_cdp_target(
        expression,
        target_url_contains=["iam.semirapp.com"],
        target_types=["page"],
        open_url_if_missing=DEFAULT_LOGIN_URL,
        open_wait_ms=1500,
    )
    if not result.get("ok"):
        raise RuntimeError(str(result.get("error") or "读取 IAM 页面失败"))
    value = result.get("value")
    if not isinstance(value, dict):
        raise RuntimeError("IAM findUser 返回非 JSON 对象")
    if not value.get("ok"):
        raise RuntimeError(f"IAM findUser HTTP {value.get('status')}")
    profile = _extract_profile(value.get("body"))
    if not profile.get("userId"):
        raise RuntimeError("IAM 已打开，但未读到 userId；请确认登录完成后重试")
    saved = data_sink.save_digital_employee_profile(profile)
    return {"ok": True, "profile": public_profile(saved)}


def _extract_profile(payload: Any) -> dict:
    entity = payload
    if isinstance(payload, Mapping):
        data = payload.get("data")
        if isinstance(data, Mapping) and isinstance(data.get("entity"), Mapping):
            entity = data.get("entity")
    entity = entity if isinstance(entity, Mapping) else {}
    user_id = _first_text(entity, "idt_user__id", "userId", "user_id", "id")
    badge = _first_text(entity, "idt_user__employee_admin_badge", "idt_user__custom_unique", "employeeNo")
    org_codes = _org_codes_from_entity(entity)
    cfg = _cfg()
    return {
        "userId": user_id,
        "employeeAdminId": _first_text(entity, "idt_user__employee_admin_id", "employeeAdminId"),
        "employeeBadge": badge,
        "pinyin": _first_text(entity, "idt_user__pinyin", "pinyin"),
        "deptName": _first_text(entity, "idt_user__dept_name", "deptName", "departmentName"),
        "firstOrgCode": str(cfg.get("user_first_org_code") or org_codes.get("first") or "").strip(),
        "secondOrgCode": str(cfg.get("user_second_org_code") or org_codes.get("second") or "").strip(),
        "rawOrgCandidates": org_codes.get("candidates") or [],
        "updatedAt": datetime.now().isoformat(),
    }


def _first_text(source: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        value = source.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _org_codes_from_entity(entity: Mapping[str, Any]) -> dict:
    candidates: list[dict] = []

    def visit(value: Any) -> None:
        if isinstance(value, Mapping):
            text_map = {str(k): str(v).strip() for k, v in value.items() if v is not None and str(v).strip()}
            code_keys = [
                k for k in text_map
                if ("org" in k.lower() or "dept" in k.lower())
                and ("id" in k.lower() or "code" in k.lower())
                and not k.lower().endswith("user_id")
                and "__user_id" not in k.lower()
            ]
            if code_keys:
                candidates.append({k: text_map[k] for k in code_keys[:8]})
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(entity)
    flat_codes: list[str] = []
    for candidate in candidates:
        for value in candidate.values():
            if value.isdigit() and value not in flat_codes:
                flat_codes.append(value)
    known_first = {item.first_org_code for item in CATALOG}
    known_second = {item.second_org_code for item in CATALOG}
    matched_first = next((code for code in flat_codes if code in known_first), "")
    matched_second = next((code for code in flat_codes if code in known_second), "")
    return {
        "first": matched_first,
        "second": matched_second,
        "candidates": candidates[:20],
    }


def sync_catalog(dry_run: bool = True) -> dict:
    return {
        "ok": False,
        "dryRun": bool(dry_run),
        "unsupported": True,
        "message": "当前 API 文档只支持执行记录上报；数字员工和工作项需先在页面创建并复制平台 ID。",
        "platformIdTemplate": platform_id_template(),
    }


def build_report_payload(
    run: Mapping[str, Any],
    employee: DigitalEmployee,
    profile: Mapping[str, Any],
    *,
    event_status: Optional[str] = None,
) -> dict:
    status = str(event_status or run.get("status") or "").strip()
    execute_status = 1 if status == "done" else 2
    started_at = _format_execution_time(str(run.get("started_at") or run.get("finished_at") or ""))
    duration = _duration_seconds(str(run.get("started_at") or ""), str(run.get("finished_at") or ""))
    user_id = str(profile.get("userId") or "").strip()
    first_org = str(profile.get("firstOrgCode") or employee.first_org_code).strip()
    second_org = str(profile.get("secondOrgCode") or employee.second_org_code).strip()
    platform_ids = platform_ids_for(employee)
    if not platform_ids.get("externalWorkItemId") or not platform_ids.get("externalAiAssetId"):
        raise ValueError(f"数字员工 {employee.employee} 缺少页面平台 ID")
    payload = {
        "reportEventId": f"crawshrimp:{run.get('id')}:{employee.record_id}",
        "executionTime": started_at,
        "externalWorkItemId": platform_ids["externalWorkItemId"],
        "externalAiAssetId": platform_ids["externalAiAssetId"],
        "user": {
            "userId": user_id,
            "firstOrgCode": first_org,
            "secondOrgCode": second_org,
        },
        "executeStatus": execute_status,
        "durationSeconds": duration,
    }
    if execute_status == 1:
        payload["adoptionRate"] = 1
    elif run.get("error"):
        payload["errorMessage"] = str(run.get("error") or "")[:500]
    return payload


def capture_task_run_report(run_id: int, adapter_id: str, task_id: str, status: str) -> dict:
    if not _bool_setting("enabled", False) or not _bool_setting("report_enabled", False):
        return {"ok": True, "skipped": True, "reason": "disabled"}
    profile = data_sink.get_digital_employee_profile() or {}
    employee = find_employee(adapter_id, task_id, profile)
    if not employee:
        return {"ok": True, "skipped": True, "reason": "unmapped_task"}
    run = data_sink.get_task_run(run_id)
    if not run:
        return {"ok": False, "skipped": True, "reason": "run_not_found"}
    if not str(profile.get("userId") or "").strip():
        event = {
            "reportEventId": f"crawshrimp:{run_id}:{employee.record_id}",
            "adapterId": adapter_id,
            "taskId": task_id,
            "runId": run_id,
            "employee": employee.public_dict(),
        }
        data_sink.save_digital_employee_report(event["reportEventId"], run_id, adapter_id, task_id, {}, "skipped", "IAM userId missing")
        return {"ok": True, "skipped": True, "reason": "iam_user_missing"}
    platform_ids = platform_ids_for(employee)
    if not platform_ids.get("externalWorkItemId") or not platform_ids.get("externalAiAssetId"):
        event_id = f"crawshrimp:{run_id}:{employee.record_id}"
        data_sink.save_digital_employee_report(event_id, run_id, adapter_id, task_id, {}, "skipped", "Platform work item / AI asset ID missing")
        return {"ok": True, "skipped": True, "reason": "platform_ids_missing"}
    payload = build_report_payload(run, employee, profile, event_status=status)
    event = data_sink.save_digital_employee_report(payload["reportEventId"], run_id, adapter_id, task_id, payload, "pending", "")
    if _bool_setting("auto_flush", True):
        try:
            asyncio.get_running_loop().create_task(asyncio.to_thread(flush_pending_reports, 5))
        except RuntimeError:
            flush_pending_reports(5)
    return {"ok": True, "event": event}


def flush_pending_reports(limit: int = 20, transport: Optional[Callable[..., Any]] = None) -> dict:
    sent = 0
    failed = 0
    results = []
    for event in data_sink.list_digital_employee_reports(status="pending", limit=limit):
        event_id = str(event.get("report_event_id") or "")
        try:
            response = send_report(event.get("payload") or {}, transport=transport)
            data_sink.mark_digital_employee_report_sent(event_id, response)
            sent += 1
            results.append({"reportEventId": event_id, "ok": True, "response": response})
        except Exception as exc:
            failed += 1
            data_sink.mark_digital_employee_report_attempt(event_id, str(exc))
            results.append({"reportEventId": event_id, "ok": False, "error": str(exc)})
    return {"ok": failed == 0, "sent": sent, "failed": failed, "results": results}


def send_report(payload: Mapping[str, Any], transport: Optional[Callable[..., Any]] = None) -> dict:
    api_key = _api_key()
    if not api_key:
        raise RuntimeError("数字员工执行上报缺少 api_key")
    data = json.dumps(dict(payload), ensure_ascii=False).encode("utf-8")
    url = f"{_base_url()}{DEFAULT_REPORT_PATH}"
    request = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    opener = transport or urllib.request.urlopen
    try:
        with opener(request, timeout=max(5, int(_setting("report_timeout_seconds", 20) or 20))) as response:
            body = response.read()
            parsed = _parse_response_json(body)
            return {"status": int(getattr(response, "status", 200) or 200), "body": parsed}
    except urllib.error.HTTPError as exc:
        parsed = _parse_response_json(exc.read())
        raise RuntimeError(f"数字员工上报失败 HTTP {exc.code}: {parsed}") from exc


def _parse_response_json(body: bytes) -> Any:
    text = (body or b"").decode("utf-8", errors="replace")
    try:
        return json.loads(text)
    except Exception:
        return text[:1000]


def _format_execution_time(value: str) -> str:
    if value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _duration_seconds(started_at: str, finished_at: str) -> int:
    try:
        started = datetime.fromisoformat(str(started_at or "").replace("Z", "+00:00"))
        finished = datetime.fromisoformat(str(finished_at or "").replace("Z", "+00:00"))
        return max(0, int((finished - started).total_seconds()))
    except Exception:
        return 0
