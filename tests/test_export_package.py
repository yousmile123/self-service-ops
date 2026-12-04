"""巡检/备份下载包回归：ZIP 打包 + 文件名时间戳。

需求背景：
1. 巡检结果除了 Excel，还要能下 ZIP —— 每台设备一个纯文本，内容和配置备份的文本一样可读。
2. 设备文本按「设备名_日期.txt」命名（如 sw1_20261204.txt）；ZIP/Excel 包名带批次与时间。

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_export_package.py
"""
from __future__ import annotations

import io
import os
import re
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_export_package.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "true"
os.environ["DRIVER_MODE"] = "mock"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

failures: list[str] = []
STAMP = re.compile(r"\d{8}-\d{6}")
# 设备文本：设备名_YYYYMMDD.txt，同设备同日多份时补 _2 序号
DAYFILE = re.compile(r"_\d{8}(_\d+)?\.txt$")


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"{'OK  ' if cond else 'FAIL'} {label}" + (f"  {detail}" if detail else ""))
    if not cond:
        failures.append(f"{label}: {detail}")


def disposition_name(resp) -> str:
    """取 Content-Disposition 里的真实文件名（优先 filename*）。"""
    disp = resp.headers.get("content-disposition", "")
    m = re.search(r"filename\*=UTF-8''([^;]+)", disp)
    return unquote(m.group(1)) if m else ""


def wait_job(c, h, url: str, tries: int = 80) -> dict:
    detail = {}
    for _ in range(tries):
        detail = c.get(url, headers=h).json()["data"]
        if detail.get("status") not in ("pending", "running"):
            break
        time.sleep(0.15)
    return detail


def main() -> int:
    with TestClient(app) as c:
        login = c.post("/api/auth/login", json={"username": "admin", "password": "Admin@123456"})
        h = {"Authorization": "Bearer " + login.json()["data"]["token"]}
        check("登录", login.status_code == 200, login.text[:120])

        devices = c.get("/api/assets?size=200", headers=h).json()["data"]["items"]
        check("设备清单可用", len(devices) >= 2, f"{len(devices)} 台")
        target = devices[:2]
        names = {d["name"] for d in target}

        # ---------------- 备份：ZIP 打包 ----------------
        r = c.post("/api/backup/backup", headers=h, json={
            "device_ids": [d["id"] for d in target],
            "item_ids": ["running", "version"],
            "concurrency": 4,
        })
        check("提交备份作业", r.status_code == 202, r.text[:140])
        job_id = r.json()["data"]["job_id"]
        detail = wait_job(c, h, f"/api/backup/jobs/{job_id}")
        check("备份作业结束", detail["status"] in ("success", "partial"), detail["status"])

        zb = c.get(f"/api/backup/jobs/{job_id}/export-zip", headers=h)
        check("备份 ZIP 下载", zb.status_code == 200 and len(zb.content) > 0, str(len(zb.content)))
        zh_name = disposition_name(zb)
        check("备份 ZIP 中文名带批次", "配置备份" in zh_name and f"批次{job_id}" in zh_name, zh_name)
        check("备份 ZIP 文件名带时间戳", bool(STAMP.search(zh_name)), zh_name)

        with zipfile.ZipFile(io.BytesIO(zb.content)) as zf:
            inside = zf.namelist()
            check("ZIP 含汇总文件", any(n.startswith("00-备份汇总_") for n in inside), str(inside[:3]))
            device_files = [n for n in inside if not n.startswith("00-")]
            check("每台设备一个文本", len(device_files) == len(target), str(device_files))
            check("设备文件名为 设备名_日期", all(DAYFILE.search(n) for n in device_files),
                  str(device_files))
            check("设备名出现在文件名里", all(any(d["name"] in n for n in device_files) for d in target),
                  str(device_files))
            sample = zf.read(device_files[0]).decode("utf-8")
            check("文本内容为配置正文", "=====" in sample or "version" in sample.lower(), sample[:60])
            summary = zf.read(next(n for n in inside if n.startswith("00-"))).decode("utf-8")
            check("汇总列出设备", all(d["name"] in summary for d in target), summary[:80])

        # 单快照下载：文件名带快照采集时间
        snaps = c.get(f"/api/backup/snapshots?job_id={job_id}", headers=h).json()["data"]["items"]
        check("快照已生成", len(snaps) >= 1, f"{len(snaps)} 份")
        ds = c.get(f"/api/backup/snapshots/{snaps[0]['id']}/export", headers=h)
        single = disposition_name(ds)
        check("单快照文件名带日期", bool(DAYFILE.search(single)), single)
        check("单快照文件名不带 backup_ 前缀", not single.startswith("backup_"), single)
        check("单快照文件名含设备名", snaps[0]["device_name"] in single, single)

        # 批次 Excel：文件名带时间
        ex = c.get(f"/api/backup/export?job_id={job_id}", headers=h)
        check("备份 Excel 下载", ex.status_code == 200 and len(ex.content) > 0, str(len(ex.content)))
        check("备份 Excel 名带时间戳", bool(STAMP.search(disposition_name(ex))), disposition_name(ex))

        # ---------------- 巡检：Excel + ZIP ----------------
        items = c.get("/api/inspect/items", headers=h).json()["data"]
        ri = c.post("/api/inspect/runs", headers=h, json={
            "device_ids": [d["id"] for d in target],
            "item_ids": [items[0]["id"], items[1]["id"]],
            "concurrency": 4,
        })
        check("提交巡检批次", ri.status_code in (200, 202), ri.text[:140])
        run_id = ri.json()["data"]["run_id"] if "run_id" in ri.json()["data"] else ri.json()["data"]["job_id"]
        run = wait_job(c, h, f"/api/inspect/runs/{run_id}")
        check("巡检批次结束", run["status"] in ("success", "partial", "failed"), run["status"])

        xi = c.get(f"/api/inspect/runs/{run_id}/export", headers=h)
        check("巡检 Excel 下载", xi.status_code == 200 and len(xi.content) > 0, str(len(xi.content)))
        check("巡检 Excel 名带时间戳", bool(STAMP.search(disposition_name(xi))), disposition_name(xi))

        zi = c.get(f"/api/inspect/runs/{run_id}/export-zip", headers=h)
        check("巡检 ZIP 下载", zi.status_code == 200 and len(zi.content) > 0, str(len(zi.content)))
        izh = disposition_name(zi)
        check("巡检 ZIP 名含批次与时间", f"批次{run_id}" in izh and bool(STAMP.search(izh)), izh)

        with zipfile.ZipFile(io.BytesIO(zi.content)) as zf:
            inside = zf.namelist()
            check("巡检 ZIP 只含设备文本", not any(n.startswith("00-") for n in inside), str(inside))
            dev_files = list(inside)
            check("巡检每台设备一个文本", len(dev_files) == len(target), str(dev_files))
            check("巡检文件名为 设备名_日期", all(DAYFILE.search(n) for n in dev_files), str(dev_files))
            text = zf.read(dev_files[0]).decode("utf-8")
            # 纯回显：只有设备输出，不能掺平台的标题/判定/时间等文案
            check("巡检文本是设备回显",
                  "CPU Usage" in text or "Interface" in text, text[:80])
            noise = [k for k in ("巡检批次", "实测值", "判定说明", "原始回显", "设备名称",
                                 "本次结论", "=====", "====") if k in text]
            check("巡检文本无平台文案", not noise, str(noise))
            check("巡检文本无缩进改写", not text.startswith("    "), text[:20])
            check("设备名出现在文件名里", all(any(d["name"] in n for n in dev_files) for d in target),
                  str(dev_files))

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
