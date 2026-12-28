"""登记、画面指纹比对、可信时间戳、侵权证据包。全部存在本机 档案/，只有时间戳会把一串哈希发给 DigiCert。"""
import base64, datetime, hashlib, html, io, json, threading, urllib.request
from functools import lru_cache
from pathlib import Path
import cv2, numpy as np
from PIL import Image, ImageOps
import compat, mark

DIR = compat.DATA / "档案"
TSA = ["http://timestamp.digicert.com", "http://timestamp.sectigo.com"]
_lock = threading.Lock()
now = lambda: datetime.datetime.now().astimezone().isoformat(timespec="seconds")
sha = lambda b: hashlib.sha256(b).hexdigest()


def stamp_time(blob, dst):
    """RFC 3161 可信时间戳。只发送 blob 的 SHA256。成功返回时间文字"""
    q = bytes.fromhex("30390201013031300d060960864801650304020105000420") + hashlib.sha256(blob).digest() + bytes.fromhex("0101ff")
    for u in TSA:
        try:
            r = urllib.request.Request(u, q, {"Content-Type": "application/timestamp-query", "User-Agent": "timestamp-client"})
            dst.write_bytes(urllib.request.urlopen(r, timeout=8).read())
            if t := verify_time(blob, dst): return t
        except Exception: pass
        dst.unlink(missing_ok=True); dst.with_name("证书链.pem").unlink(missing_ok=True)
    return ""


def verify_time(blob, tsr):
    """用系统根证书验证时间戳；内容被改过就验证不过"""
    if not tsr.exists(): return ""
    chain = tsr.with_name("证书链.pem")
    f = {"t.tsr": tsr.read_bytes()}; run = lambda *a, **k: compat.openssl(f, *a, **k)
    if not chain.exists():
        chain.write_bytes(run("pkcs7", "-inform", "DER", "-print_certs", input=run("ts", "-reply", "-in", "t.tsr", "-token_out")))
    f["c.pem"] = chain.read_bytes()
    if b"Verification: OK" not in run("ts", "-verify", "-digest", sha(blob), "-in", "t.tsr", "-CAfile", "ca.pem", "-untrusted", "c.pem"): return ""
    for l in run("ts", "-reply", "-in", "t.tsr", "-text").decode("utf8", "replace").splitlines():
        if l.startswith("Time stamp:"):
            t = datetime.datetime.strptime(l[11:].strip().replace(" GMT", "").split(".")[0], "%b %d %H:%M:%S %Y") if "." not in l else None
            return t.replace(tzinfo=datetime.timezone.utc).astimezone().isoformat(timespec="seconds") if t else l[11:].strip()
    return ""


def feats(im):
    g = im.convert("L"); g.thumbnail((900, 900)); k, d = cv2.SIFT_create(1500, contrastThreshold=.02).detectAndCompute(np.asarray(g), None)
    if d is None: return np.zeros((0, 2), np.float32), np.zeros((0, 128), np.float32)
    d = np.sqrt(d / (d.sum(1, keepdims=True) + 1e-7))
    return np.float32([p.pt for p in k]), d.astype(np.float32)


def record(code, raw, name, clean, out, o):
    """登记一张作品，返回需要提醒用户的话"""
    d = DIR / code; d.mkdir(parents=True, exist_ok=True); th = clean.copy(); th.thumbnail((1200, 1200)); th.save(d / "原图小样.jpg", quality=88)
    for n, im in (("指纹.npz", clean), ("成品指纹.npz", Image.open(out))):
        pts, des = feats(im); np.savez_compressed(d / n, pts=pts, des=(des * 255).astype(np.uint8))
    m = {"编号": code, "版权人": (o["owner"] or o["text"]).strip().lstrip("@"), "水印文字": o["text"], "登记时间": now(), "原图文件名": name,
         "原图SHA256": sha(raw), "原图尺寸": list(clean.size), "成品": str(out), "成品SHA256": sha(Path(out).read_bytes()), "需要时间戳": bool(o["stamp"]), "原图小样SHA256": sha((d / "原图小样.jpg").read_bytes())}
    blob = json.dumps(m, ensure_ascii=False, indent=1).encode(); (d / "登记.json").write_bytes(blob)
    if o["stamp"] and not stamp_time(blob, d / "时间戳.tsr"): return ["时间戳没办成（没联网？），登记还在，以后可以补"]
    return []


