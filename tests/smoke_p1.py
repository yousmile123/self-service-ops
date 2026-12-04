"""P1 能力冒烟测试：合规基线比对 + ZTP DHCP 引导 + P0 回归。

运行（在项目根目录）：
    .venv/Scripts/python.exe tests/smoke_p1.py

注意：使用系统临时目录中的独立数据库，绝不删除开发/生产环境的 data/ops.db。
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_smoke_p1.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
# 冒烟测试需要内置基线/ZTP 规则，临时库中开启种子数据
os.environ["SEED_DEMO"] = "true"
# 测试必须固定驱动模式，不能继承开发者本机 .env（可能是 ssh 连真实设备）
os.environ["DRIVER_MODE"] = "mock"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    print(f"{'OK  ' if condition else 'FAIL'} {label}" + (f"  {detail}" if detail else ""))
    if not condition:
        failures.append(f"{label}: {detail}")


def main() -> int:
    with TestClient(app) as c:
        login = c.post("/api/auth/login", json={"username": "admin", "password": "Admin@123456"})
        check("登录", login.status_code == 200)
        h = {"Authorization": "Bearer " + login.json()["data"]["token"]}

        # --- 全接口冒烟 ---
        urls = [
            "/api/health", "/api/config", "/api/auth/me", "/api/registry",
            "/api/assets", "/api/assets/stats", "/api/assets/groups",
            "/api/credentials", "/api/templates", "/api/templates/vars",
            "/api/jobs", "/api/inspect/items", "/api/inspect/templates", "/api/inspect/runs",
            "/api/backup/snapshots", "/api/ztp/rules", "/api/ztp/bootstraps",
            "/api/notify/channels", "/api/users", "/api/audit-logs",
            "/api/compliance/baselines", "/api/compliance/rules", "/api/compliance/runs",
        ]
        for url in urls:
            r = c.get(url, headers=h)
            check(f"GET {url}", r.status_code == 200 and r.json().get("code") == 0,
                  "" if r.status_code == 200 else r.text[:100])

        # --- 合规基线比对闭环 ---
        baselines = c.get("/api/compliance/baselines", headers=h).json()["data"]
        check("内置基线", len(baselines) >= 2, f"{len(baselines)} 套")
        rules = c.get(f"/api/compliance/rules?baseline_id={baselines[0]['id']}", headers=h).json()["data"]
        check("内置规则", len(rules) >= 5, f"{len(rules)} 条")
        submitted = c.post("/api/compliance/runs", headers=h, json={
            "baseline_id": baselines[0]["id"], "device_ids": [1, 2], "concurrency": 5,
        })
        check("提交比对", submitted.status_code == 202)
        run_id = submitted.json()["data"]["run_id"]
        detail = {}
        for _ in range(80):
            time.sleep(0.2)
            detail = c.get(f"/api/compliance/runs/{run_id}", headers=h).json()["data"]
            if detail["status"] == "success":
                break
        check("比对完成", detail.get("status") == "success")
        check("比对结果落行", len(detail.get("results", [])) == 14,
              f"{len(detail.get('results', []))} 条（2 设备 × 7 规则）")
        check("存在不合规项", detail.get("failed", 0) > 0, f"failed={detail.get('failed')}")
        report = c.post(f"/api/compliance/runs/{run_id}/report", headers=h)
        check("合规 HTML 报告", report.status_code == 200 and Path(report.json()["data"]["path"]).exists())

        # --- ZTP DHCP 引导 ---
        for fmt, filename in (("isc", "dhcpd.conf"), ("windows", "ztp-dhcp.ps1"), ("dnsmasq", "ztp-dnsmasq.conf")):
            r = c.post("/api/ztp/dhcp/render", headers=h, json={
                "format": fmt, "platform_url": "http://10.0.0.10:8000", "server_ip": "10.0.0.10",
                "bindings": [{"name": "SW-01", "mac": "00:11:22:33:44:55", "ip": "10.0.0.51"}],
            })
            data = r.json()["data"]
            check(f"DHCP {fmt} 生成", r.status_code == 200 and data["filename"] == filename
                  and "66" in data["content"] and "67" in data["content"])
        dl = c.get("/api/ztp/dhcp/download?format=windows", headers=h)
        check("DHCP 脚本下载", dl.status_code == 200 and "ztp-dhcp.ps1" in dl.headers.get("content-disposition", ""))
        for target in ("python", "vrp", "comware"):
            r = c.get(f"/api/ztp/dhcp/script?target={target}", headers=h)
            check(f"设备脚本 {target}", r.status_code == 200 and len(r.json()["data"]["content"]) > 200)

        boot = c.post("/api/ztp/bootstrap", json={
            "serial": "210235A9", "mac": "00:11:22:33:44:55", "model": "S5735-24T4S",
        })
        check("上电回连匹配规则", boot.status_code == 200 and boot.json()["data"]["matched"] is True)
        config_url = boot.json()["data"]["config_url"]
        cfg = c.get(config_url)
        check("配置拉取", cfg.status_code == 200 and "sysname" in cfg.text and "return" in cfg.text)
        recs = c.get("/api/ztp/bootstraps", headers=h).json()["data"]
        check("引导记录状态", recs and recs[0]["status"] == "pulled")

        # --- P0 回归：下发 + 巡检 ---
        # 内置模板会先占用 ID，按名称找开局配置模板，不硬编码 ID
        config_tpls = c.get("/api/templates?category=config", headers=h).json()["data"]
        deploy_tpl = next((t for t in config_tpls if "开局" in t["name"]), config_tpls[0])
        deployed = c.post("/api/jobs", headers=h, json={
            "template_id": deploy_tpl["id"], "device_ids": [1, 2],
            "variables": {"hostname": "SW-REG", "vlan_id": "20", "ntp_server": "10.0.0.1"},
            "mode": "full",
        })
        job_id = deployed.json()["data"]["job_id"]
        token = c.post(f"/api/jobs/{job_id}/dryrun", headers=h).json()["data"]["token"]
        c.post(f"/api/jobs/{job_id}/confirm", headers=h, json={"token": token})
        c.post(f"/api/jobs/{job_id}/execute", headers=h)
        job = {}
        for _ in range(80):
            time.sleep(0.2)
            job = c.get(f"/api/jobs/{job_id}", headers=h).json()["data"]
            if job["status"] in ("success", "partial", "failed"):
                break
        check("P0 下发回归", job.get("status") == "success", f"status={job.get('status')}")

        c.post("/api/inspect/runs", headers=h, json={"tpl_id": 1, "device_ids": [1, 2], "concurrency": 5})
        runs = []
        for _ in range(80):
            time.sleep(0.2)
            runs = c.get("/api/inspect/runs", headers=h).json()["data"]["items"]
            if runs and runs[0]["status"] in ("success", "partial"):
                break
        check("P0 巡检回归", bool(runs) and runs[0]["status"] in ("success", "partial"))

    print("\n=== 失败项 ===", failures if failures else "无")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
