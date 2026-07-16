"""Pydantic 数据模型"""
import re
from typing import Any, Optional, List
from pydantic import BaseModel, field_validator
from enum import Enum


SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
RISK_EFFECT_LEVELS = {"local_read", "local_write", "remote_mutate", "irreversible"}
RISK_EGRESS_LEVELS = {"none", "metadata", "business_summary", "business_detail", "sensitive_forbidden"}


def _validate_slug(value: str, label: str) -> str:
    normalized = str(value or "").strip()
    if not SLUG_PATTERN.fullmatch(normalized):
        raise ValueError(f"{label} must match {SLUG_PATTERN.pattern}")
    return normalized


class TriggerType(str, Enum):
    manual = "manual"
    interval = "interval"
    cron = "cron"


class OutputType(str, Enum):
    excel = "excel"
    json = "json"
    sqlite = "sqlite"
    notify = "notify"


class TaskOutputColumnGroup(BaseModel):
    label: str
    columns: List[str]


class TaskOutputSheet(BaseModel):
    name: str
    columns: Optional[List[str]] = None
    column_groups: Optional[List[TaskOutputColumnGroup]] = None


class TaskOutput(BaseModel):
    type: OutputType
    filename: Optional[str] = None
    channel: Optional[str] = None
    condition: Optional[str] = None
    columns: Optional[List[str]] = None  # excel 用：显式列顺序；未填则按 data 字段顺序导出
    column_groups: Optional[List[TaskOutputColumnGroup]] = None  # excel 用：两层表头分组定义
    sheet_key: Optional[str] = None  # excel 用：按行字段拆分多 sheet
    sheets: Optional[List[TaskOutputSheet]] = None  # excel 用：多 sheet 列定义


class TaskTrigger(BaseModel):
    type: TriggerType = TriggerType.manual
    interval_minutes: Optional[int] = None
    cron: Optional[str] = None


class ParamType(str, Enum):
    text       = "text"        # 单行文本输入
    textarea   = "textarea"    # 多行文本输入
    line_list  = "line_list"   # 多行单行输入列表，提交为字符串行
    directory  = "directory"   # 本地目录选择，注入绝对路径字符串
    radio      = "radio"       # 单选框组
    select     = "select"      # 下拉选择
    checkbox   = "checkbox"    # 复选框组（多选）
    date       = "date"        # 单日选择（YYYY-MM-DD）
    week       = "week"        # 单周选择（YYYY-Www）
    month      = "month"       # 单月选择（YYYY-MM）
    date_range = "date_range"  # 日期区间（start_date / end_date）
    week_range = "week_range"  # 周区间（start_week / end_week）
    month_range = "month_range"  # 月区间（start_month / end_month）
    number     = "number"      # 数字输入
    file_excel = "file_excel"  # Excel 文件选择（.xlsx/.xls/.csv），注入 rows 数组
    file_images = "file_images"  # 多图文件选择（png/jpg/jpeg），注入 paths 数组
    file_zip = "file_zip"      # 多 ZIP 文件选择，注入 paths 数组
    file_pdf = "file_pdf"      # 多 PDF 文件选择，注入 paths 数组


class ParamOption(BaseModel):
    value: str
    label: str


class TaskTemplate(BaseModel):
    file: str                            # 适配包内模板文件相对路径
    label: Optional[str] = None          # GUI 显示名
    description: Optional[str] = None    # 模板说明文案
    version: Optional[str] = None        # 模板版本
    path: Optional[str] = None           # 运行时解析出的模板绝对路径（由后端填充）


