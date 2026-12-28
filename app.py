"""本机界面：只监听 127.0.0.1，图片不上传。"""
import hashlib, io, json, os, secrets, socketserver, subprocess, sys, threading, time, traceback
if __name__ == "__main__" and sys.platform == "darwin" and getattr(sys, "frozen", False) and len(sys.argv) == 1:
    # Mac 打包版：双击后另起一个后台进程就退出，否则关掉窗口后系统以为软件还开着，再双击没反应
    subprocess.Popen([sys.executable, "--serve"], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); os._exit(0)
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import compat, evidence, mark
OUT = compat.PICTURES / "水印成品"; PROOF = compat.DOCUMENTS / "侵权证据"
KEY = secrets.token_urlsafe(24); FILES, LOGOS, SUS = {}, {}, {}; last = [time.time()]; busy = threading.Lock()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, body, kind="application/json", code=200):
        if not isinstance(body, bytes): body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body)
    def ok(self): return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"
    def do_GET(self):
        if not self.ok() or self.path != "/?k=" + KEY: return self.send({"error": "请从 App 打开"}, code=403)
        last[0] = time.time()
        self.send((HERE / "ui.html").read_text("utf8").replace("__KEY__", KEY).replace("__INFO__", json.dumps(
            {"fonts": list(mark.FONTS), "materials": mark.MATERIALS, "default": mark.DEFAULT, "covers": mark.COVERS}, ensure_ascii=False)).encode(), "text/html; charset=utf-8")
    def do_POST(self):
        if not self.ok() or not secrets.compare_digest(self.headers.get("X-Key", ""), KEY): return self.send({"error": "拒绝"}, code=403)
        last[0] = time.time(); raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        try: self.route(raw)
        except BrokenPipeError: pass
        except Exception as e: traceback.print_exc(); self.send({"error": f"{e}"}, code=500)
        last[0] = time.time()
    def route(self, raw):
        p = self.path; name = Path(unquote(self.headers.get("X-Name", "图片"))).name
        if p == "/ping": return self.send({})
        if p == "/open":
            try: im, _ = mark.load(io.BytesIO(raw))
            except Exception: return self.send({"error": f"{name} 打不开，不是支持的图片格式"}, code=400)
            size = im.size; im.thumbnail((1300, 1300)); i = secrets.token_hex(6); FILES[i] = (raw, name, im, mark.subject(im))
            return self.send({"id": i, "name": name, "size": size})
        if p == "/logo":
            i = secrets.token_hex(6); im = mark.Image.open(io.BytesIO(raw)).convert("RGBA"); im.thumbnail((1600, 1600)); LOGOS[i] = im; return self.send({"id": i})
        if p == "/font":
            mark.MYFONTS.mkdir(parents=True, exist_ok=True); q = mark.MYFONTS / name
            if q.suffix.lower() not in (".ttf", ".otf", ".ttc"): raise ValueError("只支持 ttf / otf / ttc 字体")
            mark.ImageFont.truetype(io.BytesIO(raw), 20); q.write_bytes(raw); mark.scan_fonts(); return self.send({"fonts": list(mark.FONTS), "name": q.stem})
        if p == "/check": 
            r = evidence.check(raw); SUS.clear(); i = secrets.token_hex(6)
            if r["code"]: SUS[i] = (raw, name, r)
            return self.send({"text": r["text"], "id": i if r["code"] else ""})
        if p == "/reveal": OUT.mkdir(parents=True, exist_ok=True); compat.open_path(OUT); return self.send({})
        j = json.loads(raw)
        if p == "/close": FILES.pop(j["id"], None); return self.send({})
        if p == "/bundle":
            raw, name, r = SUS[j["id"]]; url = str(j.get("url", "")).strip()[:2000]
            q = evidence.bundle(raw, name, r["code"], r["how"], url, PROOF); compat.open_path(q); return self.send({"path": str(q)})
        data, name, small, boxes = FILES[j["id"]]; o = {**mark.DEFAULT, **j["o"]}; logo = LOGOS.get(o["logo"])
        if p == "/preview":
            im, cover = mark.draw(small, o, logo, boxes); b = io.BytesIO(); im.save(b, "JPEG", quality=90)
            self.send_response(200); self.send_header("Content-Type", "image/jpeg"); self.send_header("X-Cover", f"{cover:.3f}")
            self.send_header("Content-Length", str(b.tell())); self.end_headers(); return self.wfile.write(b.getvalue())
        if p == "/export":
            with busy: q, warn = mark.export(data, name, o, logo, OUT, boxes)
            return self.send({"path": str(q), "warn": warn})
        self.send({"error": "没有这个功能"}, code=404)


class Server(ThreadingHTTPServer):
    allow_reuse_address = sys.platform != "win32"
    def server_bind(self):                      # 标准库会反查 127.0.0.1 的域名，Mac 上新装的软件会因此卡几十秒
        socketserver.TCPServer.server_bind(self); self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


def idle(srv):
    while time.time() - last[0] < 600: time.sleep(20)
    srv.shutdown()


if __name__ == "__main__":
    if sys.stderr is None or "--serve" in sys.argv:   # 双击打开的没有控制台，错误写进日志
        compat.DATA.mkdir(parents=True, exist_ok=True); sys.stdout = sys.stderr = open(compat.DATA / "错误.log", "w", encoding="utf8", buffering=1)
    if "--selftest" in sys.argv: import selftest; sys.exit(selftest.run(*sys.argv[2:]))
    try: srv = Server(("127.0.0.1", 47831), H)   # 固定端口，浏览器才记得住上次的设置
    except OSError: srv = Server(("127.0.0.1", 0), H)
    url = f"http://127.0.0.1:{srv.server_port}/?k={KEY}"
    if os.environ.get("NO_OPEN"): print(url, flush=True)
    else: compat.open_ui(url)
    threading.Thread(target=evidence.retry_stamps, daemon=True).start()
    threading.Thread(target=idle, args=(srv,), daemon=True).start(); srv.serve_forever()
