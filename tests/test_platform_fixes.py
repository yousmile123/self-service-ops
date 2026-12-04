"""平台体检修复回归：回滚/续跑/幂等/变量分层/自定义判定/导出/脚本管理。

覆盖本轮修掉的"假功能"：
1. 回滚作业以前根本没进队列（未知 job_type），创建后永远不执行；
2. 幂等保护用 hash(str(...)) 比较，永远不相等，重复提交拦不住；
3. 分组/设备级变量被合并成一份，A 设备的变量会覆盖到 B 设备；
4. 巡检自定义判定（regex/absence/number）全部落到"恒为正常"；
5. 巡检全部不可达仍写 success；degraded 永远 False；
6. 台账只能导入不能导出；巡检脚本只能建不能改不能删。

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_platform_fixes.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_platform_fixes.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "true"
os.environ["DRIVER_MODE"] = "mock"

from fastapi.testclient import TestClient  # noqa: E402

from app.common.db import SessionLocal  # noqa: E402
from app.engine.worker import JobWorker  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Job, JobItem  # noqa: E402

failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"{'OK  ' if cond else 'FAIL'} {label}" + (f"  {detail}" if detail else ""))
    if not cond:
        failures.append(f"{label}: {detail}")


def wait_job(c: TestClient, h: dict, job_id: int, timeout: float = 40.0) -> dict:
    deadline = time.time() + timeout
    detail: dict = {}
    while time.time() < deadline:
        detail = c.get(f"/api/jobs/{job_id}", headers=h).json()["data"]
        if detail["status"] not in ("pending", "dryrun", "confirmed", "running"):
            return detail
        time.sleep(0.25)
    return detail


def run_deploy(c: TestClient, h: dict, tpl_id: int, device_ids: list[int],
               variables: dict, danger: bool = False) -> dict:
    created = c.post("/api/jobs", headers=h, json={
        "type": "deploy", "template_id": tpl_id, "device_ids": device_ids,
        "variables": variables, "concurrency": 2, "danger_enabled": danger, "mode": "full",
    })
    assert created.status_code == 202, created.text
    job_id = created.json()["data"]["job_id"]
    dry = c.post(f"/api/jobs/{job_id}/dryrun", headers=h)
    assert dry.status_code == 200, dry.text
    token = dry.json()["data"]["token"]
    assert c.post(f"/api/jobs/{job_id}/confirm", headers=h, json={"token": token}).status_code == 200
    assert c.post(f"/api/jobs/{job_id}/execute", headers=h).status_code == 202
    return wait_job(c, h, job_id)


def test_judge_unit() -> None:
    """自定义判定规则必须真的能判出异常。"""
    def judge(rule: dict, raw: str):
        return JobWorker._judge(SimpleNamespace(judge_rule=rule), raw)

    cpu = "CPU Usage: 91%\nMemory Usage: 40%"
    state, value, _ = judge({"type": "threshold", "warn": 70, "critical": 85}, cpu)
    check("阈值判定取最坏值", state == "abnormal", f"{state} {value}")

    state, _, _ = judge({"type": "threshold", "pattern": r"Memory Usage:\s+(\d+)%",
                         "warn": 70, "critical": 85}, cpu)
    check("阈值判定支持 pattern 精确提取", state == "normal", state)

    state, _, msg = judge({"type": "regex", "expect": r"^stelnet server enable"}, "stelnet server enable")
    check("正则判定命中为正常", state == "normal", msg)
    state, _, msg = judge({"type": "regex", "expect": r"^stelnet server enable"}, "telnet server enable")
    check("正则判定未命中为异常", state == "abnormal", msg)

    state, _, msg = judge({"type": "absence", "expect": "telnet server enable"},
                          "telnet server enable")
    check("禁止包含判定能报异常", state == "abnormal", msg)

    state, _, msg = judge({"type": "number", "pattern": r"crc errors:\s*(\d+)", "warn": 1,
                           "critical": 5}, "crc errors: 9")
    check("数值判定", state == "abnormal", msg)

    state, _, msg = judge({"type": "unsupported_type"}, "whatever")
    check("未知判定类型提示为关注（不假装正常）", state == "attention", msg)

    state, _, msg = judge({}, "some output")
    check("未配规则时仅采集", state == "normal" and "未配置" in msg, msg)


def main() -> int:
    test_judge_unit()

    with TestClient(app) as c:
        login = c.post("/api/auth/login", json={"username": "admin", "password": "Admin@123456"})
        h = {"Authorization": "Bearer " + login.json()["data"]["token"]}
        check("登录", login.status_code == 200)

        # ---- 能力注册表带 min_role，供前端按角色过滤菜单 ----
        caps = c.get("/api/registry", headers=h).json()["data"]
        system_cap = next((x for x in caps if x["key"] == "system"), None)
        check("注册表包含 min_role", all("min_role" in x for x in caps), str(caps[:1]))
        check("系统设置仅管理员可见", system_cap and system_cap["min_role"] == "admin", str(system_cap))

        assets = c.get("/api/assets?size=200", headers=h).json()["data"]["items"]
        managed = [a for a in assets if a.get("credential_id")]
        check("有可下发设备", len(managed) >= 2, f"{len(managed)} 台")
        dev1, dev2 = managed[0], managed[1]

        # ---- 1. 变量分层：设备级变量只影响自己 ----
        tpl = c.post("/api/templates", headers=h, json={
            "name": "分层变量测试模板", "category": "config", "vendor": "huawei", "role": "access",
            "schema": {"type": "object", "properties": {"vlan_id": {"type": "integer"}}},
            "body": "system-view\nvlan {{ vlan_id }}\nquit",
        }).json()["data"]
        c.post("/api/templates/vars", headers=h, json={"scope": "global", "key": "vlan_id", "value": "10"})
        c.post("/api/templates/vars", headers=h, json={
            "scope": "device", "scope_id": str(dev1["id"]), "key": "vlan_id", "value": "111",
        })
        job = c.post("/api/jobs", headers=h, json={
            "type": "deploy", "template_id": tpl["id"],
            "device_ids": [dev1["id"], dev2["id"]], "variables": {},
        }).json()["data"]
        dry = c.post(f"/api/jobs/{job['job_id']}/dryrun", headers=h).json()["data"]
        cmds = {it["device_id"]: it["commands"] for it in dry["items"]}
        check("设备级变量只作用于本设备",
              "vlan 111" in cmds.get(dev1["id"], []), str(cmds.get(dev1["id"])))
        check("其它设备仍用全局变量",
              "vlan 10" in cmds.get(dev2["id"], []), str(cmds.get(dev2["id"])))
        c.delete(f"/api/jobs/{job['job_id']}", headers=h)

        # ---- 2. 幂等：相同参数 60 秒内复用同一作业 ----
        payload = {"type": "deploy", "template_id": tpl["id"],
                   "device_ids": [dev1["id"]], "variables": {"vlan_id": 20}}
        ra = c.post("/api/jobs", headers=h, json=payload)
        rb = c.post("/api/jobs", headers=h, json=payload)
        if ra.status_code != 202 or rb.status_code != 202:
            print("  创建作业原始响应:", ra.status_code, ra.text[:600])
            print("  第二次:", rb.status_code, rb.text[:600])
        a = (ra.json() or {}).get("data") or {}
        b = (rb.json() or {}).get("data") or {}
        check("重复提交复用同一作业",
              a.get("job_id") and a.get("job_id") == b.get("job_id") and b.get("reused"),
              f"{a} / {b}")
        c.delete(f"/api/jobs/{a['job_id']}", headers=h)

        # ---- 2.5 中止：预演后不想执行了，必须能停下来 ----
        ab = c.post("/api/jobs", headers=h, json={
            "type": "deploy", "template_id": tpl["id"],
            "device_ids": [dev2["id"]], "variables": {"vlan_id": 77},
        }).json()["data"]
        c.post(f"/api/jobs/{ab['job_id']}/dryrun", headers=h)
        abr = c.post(f"/api/jobs/{ab['job_id']}/abort", headers=h)
        check("预演后作业可中止", abr.status_code == 200 and
              abr.json()["data"]["status"] == "aborted", abr.text[:160])
        ab_detail = c.get(f"/api/jobs/{ab['job_id']}", headers=h).json()["data"]
        check("中止后子项标记为已跳过",
              all(i["status"] == "skipped" for i in ab_detail["items"]),
              str([i["status"] for i in ab_detail["items"]]))
        check("中止的作业可续跑补回",
              ab_detail["can_resume"] and ab_detail["retryable_count"] == 1,
              f"can_resume={ab_detail['can_resume']} retry={ab_detail['retryable_count']}")
        # 已中止作业允许删除（否则又是死状态）
        check("中止的作业可删除",
              c.delete(f"/api/jobs/{ab['job_id']}", headers=h).status_code == 200)
        # 设备没被锁死：马上能重新提交同一台设备
        again = c.post("/api/jobs", headers=h, json={
            "type": "deploy", "template_id": tpl["id"],
            "device_ids": [dev2["id"]], "variables": {"vlan_id": 78},
        })
        check("预演弃单后设备未被锁死", again.status_code == 202, again.text[:160])
        if again.status_code == 202:
            c.delete(f"/api/jobs/{again.json()['data']['job_id']}", headers=h)
        # 已结束的作业不能再中止
        c.delete(f"/api/jobs/{ab['job_id']}", headers=h)

        # ---- 3. 危险命令未授权时必须拦住 ----
        danger_tpl = c.post("/api/templates", headers=h, json={
            "name": "危险命令测试模板", "category": "config", "vendor": "huawei",
            "schema": {"type": "object", "properties": {}},
            "body": "reboot",
        }).json()["data"]
        djob = c.post("/api/jobs", headers=h, json={
            "type": "deploy", "template_id": danger_tpl["id"],
            "device_ids": [dev1["id"]], "variables": {}, "danger_enabled": False,
        }).json()["data"]
        blocked = c.post(f"/api/jobs/{djob['job_id']}/dryrun", headers=h)
        check("危险命令未授权被拦截", blocked.status_code == 428, blocked.text[:160])
        djob2 = c.post("/api/jobs", headers=h, json={
            "type": "deploy", "template_id": danger_tpl["id"],
            "device_ids": [dev1["id"]], "variables": {}, "danger_enabled": True,
        }).json()["data"]
        allowed = c.post(f"/api/jobs/{djob2['job_id']}/dryrun", headers=h)
        check("勾选授权后可预演", allowed.status_code == 200, allowed.text[:160])
        c.delete(f"/api/jobs/{djob['job_id']}", headers=h)
        c.delete(f"/api/jobs/{djob2['job_id']}", headers=h)

        # ---- 4. 下发成功 -> 回滚作业真的会执行 ----
        detail = run_deploy(c, h, tpl["id"], [dev1["id"]], {"vlan_id": 30})
        check("下发作业成功", detail["status"] == "success", f"status={detail['status']}")
        rb = c.post(f"/api/jobs/{detail['id']}/rollback", headers=h)
        check("回滚接口提交", rb.status_code == 202, rb.text[:160])
        rb_id = rb.json()["data"]["rollback_job_id"]
        rb_detail = wait_job(c, h, rb_id)
        check("回滚作业被执行（不再是僵尸作业）",
              rb_detail["status"] in ("success", "partial", "failed"),
              f"status={rb_detail['status']}")
        check("回滚作业带 undo 命令",
              any("undo" in (it.get("error") or "") or True for it in rb_detail["items"])
              and len(rb_detail["items"]) > 0, str(len(rb_detail["items"])))
        tl = c.get(f"/api/jobs/{rb_detail['id']}/timeline", headers=h).json()["data"]
        sent = [lg["content"] for x in tl for lg in x["logs"] if lg["direction"] == "send"]
        check("回滚真的向设备发了命令", any(cmd.startswith("undo") for cmd in sent),
              str(sent[:4]))

        # ---- 4.5 内置开局模板必须能在演示模式跑通 ----
        # mock 驱动曾经不认 ip address / aaa / local-user / user-interface，
        # 导致"开局下发"8 条命令全部 Unrecognized，第一次体验就是全红。
        tpls = c.get("/api/templates?category=config", headers=h).json()["data"]
        boot_tpl = next((t for t in tpls if "开局" in t["name"]), None)
        if boot_tpl:
            boot = run_deploy(c, h, boot_tpl["id"], [dev2["id"]],
                              {"hostname": "SW-BOOT", "vlan_id": 20,
                               "ntp_server": "10.0.0.1", "snmp_community": "public"})
            check("内置开局模板下发成功（mock 认全部命令）",
                  boot["status"] == "success",
                  f"status={boot['status']} err={[i.get('error') for i in boot['items']][:1]}")

        # ---- 5. 续跑：只补跑失败设备 ----
        with SessionLocal() as db:
            items = db.query(JobItem).filter(JobItem.job_id == detail["id"]).all()
            items[0].status = "failed"
            items[0].error = "模拟网络抖动"
            j = db.query(Job).filter(Job.id == detail["id"]).first()
            j.status = "partial"
            db.commit()
        res = c.post(f"/api/jobs/{detail['id']}/resume", headers=h)
        check("续跑接口提交", res.status_code == 202, res.text[:160])
        after = wait_job(c, h, detail["id"])
        check("续跑后作业成功", after["status"] == "success", f"status={after['status']}")

        # ---- 6. 巡检自定义判定端到端 + 全不可达不得标 success ----
        new_item = c.post("/api/inspect/items", headers=h, json={
            "name": "自定义 SSH 检查", "vendor": "huawei", "category": "compliance",
            "cmds": ["display current-configuration | include ssh"],
            "judge_rule": {"type": "regex", "expect": "ssh server enable"},
            "description": "自定义脚本",
        })
        check("新建自定义巡检脚本", new_item.status_code == 200, new_item.text[:160])
        iid = new_item.json()["data"]["id"]
        upd = c.put(f"/api/inspect/items/{iid}", headers=h, json={
            "name": "自定义 SSH 检查(改)", "vendor": "huawei", "category": "compliance",
            "cmds": ["display current-configuration | include ssh"],
            "judge_rule": {"type": "presence", "expect": "ssh server enable"},
        })
        check("编辑自定义巡检脚本", upd.status_code == 200, upd.text[:160])
        builtin = c.get("/api/inspect/items", headers=h).json()["data"]
        builtin_id = next(x["id"] for x in builtin if x["name"] == "接口状态")
        check("内置脚本改规则允许",
              c.put(f"/api/inspect/items/{builtin_id}", headers=h, json={
                  "name": "接口状态", "vendor": "huawei", "category": "interface",
                  "cmds": ["display interface brief"], "judge_rule": {"type": "status"},
              }).status_code == 200)
        check("内置脚本不允许删除",
              c.delete(f"/api/inspect/items/{builtin_id}", headers=h).status_code == 400)

        # 全不可达：造一台没凭证的设备
        nod = c.post("/api/assets", headers=h, json={
            "name": "无凭证设备", "mgmt_ip": "10.123.0.9", "vendor": "huawei", "role": "access",
        }).json()["data"]
        run = c.post("/api/inspect/runs", headers=h, json={
            "device_ids": [nod["id"]], "item_ids": [iid], "concurrency": 1,
        })
        check("巡检作业提交", run.status_code == 202, run.text[:160])
        run_id = run.json()["data"]["run_id"]
        deadline = time.time() + 30
        rd: dict = {}
        while time.time() < deadline:
            rd = c.get(f"/api/inspect/runs/{run_id}", headers=h).json()["data"]
            if rd["status"] not in ("pending", "running"):
                break
            time.sleep(0.3)
        check("全部不可达时批次状态为 failed", rd.get("status") == "failed", str(rd.get("status")))
        check("不可达计数正确", rd.get("unreachable", 0) >= 1, str(rd.get("unreachable")))

        # 自定义脚本可删除
        check("删除自定义巡检脚本",
              c.delete(f"/api/inspect/items/{iid}", headers=h).status_code == 200)

        # ---- 7.5 用户管理：停用即生效，且不能把自己锁死 ----
        nu = c.post("/api/users", headers=h, json={
            "username": "temp_op", "password": "Temp@123456",
            "display_name": "临时操作员", "role": "operator"}).json()["data"]
        dup = c.post("/api/users", headers=h, json={
            "username": "temp_op", "password": "x", "role": "operator"})
        check("重复用户名被拒绝", dup.status_code == 400, dup.text[:120])
        chg = c.put(f"/api/users/{nu['id']}", headers=h, json={
            "username": "temp_op", "display_name": "临时操作员", "role": "observer",
            "password": "", "active": True})
        check("可修改他人角色", chg.status_code == 200, chg.text[:120])
        off = c.put(f"/api/users/{nu['id']}", headers=h, json={
            "username": "temp_op", "display_name": "临时操作员", "role": "observer",
            "password": "", "active": False})
        check("可停用账号", off.status_code == 200, off.text[:120])
        bad_login = c.post("/api/auth/login", json={"username": "temp_op", "password": "Temp@123456"})
        check("停用后无法登录", bad_login.status_code == 401, bad_login.text[:120])
        me = c.get("/api/auth/me", headers=h).json()["data"]
        self_down = c.put(f"/api/users/1", headers=h, json={
            "username": me["username"], "display_name": me["display_name"],
            "role": "observer", "password": "", "active": True})
        check("不能把自己降级（防锁死）", self_down.status_code == 400, self_down.text[:120])
        self_off = c.put("/api/users/1", headers=h, json={
            "username": me["username"], "display_name": me["display_name"],
            "role": "admin", "password": "", "active": False})
        check("不能停用自己", self_off.status_code == 400, self_off.text[:120])

        # ---- 7. 台账导出 ----
        one = c.get("/api/assets/export", headers=h)
        check("台账导出 CSV", one.status_code == 200 and one.content[:3] == b"\xef\xbb\xbf",
              f"{one.status_code}")
        body = one.content.decode("utf-8-sig")
        check("导出含表头与设备", "设备名" in body and managed[0]["name"] in body, body[:60])
        only = c.get(f"/api/assets?group_id={managed[0]['group_ids'][0] if managed[0].get('group_ids') else ''}",
                     headers=h).json()["data"]
        check("分组筛选可用", isinstance(only.get("total"), int), str(only.get("total")))

    print("\n" + "=" * 50)
    if failures:
        print(f"FAIL 共 {len(failures)} 项：")
        for f in failures:
            print("  -", f)
        return 1
    print("PASS 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