def retry_stamps():
    """给之前没联网的登记补时间戳"""
    n = 0
    for p in DIR.glob("*/登记.json"):
        if not (p.parent / "时间戳.tsr").exists() and json.loads(p.read_bytes()).get("需要时间戳") and stamp_time(p.read_bytes(), p.parent / "时间戳.tsr"): n += 1
    return n


@lru_cache(4000)
def _finger(p):
    z = np.load(p); return z["pts"], z["des"].astype(np.float32) / 255


def same_picture(im, H, c):
    """按对应关系把可疑图对齐到登记的原图，比画面本身（不看水印花纹），返回相关度 -1~1"""
    ref = Image.open(DIR / c / "原图小样.jpg").convert("L"); ref.thumbnail((900, 900)); g = im.convert("L"); g.thumbnail((900, 900))
    r = np.asarray(ref, np.float32); h, w = r.shape; size = (w, h)
    a = cv2.warpAffine(np.asarray(g, np.float32), H, size); m = cv2.warpAffine(np.ones(g.size[::-1], np.float32), H, size) > .99
    if m.mean() < .03: return 0
    m = m.astype(np.float32); sg = min(h, w) * .012; W = cv2.GaussianBlur(m, (0, 0), sg) + 1e-3
    A, B = cv2.GaussianBlur(a * m, (0, 0), sg) / W, cv2.GaussianBlur(r * m, (0, 0), sg) / W; k = m > 0
    return float(np.corrcoef(A[k], B[k])[0, 1]) if A[k].std() > 2 and B[k].std() > 2 else 0


def compare(a, b):
    """两组指纹里位置关系也对得上的点数、占比、对应关系"""
    if min(len(a[0]), len(b[0])) < 12: return 0, 0, None
    m = cv2.BFMatcher(cv2.NORM_L2).knnMatch(a[1], b[1], k=2)
    g = [x[0] for x in m if len(x) == 2 and x[0].distance < .78 * x[1].distance]
    if len(g) < 12: return 0, 0, None
    A, B = a[0][[x.queryIdx for x in g]], b[0][[x.trainIdx for x in g]]
    H, ok = cv2.estimateAffinePartial2D(A, B, method=cv2.RANSAC, ransacReprojThreshold=6, maxIters=3000)
    if H is None or not .12 < float(np.hypot(H[0, 0], H[1, 0])) < 8: return 0, 0, None
    ok = ok.ravel() > 0
    return len({tuple(np.round(p)) for p in B[ok]}), float(ok.mean()), H


def check(raw):
    """查一张可疑图。返回 text / code / how"""
    im = mark.load(io.BytesIO(raw))[0]; known = {p.parent.name for p in DIR.glob("*/登记.json")}
    if not known: return {"text": "你还没有登记过作品，先导出一张再来查。", "code": ""}
    code = mark.find(im, known=known); how, n = [], 0
    if code: how.append("读到隐形编号")
    todo = [code] if code else sorted(known); ims = [im, ImageOps.mirror(im)]; fs = [feats(x) for x in ims]; best = (0, "", 0, 0)
    for c in todo:
        for f, need in ((DIR / c / "指纹.npz", 25), (DIR / c / "成品指纹.npz", 60)):  # 成品里有水印字，不同作品会互相像，门槛更高
            if not f.exists(): continue
            for flip, x in enumerate(fs):
                k, r, H = compare(x, _finger(str(f)))
                if k < 14 or k <= best[0]: continue
                cc = same_picture(ims[flip], H, c)       # 指纹少的，画面必须更像才算
                if cc > (.7 if k >= need and r > .25 or k >= need * 1.8 else .9): best = (k, c, flip, cc)
    if best[0]: n = best[0]; code = code or best[1]; how.append(f"画面指纹对上 {n} 处、画面相似度 {best[3]:.0%}" + ("（对方做了左右翻转）" if best[2] else ""))
    if not code and (code := mark.find(im, deep=True, known=known)): how.append("读到隐形编号（图被裁剪过）")
    if not code: return {"text": "没有对上你登记过的作品。\n只能认出用本软件导出过的图；如果整张被重画得面目全非，也可能认不出。", "code": ""}
    blob = (DIR / code / "登记.json").read_bytes(); m = json.loads(blob); t = verify_time(blob, DIR / code / "时间戳.tsr")
    sure = "✅ 是你的图" if "读到隐形编号" in how[0] or n >= 60 and best[3] > .9 else "⚠️ 很可能是你的图，请肉眼再对一下"
    return {"text": f"{sure}\n{'；'.join(how)}\n原图：{m['原图文件名']}\n登记：{m['登记时间'][:16].replace('T', ' ')}" + (f"\n可信时间戳：{t[:16].replace('T', ' ')}" if t else "\n没有可信时间戳"), "code": code, "how": how}


