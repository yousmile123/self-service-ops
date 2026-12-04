"""用 Edge headless + CDP 截图核对页面（独立临时 profile，不碰用户浏览器）。"""
import asyncio, base64, json, os, subprocess, sys, tempfile, time
import urllib.request

import websockets

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
BASE = "http://127.0.0.1:8000"
PORT = 9333


async def cdp(ws, mid, method, params=None):
    await ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    while True:
        msg = json.loads(await ws.recv())
        if msg.get("id") == mid:
            return msg


async def main():
    token = sys.argv[1]
    shots = json.loads(sys.argv[2])  # [[name, hash, js_before_shot], ...]
    profile = tempfile.mkdtemp(prefix="edge-shot-")
    proc = subprocess.Popen([
        EDGE, "--headless=new", f"--remote-debugging-port={PORT}",
        f"--user-data-dir={profile}", "--window-size=1600,1000",
        "--disable-gpu", "--no-first-run", "--no-default-browser-check",
        "about:blank",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws_url = None
        for _ in range(40):
            try:
                data = json.loads(urllib.request.urlopen(
                    f"http://127.0.0.1:{PORT}/json").read())
                pages = [t for t in data if t["type"] == "page"]
                if pages:
                    ws_url = pages[0]["webSocketDebuggerUrl"]
                    break
            except Exception:
                pass
            time.sleep(0.25)
        if not ws_url:
            print("CDP 未就绪"); return 1

        async with websockets.connect(ws_url, max_size=40 * 1024 * 1024) as ws:
            await cdp(ws, 1, "Page.enable")
            await cdp(ws, 2, "Runtime.enable")
            await cdp(ws, 3, "Emulation.setDeviceMetricsOverride",
                      {"width": 1600, "height": 1000, "deviceScaleFactor": 1, "mobile": False})
            # 先到同源页面，才能写 localStorage
            await cdp(ws, 4, "Page.navigate", {"url": BASE + "/"})
            await asyncio.sleep(2.0)
            await cdp(ws, 5, "Runtime.evaluate", {
                "expression": f"localStorage.setItem('ops_token', {json.dumps(token)})"})
            mid = 100
            for name, frag, js in shots:
                # 只改 hash 不会重新加载页面，Pinia store 仍是首次初始化时的空 token，
                # 于是 role 为空、按钮被判成"非管理员"。带一次性 query 强制整页加载。
                hash_part = frag if frag.startswith("#") else "#/" + frag
                await cdp(ws, mid, "Page.navigate",
                          {"url": f"{BASE}/?_={int(time.time() * 1000)}{hash_part}"}); mid += 1
                await asyncio.sleep(2.6)
                if js:
                    # js 以 "LOG:" 开头时打印求值结果（便于核对 DOM），并支持 await Promise
                    log = js.startswith("LOG:")
                    expr = js[4:] if log else js
                    r = await cdp(ws, mid, "Runtime.evaluate", {
                        "expression": expr, "awaitPromise": True, "returnByValue": True})
                    mid += 1
                    if log:
                        print(f"[{name}]", json.dumps(
                            r.get("result", {}).get("result", {}).get("value"),
                            ensure_ascii=False)[:1200])
                    await asyncio.sleep(1.6)
                res = await cdp(ws, mid, "Page.captureScreenshot", {"format": "png"}); mid += 1
                path = os.path.join(tempfile.gettempdir(), f"shot-{name}.png")
                with open(path, "wb") as f:
                    f.write(base64.b64decode(res["result"]["data"]))
                print("saved", path)
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()


sys.exit(asyncio.run(main()))
