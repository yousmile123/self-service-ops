"""拓扑能力层：LLDP 邻居采集、链路落库、节点坐标、图谱汇总。

设计原则：
- 只从已纳管设备（有凭证）采集，不改设备表结构；
- LLDP 链路按「本设备」覆盖式更新，手工链路保留；
- 邻居名/管理 IP 自动匹配资产库，匹配不到保留原名，前端显示为孤立节点。
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime

from sqlalchemy.orm import Session

from app.common.crypto import decrypt
from app.common.db import db_session
from app.common.errors import NOT_FOUND, BizError
from app.config import settings
from app.drivers.cli_ssh import make_driver
from app.models import Device, TopoLink, TopoNodePos

IFACE_RE = re.compile(
    r"^(?:GE|GigabitEthernet|XGE|10GE|40GE|100GE|Eth-Trunk|Ethernet|Eth|"
    r"Ten-GigabitEthernet|Twenty-FiveGigE|100GE|Vlanif|LoopBack|Vlan|Bridge-Aggregation|"
    r"BAGG|Port-channel|Po)\s*\d[\d/.:-]*$", re.I,
)


def _looks_iface(token: str) -> bool:
    t = token.strip().rstrip(",;")
    return bool(IFACE_RE.match(t)) or bool(re.match(r"^[A-Za-z]{1,12}\d+(?:/\d+){1,3}$", t))


def parse_lldp(output: str) -> list[dict]:
    """解析 LLDP 邻居回显，返回 [{local_port, peer_name, peer_port}]。

    兼容华为「Local Intf Neighbor Dev Neighbor Intf Exptime(s)」、
    H3C「Chassis ID System Name Interface Port ID」以及 Mock 简版表头。
    """
    rows: list[dict] = []
    if not output:
        return rows
    for raw in output.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "-", "=")):
            continue
        parts = line.split()
        if len(parts) < 3:
            continue
        # 跳过表头
        joined = " ".join(parts).lower()
        if any(k in joined for k in ("local intf", "neighbor dev", "neighbor intf", "exptime",
                                     "system name", "chassis id", "port id", "peer host",
                                     "local interface", "peer interface", "interface    neighbor")):
            continue
        # 形态 A（华为/Mock）：本地端口 邻居名 邻居端口 [Exptime]
        # 形态 B（H3C）：ChassisID 系统名 本地端口 邻居端口
        if _looks_iface(parts[0]):
            local_port, peer_name, peer_port = parts[0], parts[1], parts[2]
        elif len(parts) >= 4 and _looks_iface(parts[2]):
            peer_name, local_port, peer_port = parts[1], parts[2], parts[3]
        else:
            continue
        if not peer_name or peer_name.lower() in ("--", "n/a"):
            continue
        rows.append({
            "local_port": local_port.strip(),
            "peer_name": peer_name.strip(),
            "peer_port": peer_port.strip(),
        })
    # 去重
    seen: set[tuple[str, str, str]] = set()
    result: list[dict] = []
    for r in rows:
        key = (r["local_port"], r["peer_name"], r["peer_port"])
        if key not in seen:
            seen.add(key)
            result.append(r)
    return result


def _match_device(db: Session, name: str, ip: str = "") -> Device | None:
    """按名称（忽略大小写/域名后缀）或管理 IP 匹配资产。"""
    candidates = db.query(Device).filter(Device.deleted == False).all()  # noqa: E712
    needle = name.strip().lower().split(".")[0]
    for d in candidates:
        if needle and (d.name.lower() == needle or d.name.lower().split(".")[0] == needle):
            return d
    if ip:
        for d in candidates:
            if d.mgmt_ip == ip:
                return d
    return None


def _commands(vendor: str) -> list[str]:
    if vendor == "h3c":
        return ["display lldp neighbor-information list", "display lldp neighbor brief"]
    return ["display lldp neighbor brief"]


def _sync_status(device_id: int, status: str, error: str = "") -> None:
    """把拓扑采集的连接结果写回台账。

    之前拓扑采集失败只返回错误、不改设备状态，资源管理里仍显示"在线"，
    同一台设备在两个页面显示两种状态，运维会被误导。
    """
    try:
        from app.modules.asset.discovery import _write_status
        _write_status(device_id, status, error)
    except Exception:
        pass


async def _collect_one(device_id: int) -> dict:
    """采集单台设备的 LLDP 邻居并覆盖其 LLDP 链路。"""
    with db_session() as db:
        d = db.query(Device).filter(Device.id == device_id, Device.deleted == False).first()
        if not d:
            return {"ok": False, "device_id": device_id, "error": "设备不存在"}
        if not d.credential_id:
            return {"ok": False, "device_id": device_id, "error": "设备未绑定 SSH 凭证"}
        cred = db.query(__import__("app.modules.cred.models", fromlist=["Credential"]).Credential).filter(
            __import__("app.modules.cred.models", fromlist=["Credential"]).Credential.id == d.credential_id
        ).first()
        if not cred:
            return {"ok": False, "device_id": device_id, "error": "凭证不存在"}
        try:
            password = decrypt(cred.password_enc, settings.MASTER_KEY)
            enable = decrypt(cred.enable_enc, settings.MASTER_KEY)
        except Exception as exc:
            return {"ok": False, "device_id": device_id, "error": f"凭证解密失败：{exc}"}
        name, host, vendor = d.name, d.mgmt_ip, d.vendor
        port, timeout, retries, username = cred.ssh_port, cred.timeout, cred.retries, cred.username

    driver = make_driver(vendor, None)
    try:
        connected = await driver.connect(
            host, username, password, port,
            timeout=timeout, retries=retries, enable_password=enable,
        )
        if not connected:
            err = getattr(driver, "last_error", "") or "SSH 连接失败"
            _sync_status(device_id, "offline", err)
            return {"ok": False, "device_id": device_id, "error": err}
        rows: list[dict] = []
        seen: set[tuple[str, str, str]] = set()
        for cmd in _commands(vendor):
            res = await driver.run(cmd, timeout=timeout)
            for r in parse_lldp(res.output or ""):
                key = (r["local_port"], r["peer_name"], r["peer_port"])
                if key in seen:
                    continue
                seen.add(key)
                rows.append(r)
        # 覆盖该设备的 LLDP 链路，保留手工链路
        with db_session() as db:
            db.query(TopoLink).filter(
                TopoLink.local_device_id == device_id,
                TopoLink.source == "lldp", TopoLink.deleted == False,  # noqa: E712
            ).delete(synchronize_session=False)
            for r in rows:
                peer = _match_device(db, r["peer_name"])
                # 过滤自环：邻居匹配到本设备则跳过（Mock 回显固定时会出现）
                if peer and peer.id == device_id:
                    continue
                db.add(TopoLink(
                    local_device_id=device_id,
                    local_port=r["local_port"],
                    peer_device_id=peer.id if peer else None,
                    peer_port=r["peer_port"],
                    peer_name=peer.name if peer else r["peer_name"],
                    peer_ip=peer.mgmt_ip if peer else "",
                    source="lldp",
                    status="up",
                    note=f"采集时间 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                ))
            d = db.query(Device).filter(Device.id == device_id).first()
            if d:
                d.online = "online"
                d.last_check_at = datetime.now()
                d.last_error = ""
            db.commit()
        return {"ok": True, "device_id": device_id, "device": name, "count": len(rows)}
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
        _sync_status(device_id, "error", err)
        return {"ok": False, "device_id": device_id, "error": err}
    finally:
        try:
            await driver.close()
        except Exception:
            pass


def collect_devices(device_ids: list[int]) -> list[dict]:
    """同步批量采集（供 API 后台线程调用）。"""
    results: list[dict] = []

    async def runner():
        for did in device_ids:
            try:
                results.append(await _collect_one(did))
            except Exception as exc:
                results.append({"ok": False, "device_id": did, "error": str(exc)})

    try:
        asyncio.run(runner())
    except RuntimeError:
        # 已在事件循环中（如测试客户端），退回独立线程
        import threading
        box: dict = {}

        def worker():
            try:
                asyncio.run(runner())
            finally:
                box["done"] = True

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=120)
    return results


def schedule_collect(device_ids: list[int]) -> None:
    if not device_ids:
        return
    import threading

    def runner():
        try:
            collect_devices(device_ids)
        except Exception:
            # 后台线程异常以前直接 pass，用户点完"采集"什么都没发生也查不到原因
            import logging
            logging.getLogger("ops").exception(f"拓扑采集后台线程异常 device_ids={device_ids}")

    threading.Thread(target=runner, daemon=True, name="topo-lldp").start()


# ---------------- 图谱与编辑 ----------------

def graph(db: Session) -> dict:
    devices = db.query(Device).filter(Device.deleted == False).order_by(Device.id).all()  # noqa: E712
    positions = {p.device_id: p for p in db.query(TopoNodePos).all()}
    nodes = [{
        "id": d.id, "name": d.name, "mgmt_ip": d.mgmt_ip, "role": d.role,
        "vendor": d.vendor, "model": d.model, "online": d.online,
        "managed": d.managed,
        "x": positions[d.id].x if d.id in positions else None,
        "y": positions[d.id].y if d.id in positions else None,
    } for d in devices]

    device_map = {d.id: d for d in devices}
    links = []
    for l in db.query(TopoLink).filter(TopoLink.deleted == False).order_by(TopoLink.id).all():  # noqa: E712
        peer = device_map.get(l.peer_device_id) if l.peer_device_id else None
        links.append({
            "id": l.id, "local_device_id": l.local_device_id, "local_port": l.local_port,
            "peer_device_id": l.peer_device_id, "peer_port": l.peer_port,
            # 已匹配资产时以台账当前名称/IP 为准，避免改名后显示旧值
            "peer_name": peer.name if peer else l.peer_name,
            "peer_ip": peer.mgmt_ip if peer else l.peer_ip,
            "source": l.source, "status": l.status, "note": l.note,
        })
    return {
        "nodes": nodes, "links": links,
        "stats": {
            "devices": len(nodes),
            "managed": sum(1 for n in nodes if n["managed"]),
            "links": len(links),
            "lldp_links": sum(1 for l in links if l["source"] == "lldp"),
            "manual_links": sum(1 for l in links if l["source"] == "manual"),
        },
    }


def save_positions(db: Session, items: list[dict]) -> int:
    count = 0
    for item in items:
        did = item.get("device_id")
        if did is None:
            continue
        try:
            did = int(did)
        except (TypeError, ValueError):
            continue
        pos = db.query(TopoNodePos).filter(TopoNodePos.device_id == did).first()
        if not pos:
            pos = TopoNodePos(device_id=did)
            db.add(pos)
        pos.x = float(item.get("x", 0) or 0)
        pos.y = float(item.get("y", 0) or 0)
        count += 1
    db.commit()
    return count


def reset_positions(db: Session) -> int:
    n = db.query(TopoNodePos).count()
    db.query(TopoNodePos).delete(synchronize_session=False)
    db.commit()
    return n


def add_link(db: Session, data: dict) -> TopoLink:
    local = int(data.get("local_device_id") or 0)
    if not local:
        raise BizError(NOT_FOUND, "请选择本端设备")
    peer = data.get("peer_device_id")
    peer = int(peer) if peer else None
    peer_name = str(data.get("peer_name") or "")
    peer_ip = str(data.get("peer_ip") or "")
    # 选了对端设备时，自动补全名称/IP，避免链路显示空白
    if peer:
        pd = db.query(Device).filter(Device.id == peer, Device.deleted == False).first()  # noqa: E712
        if pd:
            peer_name = peer_name or pd.name
            peer_ip = peer_ip or pd.mgmt_ip
    link = TopoLink(
        local_device_id=local,
        local_port=str(data.get("local_port") or ""),
        peer_device_id=peer,
        peer_port=str(data.get("peer_port") or ""),
        peer_name=peer_name,
        peer_ip=peer_ip,
        source="manual", status=str(data.get("status") or "up"),
        note=str(data.get("note") or ""),
    )
    db.add(link)
    db.commit()
    db.refresh(link)
    return link


def delete_link(db: Session, link_id: int) -> None:
    link = db.query(TopoLink).filter(TopoLink.id == link_id, TopoLink.deleted == False).first()  # noqa: E712
    if not link:
        raise BizError(NOT_FOUND, "链路不存在")
    link.deleted = True
    db.commit()


def clear_links(db: Session, source: str = "") -> int:
    q = db.query(TopoLink).filter(TopoLink.deleted == False)  # noqa: E712
    if source:
        q = q.filter(TopoLink.source == source)
    items = q.all()
    for l in items:
        l.deleted = True
    db.commit()
    return len(items)
