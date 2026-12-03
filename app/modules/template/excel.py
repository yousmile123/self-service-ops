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
DEVICE_COLUMNS: list[tuple[str, str, str, str, bool]] = [
    ("设备名称", "name", "SW-CORE-01", "唯一标识，建议 站点-角色-编号", True),
    ("管理IP", "mgmt_ip", "10.0.0.11", "设备管理地址，全局唯一", True),
    ("厂商", "vendor", "huawei", "huawei / h3c", False),
    ("型号", "model", "S5720-36C-EI", "设备型号", False),
    ("版本", "version", "V500R005", "软件版本", False),
    ("序列号", "serial", "210235A1", "设备 SN", False),
    ("角色", "role", "core", "core/agg/access", False),
    ("机房", "room", "A机房", "所在机房", False),
    ("机柜", "rack", "A01", "机柜编号", False),
    ("U位", "u_position", "U12", "机柜 U 位", False),
    ("业务系统", "biz_system", "ERP", "承载业务", False),
    ("维护人", "owner", "张工", "责任人", False),
    ("备注", "note", "", "补充说明", False),
    ("登录账号", "ssh_username", "admin", "SSH 登录用户名；填写后自动生成凭证", False),
    ("登录密码", "ssh_password", "", "SSH 登录密码；AES-GCM 加密入库", False),
    ("SSH端口", "ssh_port", "22", "默认 22", False),
    ("特权密码", "enable_password", "", "enable 提权密码，可选", False),
    ("凭证名称", "credential_name", "", "可选，留空自动用设备名生成", False),
]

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

    # 厂商/角色/机房 下拉校验
    for col_letter, values in (
        ("C", '"huawei,h3c"'),
        ("G", '"core,agg,access"'),
    ):
        dv = DataValidation(type="list", formula1=values, allow_blank=True)
        dv.error = "请从下拉列表选择"
        dv.errorTitle = "无效值"
        ws.add_data_validation(dv)
        dv.add(f"{col_letter}2:{col_letter}500")

    widths = [18, 16, 10, 20, 14, 16, 10, 12, 10, 10, 14, 12, 24]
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
    info.append(["注意事项", "", "", "管理IP不能重复；必填项不能为空；首次导入建议先填 1 行试导入"])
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
            # 中文值转 code（与前端粘贴导入保持一致）
            role_map = {"核心": "core", "汇聚": "agg", "接入": "access"}
            item["role"] = role_map.get(item.get("role", ""), item.get("role", "") or "access")
            item["vendor"] = "h3c" if item.get("vendor") in ("华三", "H3C") else (item.get("vendor") or "huawei")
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
