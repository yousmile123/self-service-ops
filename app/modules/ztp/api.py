"""快速开局 API（P1）：规则、DHCP 引导配置生成、上电回连与配置拉取。"""
from __future__ import annotations

import re
import secrets
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.common.auth import require_role
from app.common.db import get_db
from app.common.errors import BizError, NOT_FOUND, ok
from app.models import ZtpRule, ZtpBootstrap, Device, Template, TemplateVar
from app.modules.ztp import dhcp

router = APIRouter(prefix="/api/ztp", tags=["快速开局"])


class RuleIn(BaseModel):
    name: str
    match_type: str = "serial_prefix"
    match_value: str = ""
    template_id: int | None = None
    var_group: str = ""
    priority: int = 100
    enabled: bool = True


# ---------------- 开局规则 ----------------
@router.get("/rules")
def list_rules(db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    rows = db.query(ZtpRule).order_by(ZtpRule.priority).all()
    return ok([{
        "id": r.id, "name": r.name, "match_type": r.match_type,
        "match_value": r.match_value, "template_id": r.template_id,
        "var_group": r.var_group, "priority": r.priority, "enabled": r.enabled,
    } for r in rows])


@router.post("/rules")
def create_rule(data: RuleIn, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    r = ZtpRule(**data.model_dump())
    db.add(r)
    db.commit()
    db.refresh(r)
    return ok({"id": r.id}, "开局规则已创建")


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    r = db.query(ZtpRule).filter(ZtpRule.id == rule_id).first()
    if not r:
        raise BizError(NOT_FOUND, "开局规则不存在")
    db.delete(r)
    db.commit()
    return ok(None, "开局规则已删除")


def _match_rule(db: Session, serial: str, mac: str, model: str) -> ZtpRule | None:
    for r in db.query(ZtpRule).filter(ZtpRule.enabled == True).order_by(ZtpRule.priority).all():
        val = r.match_value or ""
        if (r.match_type == "serial_prefix" and serial.startswith(val)) or \
           (r.match_type == "mac" and mac.lower().startswith(val.lower())) or \
           (r.match_type == "model" and model == val) or \
           (r.match_type == "port" and serial == val):
            return r
    return None


# ---------------- 上电回连 ----------------
@router.post("/bootstrap")
def bootstrap(payload: dict, request: Request, db: Session = Depends(get_db)):
    """零接触引导端点：设备上电回连上报身份，平台匹配规则并签发配置拉取令牌。

    生产环境必须叠加签名校验 + MAC 白名单 + 速率限制；此端点按演示闭环设计。
    """
    serial = str(payload.get("serial") or "")
    mac = str(payload.get("mac") or "")
    model = str(payload.get("model") or "")
    matched = _match_rule(db, serial, mac, model)
    token = secrets.token_urlsafe(16)
    record = ZtpBootstrap(
        token=token, serial=serial, mac=mac, model=model,
        rule_id=matched.id if matched else None,
        rule_name=matched.name if matched else "",
        template_id=matched.template_id if matched else None,
        var_group=matched.var_group if matched else "",
        status="matched" if matched else "unmatched",
        client_ip=request.client.host if request.client else "",
        message="已匹配开局规则，请拉取配置" if matched else "未匹配规则，转人工开局",
    )
    db.add(record)
    db.commit()
    return ok({
        "matched": bool(matched), "rule": matched.name if matched else "",
        "template_id": matched.template_id if matched else None,
        "var_group": matched.var_group if matched else "",
        "bootstrap_token": token,
        "config_url": f"/api/ztp/bootstrap/{token}/config",
        "message": record.message,
    })


@router.get("/bootstrap/{token}/config")
def pull_config(token: str, db: Session = Depends(get_db)):
    """凭一次性令牌拉取渲染后的启动配置（设备侧脚本调用）。"""
    record = db.query(ZtpBootstrap).filter(ZtpBootstrap.token == token).first()
    if not record:
        raise BizError(NOT_FOUND, "引导令牌无效或已失效")
    if not record.template_id:
        raise BizError(1001, "该引导未绑定开局模板")
    tmpl = db.query(Template).filter(Template.id == record.template_id).first()
    if not tmpl:
        raise BizError(1001, "开局模板不存在")

    variables: dict = {}
    for v in db.query(TemplateVar).filter(TemplateVar.scope == "global").all():
        variables[v.key] = v.value
    if record.var_group:
        for v in db.query(TemplateVar).filter(
            TemplateVar.scope == "group", TemplateVar.scope_id == record.var_group
        ).all():
            variables[v.key] = v.value

    hostname = re.sub(r"[^A-Za-z0-9-]", "-", record.serial or record.mac or "ZTP")[:32]
    variables.setdefault("hostname", hostname or "ZTP-DEVICE")
    variables.setdefault("vlan_id", 10)
    variables.setdefault("ntp_server", "10.0.0.1")
    variables.setdefault("snmp_community", "public")
    variables.setdefault("mgmt_ip", record.client_ip)

    from app.modules.template.engine import render
    commands = render(tmpl.body or "", variables)
    config = "\n".join(commands) + "\nreturn\n"

    record.status = "pulled"
    record.pulled_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.commit()
    return Response(content=config, media_type="text/plain; charset=utf-8")


@router.get("/bootstraps")
def list_bootstraps(db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    rows = db.query(ZtpBootstrap).order_by(ZtpBootstrap.id.desc()).limit(100).all()
    return ok([{
        "id": r.id, "serial": r.serial, "mac": r.mac, "model": r.model,
        "rule_name": r.rule_name, "status": r.status, "client_ip": r.client_ip,
        "pulled_at": r.pulled_at,
        "created_at": r.created_at.isoformat() if r.created_at else "",
    } for r in rows])


# ---------------- DHCP 引导配置生成 ----------------
def _derive_bindings(db: Session, params: dhcp.DhcpParams) -> None:
    """未显式传绑定时，用 MAC 匹配的开局规则 + 资产表生成固定地址绑定。"""
    if params.bindings:
        return
    for rule in db.query(ZtpRule).filter(
        ZtpRule.enabled == True, ZtpRule.match_type == "mac"
    ).all():
        dev = db.query(Device).filter(Device.serial == rule.match_value).first()
        params.bindings.append({
            "name": dev.name if dev else rule.name,
            "mac": rule.match_value,
            "ip": dev.mgmt_ip if dev else "",
        })


@router.post("/dhcp/render")
def render_dhcp(payload: dict, db: Session = Depends(get_db),
                _=Depends(require_role("observer"))):
    """生成 DHCP 服务端配置，返回文本供预览/下载。"""
    fmt = (payload.get("format") or "isc").lower()
    params = dhcp.DhcpParams.from_dict(payload)
    _derive_bindings(db, params)
    generators = {
        "isc": (dhcp.generate_isc, "dhcpd.conf"),
        "windows": (dhcp.generate_windows, "ztp-dhcp.ps1"),
        "dnsmasq": (dhcp.generate_dnsmasq, "ztp-dnsmasq.conf"),
    }
    if fmt not in generators:
        raise BizError(1001, f"不支持的 DHCP 格式: {fmt}")
    gen, filename = generators[fmt]
    return ok({"format": fmt, "filename": filename, "content": gen(params)})


@router.get("/dhcp/download")
def download_dhcp(fmt: str = Query("isc", alias="format"), platform_url: str = "http://10.0.0.10:8000",
                  server_ip: str = "10.0.0.10", subnet: str = "10.0.0.0",
                  netmask: str = "255.255.255.0", gateway: str = "10.0.0.1",
                  dns: str = "10.0.0.2", range_start: str = "10.0.0.100",
                  range_end: str = "10.0.0.200", bootfile: str = "ztp/bootstrap.py",
                  lease_seconds: int = 600, db: Session = Depends(get_db),
                  _=Depends(require_role("observer"))):
    """下载 DHCP 配置文件（浏览器直接保存）。"""
    generators = {
        "isc": (dhcp.generate_isc, "dhcpd.conf", "text/plain"),
        "windows": (dhcp.generate_windows, "ztp-dhcp.ps1", "text/plain"),
        "dnsmasq": (dhcp.generate_dnsmasq, "ztp-dnsmasq.conf", "text/plain"),
    }
    fmt = fmt.lower()
    if fmt not in generators:
        raise BizError(1001, f"不支持的 DHCP 格式: {fmt}")
    params = dhcp.DhcpParams(
        platform_url=platform_url, server_ip=server_ip, subnet=subnet, netmask=netmask,
        gateway=gateway, dns=dns, range_start=range_start, range_end=range_end,
        bootfile=bootfile, lease_seconds=lease_seconds,
    )
    _derive_bindings(db, params)
    gen, filename, media_type = generators[fmt]
    return Response(
        content=gen(params), media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/dhcp/script")
def device_script(target: str = "python", platform_url: str = "http://10.0.0.10:8000",
                  bootfile: str = "ztp/bootstrap.py", _=Depends(require_role("observer"))):
    """生成设备侧引导脚本。"""
    if target not in ("python", "vrp", "comware"):
        raise BizError(1001, f"不支持的设备脚本类型: {target}")
    filenames = {"python": "bootstrap.py", "vrp": "ztp-vrp.txt", "comware": "ztp-comware.txt"}
    return ok({
        "target": target, "filename": filenames[target],
        "content": dhcp.generate_device_script(target, platform_url, bootfile),
    })