def bundle(raw, name, code, how, url, outdir):
    """生成侵权证据包文件夹"""
    d = DIR / code; blob = (d / "登记.json").read_bytes(); m = json.loads(blob); t = verify_time(blob, d / "时间戳.tsr"); at = now()
    q = outdir / f"侵权证据_{Path(m['原图文件名']).stem}_{at[:19].replace(':', '').replace('T', '_')}"; q.mkdir(parents=True)
    bad = "被指侵权图" + (Path(name).suffix.lower() or ".jpg"); (q / bad).write_bytes(raw)
    for f in ("登记.json", "时间戳.tsr", "证书链.pem", "原图小样.jpg"):
        if (d / f).exists(): (q / f).write_bytes((d / f).read_bytes())
    im = mark.load(io.BytesIO(raw))[0]; im.thumbnail((1000, 1000)); b = io.BytesIO(); im.save(b, "JPEG", quality=88)
    e = html.escape; pic = lambda x: "data:image/jpeg;base64," + base64.b64encode(x).decode()
    rows = [("作品版权人", m["版权人"]), ("作品编号", code), ("原图文件名", m["原图文件名"]), ("原图 SHA256", m["原图SHA256"]), ("本机登记时间", m["登记时间"]),
            ("可信时间戳", t + "（RFC 3161，证书链验证通过）" if t else "无"), ("比对结果", "；".join(how)), ("侵权链接", url or "（请补填）"), ("取证时间", at), ("侵权图 SHA256", sha(raw))]
    letter = f"""您好：

我是图片作品「{Path(m['原图文件名']).stem}」的著作权人 {m['版权人']}。{('该链接：' + url) if url else '贵平台用户（链接：＿＿＿＿）'} 未经我许可使用了上述作品。

作品已于 {(t or m['登记时间'])[:16].replace('T', ' ')} 登记{'并取得可信时间戳' if t else ''}。经比对，被投诉图片与我的作品一致：{'；'.join(how)}。证据见附件。

该行为涉嫌侵犯我依据《中华人民共和国著作权法》享有的信息网络传播权等权利。若图中水印或署名系被故意删除、改变，还涉嫌违反该法第五十三条关于权利管理信息的规定。请依据《信息网络传播权保护条例》及时删除或断开链接。

我保证以上陈述真实，并愿承担相应法律责任。

权利人：{m['版权人']}
联系方式：＿＿＿＿
日期：{at[:10]}
"""
    (q / "投诉信.txt").write_text(letter, "utf8")
    (q / "证据报告.html").write_text(f"""<!doctype html><meta charset="utf-8"><title>侵权证据报告</title><style>body{{font:15px/1.7 "PingFang SC","Microsoft YaHei",sans-serif;max-width:960px;margin:32px auto;padding:0 20px;color:#1b211e;background:#fff}}.p{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}img{{width:100%}}figure{{margin:0}}table{{width:100%;border-collapse:collapse;margin:20px 0}}td{{border:1px solid #cdd4d0;padding:7px 10px;overflow-wrap:anywhere}}td:first-child{{width:130px;color:#55605a}}pre{{white-space:pre-wrap;font:inherit;border:1px solid #cdd4d0;padding:16px}}</style>
<h1>侵权证据报告</h1><div class="p"><figure><img src="{pic((d / '原图小样.jpg').read_bytes())}"><figcaption>我的原作（小样）</figcaption></figure><figure><img src="{pic(b.getvalue())}"><figcaption>被指侵权图</figcaption></figure></div>
<table>{''.join(f'<tr><td>{e(k)}<td>{e(str(v))}' for k, v in rows)}</table><h2>投诉信</h2><pre>{e(letter)}</pre>
<h2>怎么核验</h2><p>原图的 SHA256 应与上表一致，所以请保留没改过的原图文件。时间戳核验命令：<br><code>openssl ts -verify -data 登记.json -in 时间戳.tsr -untrusted 证书链.pem -CAfile /etc/ssl/cert.pem</code></p>
<p>时间戳证明这份登记在该时刻已经存在，不等于版权登记证书，也不单独证明作者身份。金额较大或准备起诉时，请另做版权登记，并对侵权页面做公证或司法认可的电子取证。</p>""", "utf8")
    return q