class TaskParam(BaseModel):
    id: str                            # 参数 key，注入到 window.__CRAWSHRIMP_PARAMS__
    type: ParamType
    label: str
    placeholder: Optional[str] = None
    hint: Optional[str] = None
    add_label: Optional[str] = None       # line_list 用：新增按钮文案
    quick_fill_options: Optional[List[str]] = None  # text / textarea: 快捷填充值标签
    rows: Optional[int] = None           # textarea 用：显示行数
    ui_span: Optional[str] = None        # GUI 可选：compact / full / half / third
    ui_variant: Optional[str] = None     # GUI 可选：dropdown_multi 等渲染变体
    template_file: Optional[str] = None   # file_excel: 适配包内模板文件相对路径
    template_label: Optional[str] = None  # file_excel: GUI 下载模板按钮文案
    template_path: Optional[str] = None   # 运行时解析出的模板绝对路径（由后端填充）
    templates: Optional[List[TaskTemplate]] = None  # 多模板下载配置
    default: Optional[Any] = None
    options: Optional[List[ParamOption]] = None  # radio / select / checkbox 用
    visible_when: Optional[dict[str, Any]] = None  # GUI 可选：按其他字段值控制显示
    hidden: bool = False                  # GUI 可选：内部参数不在表单展示，但后端仍注入默认值
    include_file_listing: bool = False          # directory 用：选择目录后把递归文件清单随参数注入
    required: bool = False
    min: Optional[float] = None        # number 用
    max: Optional[float] = None
    step: Optional[float] = None


class TaskDefinition(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    script: str
    param_probe_script: Optional[str] = None  # 可选：运行前动态探测参数选项/默认值
    execution_ui_mode: Optional[str] = None  # 可选：precheck_before_live 等前端执行交互模式
    validation_only_label: Optional[str] = None  # 可选：仅校验按钮文案
    auto_precheck_note: Optional[str] = None  # 可选：执行按钮旁提示文案
    entry_url: Optional[str] = None   # 可选：覆盖 adapter 级入口，适用于同 adapter 下的不同站点
    tab_match_prefixes: Optional[List[str]] = None  # 可选：current 模式下用于匹配已有标签页的 URL 前缀
    skip_auth: bool = False           # 可选：跳过 adapter 级 auth_check
    browser_workspace: bool = False   # 可选：是否需要 Browser Workspace 绑定；Task 11 起按 manifest 显式 opt-in
    browser_concurrency: Optional[dict[str, Any]] = None
    risk: Optional[dict[str, Any]] = None
    params: List[TaskParam] = []       # 脚本声明的 UI 输入参数
    trigger: TaskTrigger = TaskTrigger()
    output: List[TaskOutput] = []

    @field_validator("id")
    @classmethod
    def validate_task_id(cls, value: str) -> str:
        return _validate_slug(value, "task id")

    @field_validator("risk", mode="before")
    @classmethod
    def validate_task_risk(cls, value):
        if value is None:
            return None
        if hasattr(value, "model_dump"):
            value = value.model_dump(mode="json")
        if not isinstance(value, dict):
            raise ValueError("task risk must be an object")
        effect_level = str(value.get("effect_level") or "")
        egress_level = str(value.get("egress_level") or "")
        if effect_level not in RISK_EFFECT_LEVELS:
            raise ValueError(f"unsupported task risk effect_level: {effect_level}")
        if egress_level not in RISK_EGRESS_LEVELS:
            raise ValueError(f"unsupported task risk egress_level: {egress_level}")
        return dict(value)


class AdapterAuth(BaseModel):
    check_script: Optional[str] = None
    login_url: Optional[str] = None


class AdapterManifest(BaseModel):
    id: str
    name: str
    version: str = "1.0.0"
    icon: Optional[str] = None
    author: Optional[str] = None
    description: Optional[str] = None
    entry_url: str
    tab_match_prefixes: Optional[List[str]] = None  # 可选：current 模式下用于匹配已有标签页的 URL 前缀
    auth: Optional[AdapterAuth] = None
    tasks: List[TaskDefinition] = []

    @field_validator("id")
    @classmethod
    def validate_adapter_id(cls, value: str) -> str:
        return _validate_slug(value, "adapter id")


class TaskStatus(str, Enum):
    idle = "idle"
    running = "running"
    paused = "paused"
    stopped = "stopped"
    done = "done"
    error = "error"


class TaskRun(BaseModel):
    adapter_id: str
    task_id: str
    status: TaskStatus = TaskStatus.idle
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    records_count: Optional[int] = None
    error: Optional[str] = None
    output_files: List[str] = []


class JSResult(BaseModel):
    success: bool
    data: Optional[List[Any]] = None
    meta: Optional[dict] = None
    error: Optional[str] = None
