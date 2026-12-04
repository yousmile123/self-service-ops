"""Excel 模板生成与解析：设备导入模板、SNMP/SSH 配置清单、模板库导出。

生成的文件带：字段表头、示例行、数据字典 Sheet、下拉校验（厂商/角色），可直接填写后上传。
"""
from __future__ import annotations

import io
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.datavalidation import DataValidation

# 设备导入列定义：(表头, 字段名, 示例值, 说明, 是否必填)
# 设计原则：只保留"机器无法自动获取、且人工必须提供"的最小字段集。
#   - 设备名/IP：设备名仅作台账占位（纳管后采集会同步为真实 sysname），IP 是身份标识 → 必填
#   - SSH 账号/密码/端口：纳管凭证，机器无法推断 → 选填（留空也能建台账，只是不能纳管）
#   - 厂商/角色：影响驱动与归类，给默认值 → 选填
#   - 型号/版本/序列号/机房/U位等：登录纳管后自动采集或在设备详情补充 → 不进导入模板
DEVICE_COLUMNS: list[tuple[str, str, str, str, bool]] = [
    ("设备名称", "name", "SW-CORE-01", "台账占位名，可临时填写；纳管后自动同步为设备真实 sysname", True),
    ("管理IP", "mgmt_ip", "10.0.0.11", "设备管理地址，全局唯一", True),
    ("登录账号", "ssh_username", "admin", "SSH 登录用户名；与登录密码一起填写即自动纳管，留空则仅建台账", False),
    ("登录密码", "ssh_password", "请填写SSH密码", "SSH 登录密码；加密入库，请删除示例文字后填写真实密码", False),
    ("SSH端口", "ssh_port", "22", "SSH 端口，默认 22", False),
    ("厂商", "vendor", "huawei", "huawei / h3c / 华为 / H3C，也可填自定义厂商名，留空默认 huawei", False),
    ("角色", "role", "core", "core/agg/access/security，也可填自定义角色，留空默认 access", False),
]
# 纳管后自动采集、无需人工填写的字段（保留字段名供文档/接口说明）
AUTO_COLLECTED_FIELDS = ("model", "version", "serial")

HEADER_FILL = PatternFill("solid", fgColor="1F4E79")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
REQ_FILL = PatternFill("solid", fgColor="FCE4D6")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _style_header(ws, row: int, ncols: int) -> None:
    for c in range(1, ncols + 1):
        cell = ws.cell(row=row, column=c)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = BORDER


