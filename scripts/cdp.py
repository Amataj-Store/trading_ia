"""Cliente CDP mínimo para probar OroDesk en Edge headless.

Uso:
    python scripts/cdp.py goto http://127.0.0.1:8800
    python scripts/cdp.py eval "@archivo.js"
    python scripts/cdp.py shot shots/prueba.png 1440 900
    python scripts/cdp.py errors
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import urllib.request
from pathlib import Path

import websockets

CDP_HTTP = "http://127.0.0.1:9222"

ERROR_HOOK = r"""
window.__errors = [];
window.addEventListener('error', (e) => {
  window.__errors.push({type:'error', message: String(e.message || e.error), source: e.filename, line: e.lineno, col: e.colno});
});
window.addEventListener('unhandledrejection', (e) => {
  const r = e.reason;
  window.__errors.push({type:'rejection', message: String(r && (r.stack || r.message || r))});
});
(() => {
  const orig = console.error;
  console.error = (...args) => {
    try { window.__errors.push({type:'console', message: args.map((a) => String(a && (a.stack || a.message || a))).join(' ')}); } catch {}
    orig.apply(console, args);
  };
})();
"""


class Page:
    def __init__(self, ws):
        self.ws = ws
        self._id = 0

    async def close(self):
        try:
            await self.ws.close()
        except Exception:
            pass

    async def cmd(self, method: str, **params):
        self._id += 1
        mid = self._id
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            raw = await self.ws.recv()
            msg = json.loads(raw)
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    async def eval(self, expression: str, await_promise: bool = True):
        r = await self.cmd(
            "Runtime.evaluate",
            expression=expression,
            awaitPromise=await_promise,
            returnByValue=True,
            userGesture=True,
        )
        if r.get("exceptionDetails"):
            d = r["exceptionDetails"]
            text = d.get("exception", {}).get("description") or d.get("text")
            raise RuntimeError(f"JS: {text}")
        return r.get("result", {}).get("value")

    async def wait_js(self, expression: str, timeout: float = 30, interval: float = 0.2):
        start = asyncio.get_event_loop().time()
        last = None
        while asyncio.get_event_loop().time() - start < timeout:
            try:
                last = await self.eval(expression, await_promise=True)
                if last:
                    return last
            except Exception as e:
                last = str(e)
            await asyncio.sleep(interval)
        raise TimeoutError(f"wait_js: {expression} (último: {last})")

    async def goto(self, url: str):
        await self.cmd("Page.addScriptToEvaluateOnNewDocument", source=ERROR_HOOK)
        await self.cmd("Page.navigate", url=url)
        await self.wait_js("document.readyState === 'complete'", 40)

    async def reload(self):
        await self.cmd("Page.addScriptToEvaluateOnNewDocument", source=ERROR_HOOK)
        await self.cmd("Page.reload", ignoreCache=True)
        await self.wait_js("document.readyState === 'complete'", 40)

    async def hook(self):
        await self.eval(ERROR_HOOK)

    async def shot(self, path: str, width: int | None = None, height: int | None = None, full: bool = False):
        if width:
            await self.cmd(
                "Emulation.setDeviceMetricsOverride",
                width=width,
                height=height or 900,
                deviceScaleFactor=1,
                mobile=False,
            )
        r = await self.cmd("Page.captureScreenshot", format="png", captureBeyondViewport=full)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(base64.b64decode(r["data"]))
        return path

    async def errors(self):
        try:
            return await self.eval("window.__errors || []") or []
        except Exception:
            return []


async def open_page() -> Page:
    data = await asyncio.to_thread(lambda: json.load(urllib.request.urlopen(CDP_HTTP + "/json", timeout=5)))
    pages = [t for t in data if t.get("type") == "page"]
    if not pages:
        raise RuntimeError("No hay pestañas de página en Edge CDP")
    target = (
        next((t for t in pages if "127.0.0.1:8800" in (t.get("url") or "")), None)
        or next((t for t in pages if (t.get("url") or "") == "about:blank"), None)
        or pages[0]
    )
    ws = await websockets.connect(target["webSocketDebuggerUrl"], max_size=64 * 1024 * 1024)
    page = Page(ws)
    # En pestaña de fondo Chrome frena los timers (1/min) y los scripts con
    # await se quedan colgados. Traer al frente + foco emulado.
    try:
        await page.cmd("Page.bringToFront")
        await page.cmd("Emulation.setFocusEmulationEnabled", enabled=True)
    except Exception:
        pass
    width = int(os.environ.get("CDP_W", "1440"))
    height = int(os.environ.get("CDP_H", "900"))
    await page.cmd(
        "Emulation.setDeviceMetricsOverride",
        width=width,
        height=height,
        deviceScaleFactor=1,
        mobile=False,
    )
    return page


async def _main(argv: list[str]):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if len(argv) < 2:
        print(__doc__)
        return
    p = await open_page()
    try:
        cmd = argv[1]
        if cmd == "goto":
            await p.goto(argv[2])
            print(json.dumps({"ok": True, "url": await p.eval("location.href")}, ensure_ascii=False))
        elif cmd == "reload":
            await p.reload()
            print(json.dumps({"ok": True}))
        elif cmd == "eval":
            script = argv[2]
            if script.startswith("@"):
                script = Path(script[1:]).read_text(encoding="utf-8")
            out = await p.eval(script)
            print(json.dumps(out, ensure_ascii=False, indent=2))
        elif cmd == "wait":
            out = await p.wait_js(argv[2], float(argv[3]) if len(argv) > 3 else 30)
            print(json.dumps({"ok": True, "value": out}, ensure_ascii=False))
        elif cmd == "shot":
            width = int(argv[3]) if len(argv) > 3 else None
            height = int(argv[4]) if len(argv) > 4 else None
            print(await p.shot(argv[2], width, height))
        elif cmd == "hook":
            await p.hook()
            print(json.dumps({"ok": True}))
        elif cmd == "errors":
            print(json.dumps(await p.errors(), ensure_ascii=False, indent=2))
        else:
            print(f"Comando desconocido: {cmd}")
    finally:
        await p.close()


if __name__ == "__main__":
    asyncio.run(_main(sys.argv))
