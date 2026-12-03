"""本地启动器：读取 .env 到环境变量后启动 Uvicorn。

Windows 一键脚本与手动 python serve.py 都走这里，确保 .env 生效。
"""
from __future__ import annotations

import os
from pathlib import Path

BASE = Path(__file__).resolve().parent


def load_env(path: Path) -> None:
    """极简 .env 解析：KEY=VALUE，忽略注释与空行。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        # 不对已存在的环境变量覆盖（外部传入优先）
        os.environ.setdefault(key, value)


def main() -> None:
    load_env(BASE / ".env")
    import uvicorn

    host = os.getenv("SERVER_HOST", "127.0.0.1")
    port = int(os.getenv("SERVER_PORT", "8000"))
    print(f"启动 {host}:{port}  DRIVER_MODE={os.getenv('DRIVER_MODE', 'mock')}")
    uvicorn.run("app.main:app", host=host, port=port, workers=1)


if __name__ == "__main__":
    main()