def build_device_import_template(with_example: bool = True) -> bytes:
    """设备导入 Excel 模板：Sheet1 数据表 + Sheet2 填写说明。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "设备导入"

    headers = [c[0] for c in DEVICE_COLUMNS]
    ws.append(headers)
    _style_header(ws, 1, len(headers))
    ws.row_dimensions[1].height = 26

    if with_example:
        ws.append([c[2] for c in DEVICE_COLUMNS])
        for c in range(1, len(headers) + 1):
            ws.cell(row=2, column=c).font = Font(color="808080", italic=True)

    # 必填列标色
    for idx, col in enumerate(DEVICE_COLUMNS, start=1):
        if col[4]:
            ws.cell(row=1, column=idx).fill = PatternFill("solid", fgColor="C00000")

    # 厂商/角色下拉提示（宽松模式：仅作提示，允许自定义值）
    for col_letter, values in (
        ("H", '"huawei,h3c,华为,H3C"'),          # 厂商（第8列）
        ("L", '"core,agg,access,security"'),      # 角色（第12列）
    ):
        dv = DataValidation(type="list", formula1=values, allow_blank=True, showErrorMessage=False)
        ws.add_data_validation(dv)
        dv.add(f"{col_letter}2:{col_letter}500")

    widths = [18, 16, 14, 18, 10, 16, 20]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + i)].width = w
    ws.freeze_panes = "A2"

    # 填写说明 Sheet
    info = wb.create_sheet("填写说明")
    info.append(["字段名", "是否必填", "示例", "说明"])
    _style_header(info, 1, 4)
    for header, field, example, desc, required in DEVICE_COLUMNS:
        info.append([header, "必填" if required else "选填", example, desc])
    info.append([])
    info.append(["导入步骤", "", "", "1) 本 Sheet 上方「设备导入」页填写设备；2) 删除示例行；3) 保存；4) 资源管理页点「Excel 导入」上传"])
    info.append(["自动采集", "", "", "型号/版本/序列号无需填写：设备纳管成功后系统自动 SSH 登录采集并回填"])
    info.append(["注意事项", "", "", "仅设备名称/管理IP必填；登录账号密码留空也能导入（仅建台账，不纳管）；管理IP不能重复"])
    for col, w in zip("ABCD", (16, 10, 22, 70)):
        info.column_dimensions[col].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_config_checklist_template(category: str) -> bytes:
    """SNMP/SSH 配置清单模板：设备 + 变量列，批量填写后可用于批量下发。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "批量配置清单"

    if category == "snmp":
        headers = ["设备名称", "管理IP", "SNMP用户", "认证密码", "加密密码", "网管服务器IP", "团体字(只读)", "厂商"]
        example = ["SW-CORE-01", "10.0.0.11", "opsuser", "Auth@2026", "Priv@2026", "10.0.0.50", "public", "huawei"]
        note = "优先使用 SNMPv3（用户+认证+加密）；团体字仅 v2c 场景填写"
    elif category == "ssh":
        headers = ["设备名称", "管理IP", "管理员用户", "登录密码", "来源IP", "厂商"]
        example = ["SW-CORE-01", "10.0.0.11", "admin", "Admin@123456", "10.0.0.50", "huawei"]
        note = "来源IP 为允许 SSH 登录的网管机地址"
    else:
        headers = ["设备名称", "管理IP", "变量1", "变量2", "变量3", "厂商"]
        example = ["SW-CORE-01", "10.0.0.11", "", "", "", "huawei"]
        note = "变量名由所选模板决定，请参考模板的变量定义"

    ws.append(headers)
    _style_header(ws, 1, len(headers))
    ws.append(example)
    for c in range(1, len(headers) + 1):
        ws.cell(row=2, column=c).font = Font(color="808080", italic=True)
    for i in range(1, len(headers) + 1):
        ws.column_dimensions[chr(64 + i)].width = 18
    ws.freeze_panes = "A2"

    info = wb.create_sheet("填写说明")
    info.append(["说明", note])
    info.append(["用法", "在模板中心选择对应分类模板，复制本表变量列的值作为模板变量批量下发"])
    _style_header(info, 1, 2)
    info.column_dimensions["A"].width = 14
    info.column_dimensions["B"].width = 90

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_template_library_export(templates: list[dict]) -> bytes:
    """导出模板库为 Excel，便于归档和线下评审。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "模板库"
    headers = ["ID", "模板名称", "分类", "内置", "厂商", "角色", "版本", "描述", "变量定义(JSON)", "命令正文"]
    ws.append(headers)
    _style_header(ws, 1, len(headers))
    for t in templates:
        import json
        ws.append([
            t.get("id"), t.get("name"), t.get("category"), "是" if t.get("builtin") else "否",
            t.get("vendor"), t.get("role"), t.get("version"), t.get("description"),
            json.dumps(t.get("schema", {}), ensure_ascii=False), t.get("body", ""),
        ])
    for col, w in zip("ABCDEFGHIJ", (6, 30, 10, 8, 10, 10, 8, 40, 50, 70)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_device_excel(data: bytes) -> tuple[list[dict], list[str]]:
    """解析设备导入 Excel：返回 (有效行, 错误列表)。跳过表头和示例行。"""
    errors: list[str] = []
    rows: list[dict] = []
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        ws = wb["设备导入"] if "设备导入" in wb.sheetnames else wb.active
        iterator = ws.iter_rows(values_only=True)
        header = next(iterator, None)
        if not header:
            return [], ["Excel 为空"]
        # 按表头文字查字段（不依赖列顺序，支持用户删列/调整顺序）
        name_to_field = {col[0]: col[1] for col in DEVICE_COLUMNS}
        alias = {"设备名": "name", "IP": "mgmt_ip", "管理地址": "mgmt_ip", "SN": "serial"}
        idx_map: dict[int, str] = {}
        for i, h in enumerate(header):
            if not h:
                continue
            key = str(h).strip()
            field = name_to_field.get(key) or alias.get(key)
            if field:
                idx_map[i] = field

        for row_no, raw in enumerate(iterator, start=2):
            if not any(v is not None and str(v).strip() for v in raw):
                continue
            item: dict[str, Any] = {}
            for i, field in idx_map.items():
                val = raw[i] if i < len(raw) else None
                item[field] = str(val).strip() if val is not None else ""
            name = item.get("name", "")
            ip = item.get("mgmt_ip", "")
            # 跳过示例行（用户没改的话）
            if name == "SW-CORE-01" and ip == "10.0.0.11":
                continue
            if not name or not ip:
                errors.append(f"第 {row_no} 行：设备名称/管理IP 不能为空")
                continue
            # SSH 账号密码选填：留空也能导入台账，只是不纳管（后续补凭证即可）
            ssh_user = item.get("ssh_username", "")
            ssh_pwd = item.get("ssh_password", "")
            if ssh_pwd == "请填写SSH密码":
                item["ssh_password"] = ""  # 示例占位文字不能当真密码入库
            if not ssh_user or not ssh_pwd:
                # 记为提示而非错误：不阻断导入，仅标记该行不纳管
                item["_hint"] = "未填 SSH 账号/密码，将仅建台账不纳管"
            # 已知别名归一为 code；其他值（含自定义厂商/角色）原样保留
            role_map = {"核心": "core", "汇聚": "agg", "接入": "access", "安全设备": "security"}
            _role = str(item.get("role") or "").strip()
            item["role"] = role_map.get(_role, _role or "access")
            _vendor = str(item.get("vendor") or "").strip()
            _vendor_lower = _vendor.lower()
            if _vendor in ("华三",) or _vendor_lower == "h3c":
                item["vendor"] = "h3c"
            elif _vendor in ("华为",) or _vendor_lower == "huawei":
                item["vendor"] = "huawei"
            else:
                item["vendor"] = _vendor or "huawei"  # 自定义厂商名原样保留
            if item.get("ssh_port"):
                try:
                    item["ssh_port"] = int(str(item["ssh_port"]).strip())
                except (TypeError, ValueError):
                    errors.append(f"第 {row_no} 行：SSH 端口不是数字")
                    item["ssh_port"] = 22
            rows.append(item)
        wb.close()
    except Exception as exc:
        errors.append(f"Excel 解析失败：{type(exc).__name__}: {exc}")
    return rows, errors


def parse_config_excel(data: bytes) -> tuple[list[dict], list[str]]:
    """解析配置清单 Excel：返回每行字典（表头作 key）。"""
    errors: list[str] = []
    rows: list[dict] = []
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        ws = wb.active
        iterator = ws.iter_rows(values_only=True)
        header = next(iterator, None)
        if not header:
            return [], ["Excel 为空"]
        headers = [str(h).strip() if h else "" for h in header]
        for row_no, raw in enumerate(iterator, start=2):
            if not any(v is not None and str(v).strip() for v in raw):
                continue
            item = {h: (str(v).strip() if v is not None else "") for h, v in zip(headers, raw) if h}
            if not item.get("设备名称") and not item.get("管理IP"):
                continue
            rows.append(item)
        wb.close()
    except Exception as exc:
        errors.append(f"Excel 解析失败：{type(exc).__name__}: {exc}")
    return rows, errors
