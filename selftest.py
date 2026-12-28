"""打包后自检：走一遍真实界面接口。用法：防AI水印 --selftest 结果.txt 图片。数据全写在临时文件夹，不碰用户的档案"""
import hashlib, io, json, tempfile, threading, traceback, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path


def run(out, pic):
    import os; os.environ["NO_OPEN"] = "1"
    import app, compat, evidence, mark
    log = []; say = lambda *a: (log.append(" ".join(map(str, a))), Path(out).write_text("\n".join(log), "utf8"))
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
            t = Path(t) / "中文 路径"; t.mkdir(); evidence.DIR = t / "档案"; app.OUT = t / "成品"; app.PROOF = t / "证据"
            srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H); threading.Thread(target=srv.serve_forever, daemon=True).start(); u = f"http://127.0.0.1:{srv.server_port}"
            def post(p, b, raw=False):
                b = b if isinstance(b, bytes) else json.dumps(b).encode(); r = urllib.request.urlopen(urllib.request.Request(u + p, b, {"X-Key": app.KEY, "X-Name": "a.png"}), timeout=300).read()
                return r if raw else json.loads(r)
            page = urllib.request.urlopen(f"{u}/?k={app.KEY}").read().decode(); assert "最强防护水印" in page
            data = Path(pic).read_bytes(); say("字体", {k: Path(v[0]).name for k, v in mark.FONTS.items()}); say("主体", mark.subject(mark.load(io.BytesIO(data))[0]))
            i = post("/open", data)["id"]; assert post("/check", data)["text"].startswith("你还没有登记")
            for n, o in {"均衡": {}, "隐纹": dict(material="隐纹", density=70, size=25, angle=10, bend=25)}.items():
                o = {"text": "@小明", **o}; assert post("/preview", {"id": i, "o": o}, True)[:2] == b"\xff\xd8"
                r = post("/export", {"id": i, "o": o}); say(n, "导出提醒：", r["warn"] or "无"); assert not r["warn"], r["warn"]
                im = mark.Image.open(r["path"]).convert("RGB"); im.thumbnail((900, 900)); im.save(Path(out).with_name(f"{n}.jpg"), quality=90)
                b = io.BytesIO(); im.resize((im.width * 7 // 10, im.height * 7 // 10)).save(b, "JPEG", quality=70); c = post("/check", b.getvalue())
                say(c["text"].replace("\n", " | ")); assert "✅" in c["text"] and "\n可信时间戳" in c["text"]
            q = Path(post("/bundle", {"id": c["id"], "url": ""})["path"]); say("证据包", sorted(x.name for x in q.iterdir())); assert (q / "证据报告.html").exists()
            d = next(evidence.DIR.iterdir()); assert not evidence.verify_time((d / "登记.json").read_bytes() + b" ", d / "时间戳.tsr"); say("改动后时间戳失效：对")
            assert "没有对上" in post("/check", _other())["text"]; say("无关图不误报：对")
        say("全部通过"); return 0
    except Exception: say(traceback.format_exc()); return 1


def _other():
    import cv2, numpy as np
    b = np.random.default_rng(3).integers(0, 255, (40, 60, 3), np.uint8); return cv2.imencode(".png", cv2.resize(b, (900, 600), interpolation=cv2.INTER_CUBIC))[1].tobytes()
