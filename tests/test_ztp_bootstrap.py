"""快速开局闭环回归测试：内置开局数据、规则匹配、令牌拉配置、幂等与不复活。

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_ztp_bootstrap.py

使用临时数据库，且 SEED_DEMO=false，验证开局能力不依赖演示开关。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_ztp_bootstrap.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "false"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.common.db import SessionLocal  # noqa: E402
from app.models import Template, ZtpRule  # noqa: E402
from app.modules.ztp.builtins import seed_builtin_ztp  # noqa: E402

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    print(f"{'OK  ' if condition else 'FAIL'} {label}" + (f"  {detail}" if detail else ""))
    if not condition:
        failures.append(f"{label}: {detail}")


def main() -> int:
    with TestClient(app) as c:
        login = c.post("/api/auth/login", json={"username": "admin", "password": "Admin@123456"})
        h = {"Authorization": "Bearer " + login.json()["data"]["token"]}
        check("登录", login.status_code == 200)

        db = SessionLocal()
        tpl = db.query(Template).filter(Template.name == "交换机开局基础配置").first()
        check("SEED_DEMO=false 仍有开局模板", tpl is not None)
        rules = db.query(ZtpRule).all()
        check("SEED_DEMO=false 仍有默认规则", len(rules) == 1, f"{len(rules)} 条")
        if rules:
            check("默认规则匹配序列号前缀",
                  rules[0].match_type == "serial_prefix" and rules[0].match_value == "210235A")
            check("默认规则绑定开局模板", rules[0].template_id == (tpl.id if tpl else -1))
        db.close()

        tpls = c.get("/api/templates", headers=h).json()["data"]
        check("开局模板在模板中心可见", any(t["name"] == "交换机开局基础配置" for t in tpls))
        api_rules = c.get("/api/ztp/rules", headers=h).json()["data"]
        check("规则接口可用", len(api_rules) == 1)

        boot = c.post("/api/ztp/bootstrap", json={
            "serial": "210235A9ZTP001", "mac": "00:11:22:33:44:55", "model": "S5735-24T4S",
        })
        data = boot.json()["data"]
        check("回连接口 200", boot.status_code == 200)
        check("序列号命中规则", data.get("matched") is True, str(data.get("message")))
        check("签发一次性令牌", bool(data.get("bootstrap_token")))
        check("返回配置拉取地址", bool(data.get("config_url")))

        cfg = c.get(data["config_url"])
        text = cfg.text
        check("配置拉取 200", cfg.status_code == 200)
        check("配置含主机名渲染", "sysname 210235A9ZTP001" in text, repr(text[:120]))
        check("配置含管理 VLAN", "vlan batch 10" in text)
        check("配置含 SSH 加固", "stelnet server enable" in text)
        check("配置含 NTP 默认值", "ntp-service unicast-server 10.0.0.1" in text)
        check("配置以 return 结尾", text.rstrip().endswith("return"))

        recs = c.get("/api/ztp/bootstraps", headers=h).json()["data"]
        check("引导记录状态为已拉取", recs and recs[0]["status"] == "pulled")

        miss = c.post("/api/ztp/bootstrap", json={
            "serial": "UNKNOWN-0001", "mac": "aa:bb:cc:dd:ee:ff", "model": "UNKNOWN",
        }).json()["data"]
        check("未命中规则转人工", miss.get("matched") is False)
        check("未命中时提示人工开局", "人工" in miss.get("message", ""))

        before = SessionLocal()
        n_rule = before.query(ZtpRule).count()
        n_tpl = before.query(Template).count()
        before.close()
        added = seed_builtin_ztp(SessionLocal())
        after = SessionLocal()
        check("种子幂等不重复建规则", after.query(ZtpRule).count() == n_rule)
        check("种子幂等不重复建模板", after.query(Template).count() == n_tpl)
        after.close()

        soft = SessionLocal()
        target = soft.query(Template).filter(Template.name == "交换机开局基础配置").first()
        target.active = False
        soft.commit()
        soft.close()
        seed_builtin_ztp(SessionLocal())
        gone = SessionLocal()
        same = gone.query(Template).filter(Template.name == "交换机开局基础配置").all()
        check("软删除开局模板不复活", len(same) == 1 and same[0].active is False)
        gone.close()

    print("\n=== 失败项 ===", failures if failures else "无")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
