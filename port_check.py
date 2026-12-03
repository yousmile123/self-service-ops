"""端口检测：判断 8000 端口状态，供 start-windows.bat 决策。

退出码约定：
  0 = 端口空闲，可以启动
  2 = 被其他程序占用，需用户处理
  3 = 本平台已在运行，直接打开浏览器即可（不算错误）
"""
from __future__ import annotations

import socket
import sys
import urllib.request


def probe_health() -> bool:
    """探测 8000 上是不是本平台（/api/health 返回 code=0 且 status=up）。"""
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/api/health", timeout=2) as resp:
            import json
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("code") == 0 and data.get("data", {}).get("status") == "up"
    except Exception:
        return False


def main() -> None:
    s = socket.socket()
    s.settimeout(0.5)
    try:
        s.connect(("127.0.0.1", 8000))
    except OSError:
        print("[OK] Port 8000 is free.")
        sys.exit(0)
    finally:
        s.close()

    if probe_health():
        print("[INFO] Platform is ALREADY running on port 8000.")
        sys.exit(3)

    print("[WARN] Port 8000 is occupied by another program.")
    sys.exit(2)


if __name__ == "__main__":
    main()
