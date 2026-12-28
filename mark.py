#!/usr/bin/env python3
"""版权水印引擎。界面在 app.py / ui.html。命令行查编号：mark.py 图片..."""
import contextlib, datetime, io, os, secrets, sys, threading, warnings
from functools import lru_cache
from pathlib import Path
warnings.filterwarnings("ignore")
import cv2, numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps
import pillow_heif, compat
pillow_heif.register_heif_opener()

if compat.WIN: FONTS = compat.win_fonts()
else:
  _S = "/System/Library/Fonts/"; _P = _S + "Supplemental/"
  FONTS = {"粗黑": (_S + "Hiragino Sans GB.ttc", 2), "黑体": (_S + "STHeiti Medium.ttc", 0), "粗宋": (_P + "Songti.ttc", 0),
           "圆润英文": (_P + "Arial Rounded Bold.ttf", 0), "花体英文": (_P + "SnellRoundhand.ttc", 2), "时装英文": (_P + "Didot.ttc", 2)}
  for _n, _f, _i in (("圆体", "Yuanti.ttc", 1), ("行楷", "Xingkai.ttc", 0), ("手写", "Hanzipen.ttc", 0), ("娃娃体", "WawaSC-Regular.otf", 0)):
      _g = next(iter(Path("/System/Library/AssetsV2").glob(f"com_apple_MobileAsset_Font*/*/AssetData/{_f}")), None)
      if _g: FONTS[_n] = (str(_g), _i)
MYFONTS = compat.DATA / "我的字体"
def scan_fonts():
    for p in sorted(MYFONTS.glob("*")) if MYFONTS.exists() else []:
        if p.suffix.lower() in (".ttf", ".otf", ".ttc"): FONTS[p.stem] = (str(p), 0)
scan_fonts()
MATERIALS = ["玻璃", "水滴", "冰霜", "镭射", "鎏金", "隐纹"]
COVERS = ["无", "细波纹", "长虹玻璃"]
DEFAULT = dict(text="@我的名字", font="粗黑", material="玻璃", size=12, angle=22, density=50, bend=50, strength=100,
               color="", layout="铺满", cover="长虹玻璃", focus=True, notice=True, owner="",
               limit=2048, pattern=0, stamp=True, hidden=True, logo="", seed=1)


def pick_font(name, text, size):
    """选的字体缺字时自动换粗黑，避免出现方框"""
    for n in (name, "粗黑", "黑体"):
        path, i = FONTS.get(n, FONTS["粗黑"])
        try: f = ImageFont.truetype(path, size, index=i)
        except OSError: continue
        box = bytes(f.getmask("\U0010ffff"))
        if all(c.isspace() or bytes(f.getmask(c)) != box for c in text): return f
    return ImageFont.load_default(size)


def noise(h, w, cells, rng):
    n = rng.normal(size=(cells + 3, cells + 3)).astype(np.float32)
    n /= np.abs(n).max() + 1e-6
    return cv2.resize(n, (w, h), interpolation=cv2.INTER_CUBIC)


def stamp(o, px, logo):
    """一个水印单元（文字或 logo）的黑白图"""
    if logo is not None:
        a = np.asarray(logo.getchannel("A"))
        if a.min() > 250:                       # 没有透明底：按明暗取形
            g = np.asarray(logo.convert("L")); a = 255 - g if g[[0, 0, -1, -1], [0, -1, 0, -1]].mean() > 127 else g
        im = Image.fromarray(a); im = im.crop(im.getbbox() or (0, 0, *im.size))
        k = px * 1.5 / im.height
        return im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.LANCZOS)
    text = o["text"].strip() or "@"
    if o["material"] == "隐纹":                 # 每个字单独歪、单独大小，人照样读，机器认行就乱了
        r = np.random.default_rng([int(o["seed"]), 9, int(o["pattern"])]); lv = int(o["pattern"]) // 6; H = int(px * 1.7); xs, ims = 0, []
        for i, c in enumerate(text):
            f = pick_font(o["font"], text, max(6, int(px * r.uniform(.92, 1.08)))); W = int(f.getlength(c) + px * .5); g = Image.new("L", (W, H))
            ImageDraw.Draw(g).text((W / 2, H / 2), c, font=f, fill=255, anchor="mm", stroke_width=max(1, int(px / 40)), stroke_fill=255)
            g = g.rotate(r.uniform(4, 7 + 3 * lv) * (1 if (i + int(o["seed"])) % 2 else -1), Image.BICUBIC, translate=(0, int(r.uniform(-.04, .04) * (1 + lv) * px))); ims.append((int(xs), g)); xs += W - px * (.42 if c.isascii() else .46)
        im = Image.new("L", (ims[-1][0] + ims[-1][1].width, H))
        for x, g in ims: im.paste(255, (x, 0), g)
        return im.crop(im.getbbox() or (0, 0, *im.size))
    f = pick_font(o["font"], text, max(6, int(px))); sw = max(1, int(px / 45))
    x0, y0, x1, y1 = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox((0, 0), text, font=f, stroke_width=sw)
    im = Image.new("L", (int(x1 - x0) + 2, int(y1 - y0) + 2))
    ImageDraw.Draw(im).text((1 - x0, 1 - y0), text, font=f, fill=255, stroke_width=sw, stroke_fill=255)
    return im


def spots(boxes, h, w):
    """要重点压住的位置：人脸优先（最多 6 张），没有人脸就压主体。返回 (中心x, 中心y, 目标宽度)"""
    b = boxes or {}; fs = sorted(b.get("faces") or [], key=lambda r: -r[2] * r[3])[:6]
    if fs: return [((x + bw / 2) * w, (y + bh / 2) * h, bw * w * 1.7) for x, y, bw, bh in fs if bw * w > min(h, w) * .03]
    ms = sorted(b.get("main") or b.get("animals") or [], key=lambda r: -r[2] * r[3])[:1]
    return [((x + bw / 2) * w, (y + bh / 2) * h, bw * w * .85) for x, y, bw, bh in ms]


def shape_mask(h, w, o, logo, boxes=None):
    """按比例排版，所以预览小图和导出大图的位置一致。"""
    s = min(h, w); rng = np.random.default_rng([int(o["seed"]), 1])
    d = int(np.hypot(h, w) * 1.2); px = s * o["size"] / 100; big = o["layout"] == "单个大字"
    y0 = -px * rng.random(); ang = np.deg2rad(-o["angle"] + (0 if big else rng.uniform(-3, 3)))
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32); xx -= w / 2; yy -= h / 2
    k = s * .10 * o["bend"] / 100; xx = xx + noise(h, w, 2, rng) * k; yy = yy + noise(h, w, 2, rng) * k
    u = np.cos(ang) * xx + np.sin(ang) * yy + d / 2; v = -np.sin(ang) * xx + np.cos(ang) * yy + d / 2
    cv = Image.new("L", (d, d)); at = spots(boxes, h, w) if o["focus"] else []; st = stamp(o, px * (2 if big else 1), logo); taken = []
    if big:
        if st.width > w * .92: st = st.resize((int(w * .92), max(1, int(st.height * w * .92 / st.width))), Image.LANCZOS)
        if at: u += d / 2 - u[int(at[0][1]), int(at[0][0])]; v += d / 2 - v[int(at[0][1]), int(at[0][0])]
        cv.paste(st, ((d - st.width) // 2, (d - st.height) // 2), st)
    else:
        for cx, cy, tw in at:                   # 重点位置先放一个正好压住它的，其余水印避开它，不出现半截字
            i, j = min(h - 1, max(0, int(cy))), min(w - 1, max(0, int(cx))); f = stamp(o, s * .2, logo); z = min(tw / f.width, s * .28 / f.height)
            f = f.resize((max(4, int(f.width * z)), max(4, int(f.height * z))), Image.LANCZOS); x, y = int(u[i, j] - f.width / 2), int(v[i, j] - f.height / 2)
            box = (x - px * .12, y - px * .12, x + f.width + px * .12, y + f.height + px * .12)
            if any(box[0] < t[2] and t[0] < box[2] and box[1] < t[3] and t[1] < box[3] for t in taken): continue
            cv.paste(f, (x, y), f); taken.append(box)
        loose = 1.9 - o["density"] / 100 * 1.5; gx, gy = px * (.35 + loose * .8), px * (.3 + loose * .7); y, row = y0, 0
        while y < d:
            r2 = np.random.default_rng([int(o["seed"]), 2, row]); row += 1; x = -r2.random() * (st.width + gx)
            while x < d:
                yj = y + r2.uniform(-.1, .1) * px
                hit = next((t for t in taken if x < t[2] and t[0] < x + st.width and yj < t[3] and t[1] < yj + st.height), None)
                if hit: x = max(x + 1, hit[2] + px * .1); continue   # 顺延到重点水印右边，行不断
                cv.paste(st, (int(x), int(yj)), st); x += st.width + gx
            y += st.height + gy
    m = cv2.remap(np.asarray(cv), u.astype(np.float32), v.astype(np.float32), cv2.INTER_LINEAR).astype(np.float32) / 255
    return np.clip(m, 0, 1)


def wave_mask(h, w, o):
    s = min(h, w); rng = np.random.default_rng([int(o["seed"]), 3])
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32) / s; a = rng.uniform(0, np.pi); out = np.zeros((h, w), np.float32)
    for i in range(2):
        t = a + i * rng.uniform(.5, .9)
        p = ((np.cos(t) * xx + np.sin(t) * yy) * 13 + noise(h, w, 3, rng) * 2.2).astype(np.float32)
        g = np.hypot(cv2.Sobel(p, cv2.CV_32F, 1, 0), cv2.Sobel(p, cv2.CV_32F, 0, 1)) / 8 + 1e-6
        out = np.maximum(out, np.clip(s * .0016 - np.abs(p - np.round(p)) / g + .5, 0, 1))
    return out


def reeded(img, o):
    """长虹玻璃：盖住整张图，每个像素都被挪动过，去水印 AI 找不到干净的参考"""
    h, w = img.shape[:2]; s = min(h, w); rng = np.random.default_rng([int(o["seed"]), 5]); q = o["strength"] / 100
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32); t = np.deg2rad(rng.uniform(-9, 9)); per = s * rng.uniform(.019, .023)
    p = (np.cos(t) * xx + np.sin(t) * yy + noise(h, w, 2, rng) * s * .03) / per
    f = p - np.floor(p) - .5                    # 每条棱内 -0.5~0.5
    r = np.random.default_rng([int(o["seed"]), 6]).normal(size=4096).astype(np.float32)[np.floor(p).astype(int) % 4096]
    amp = per * min(q, 1.5) * (.75 + .25 * noise(h, w, 5, rng))
    d = f * amp * 1.1 + r * amp * .22           # 棱内透镜 + 每条棱各自错位
    out = cv2.remap(cv2.GaussianBlur(img, (0, 0), max(.5, s * .0011)), (xx + np.cos(t) * d).astype(np.float32), (yy + np.sin(t) * d + r * amp * .15).astype(np.float32),
                    cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    lit = (np.clip(-f - .28, 0, 1) * .55 * min(q, 1.4))[..., None]; dark = (np.clip(f - .3, 0, 1) * .7 * min(q, 1.4))[..., None]
    return np.clip(out + lit * (1 - out) - dark * out, 0, 1)


def engrave(x, m, o):
    """隐纹：字里字外只有线条方向不同，每条亮线都有等量的暗线抵消，任何一小块的平均色都等于原图。
    人看得到纹理；机器找字要先缩小、找明暗差和笔画边缘，这两样都没有"""
    h, w = m.shape; s = min(h, w); k = int(o["pattern"]); rng = np.random.default_rng([int(o["seed"]), 8, k])
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32); per = max(5., s * .011); n = noise(h, w, 3, rng) * 3; t = rng.uniform(.2, .4) * rng.choice([-1, 1])
    sq = lambda p: np.clip(np.sin(2 * np.pi * p) * 2.2, -1, 1)
    d = np.where(m > .5, sq((xx * np.sin(t) + yy * np.cos(t)) / per + n), sq((xx * np.cos(t) - yy * np.sin(t)) / per + n))
    x = .08 + .84 * x                           # 纯黑纯白留出余量，否则亮线或暗线被截断就抵消不干净
    room = cv2.GaussianBlur(cv2.erode(np.minimum(x, 1 - x), np.ones((3, 3))), (0, 0), 1)
    amp = (.07 + .04 * (k // 3)) * (1 - m) + min(.5, .38 * o["strength"] / 100) * m    # 重试时加重背景线，让字更融进去
    y = (x + d[..., None] * np.minimum(amp[..., None], room)).astype(np.float32)
    return np.clip(y - cv2.GaussianBlur(y - x, (0, 0), per * .7), 0, 1)                # 减掉残余的明暗差


@lru_cache(1)
def _rapid():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


def machine_reads(im, text):
    """用两套文字识别扫原图、半尺寸、小图、模糊图，返回被读出来的水印字。只认水印里的字，忽略 @ 等符号"""
    import json, subprocess, tempfile
    from PIL import ImageFilter
    im = im.convert("RGB"); im.thumbnail((1600, 1600)); w, h = im.size
    vs = [im, im.resize((w // 2, h // 2), Image.LANCZOS), im.resize((max(1, w * 3 // 10), max(1, h * 3 // 10)), Image.LANCZOS), im.filter(ImageFilter.GaussianBlur(min(w, h) * .006))]
    got = []
    with tempfile.TemporaryDirectory() as d:
        ps = []
        for i, v in enumerate(vs): ps.append(f"{d}/{i}.png"); v.save(ps[-1])
        r = subprocess.run([str(compat.HERE / "subject"), "--ocr", *ps], capture_output=True, timeout=60, check=True) if compat.MAC else None   # Windows 只有 RapidOCR 一套
        for l in r.stdout.splitlines() if r else []: got += json.loads(l)
    with _lock:
        for v in vs: got += [t[1] for t in _rapid()(np.asarray(v)[..., ::-1])[0] or []]
    want = "".join(c for c in text.lower() if c.isalnum()); hit = set()
    for g in got:
        g = "".join(c for c in g.lower() if c.isalnum())
        hit |= {c for c in want if ord(c) > 0x2e80 and c in g}
        hit |= {want[i:i + 3] for i in range(len(want) - 2) if want[i:i + 3].isascii() and want[i:i + 3] in g}
        if want.isascii() and len(want) < 3 and want and want == g: hit.add(want)
    return sorted(hit)


def notice(x, o):
    """底部一行版权声明"""
    h, w = x.shape[:2]; who = (o["owner"] or o["text"]).strip().lstrip("@")
    t = f"© {datetime.date.today().year} {who}  版权所有 · 禁止转载、去除水印及用于 AI 训练"
    n = max(9, int(min(h, w) * .024)); f = pick_font("粗黑", t, n)
    while n > 6 and f.getlength(t) > w * .94: n -= 1; f = pick_font("粗黑", t, n)
    m = Image.new("L", (w, h)); ImageDraw.Draw(m).text((w / 2, h - n * 1.0), t, font=f, fill=255, anchor="ms")
    a = np.asarray(m, np.float32)[..., None] / 255; g = np.clip(cv2.GaussianBlur(a, (0, 0), max(1., n * .16)) * 1.5, 0, 1)[..., None]
    return (x * (1 - g * .55)) * (1 - a * .9) + a * .9


def ramp(t, stops):
    t = np.clip(t, 0, 1); xs = np.linspace(0, 1, len(stops)); c = np.array(stops, np.float32) / 255
    return np.stack([np.interp(t, xs, c[:, i]) for i in range(3)], -1).astype(np.float32)


def render(img, m, o, scale=1.0):
    """所有材质共用：先折射+磨砂毁掉笔画下的原像素，再上质感"""
    img = img.astype(np.float32); m = m.astype(np.float32); h, w = m.shape; s = min(h, w)
    rng = np.random.default_rng([int(o["seed"]), 4]); mat = o["material"]; q = o["strength"] / 100
    r = max(.8, s * .0036 * (o["size"] / 12) ** .5 * scale)
    big = o["layout"] == "单个大字" and scale == 1
    if mat == "水滴": r *= 1.5
    if big: r *= 1.6
    hgt = cv2.GaussianBlur(m, (0, 0), r)
    gx, gy = cv2.Sobel(hgt, cv2.CV_32F, 1, 0) / 8 * r, cv2.Sobel(hgt, cv2.CV_32F, 0, 1) / 8 * r
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    amp, drift = r * 9, s * .016 * scale
    mx = xx - gx * amp + noise(h, w, 14, rng) * drift; my = yy - gy * amp + noise(h, w, 14, rng) * drift
    if mat == "冰霜":
        j = s * .010 * scale; g = rng.normal(size=(2, max(2, int(h / s * 420)), max(2, int(w / s * 420)))).astype(np.float32)
        mx = mx + cv2.resize(g[0], (w, h)) * j; my = my + cv2.resize(g[1], (w, h)) * j
    soft = cv2.GaussianBlur(img, (0, 0), max(1., s * (.007 if mat == "冰霜" else .0045) * scale))
    inner = cv2.remap(soft, mx.astype(np.float32), my.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    g = inner.mean(2, keepdims=True); inner = np.clip(g + (inner - g) * 1.25, 0, 1)
    # 暗处提亮、亮处压暗，深浅随机起伏，无法用固定透明度反推
    up = 1 / (1 + np.exp((cv2.GaussianBlur(img.mean(2), (0, 0), s * .03) - .66) * 14)); wob = 1 + .3 * noise(h, w, 9, rng)
    k = {"玻璃": .15, "水滴": .09, "冰霜": .30, "镭射": .10, "鎏金": .06}[mat] * q * wob * (1.7 if big else 1)
    inner = inner + (up * k)[..., None] * (1 - inner) - ((1 - up) * k)[..., None] * inner
    phase = (np.cos(.9) * xx + np.sin(.9) * yy) / s + noise(h, w, 4, rng) * .35
    tint, amt = None, 0
    if mat == "镭射":
        t = phase * 9 + (gx - gy) * 3
        tint = np.stack([.68 + .32 * np.cos(t + p) for p in (0, 2.1, 4.2)], -1).astype(np.float32); amt = .42
    elif mat == "鎏金":
        tint = ramp(.5 + .5 * np.sin(phase * 11) + (gx + gy) * .5, [(122, 78, 22), (201, 150, 60), (255, 236, 170), (214, 165, 74), (140, 92, 30)]); amt = .62
    if o.get("color"):
        c = o["color"].lstrip("#"); col = np.array([int(c[i:i + 2], 16) for i in (0, 2, 4)], np.float32) / 255
        if tint is None: tint, amt = np.broadcast_to(col, img.shape), .38
        else: tint = tint * .45 + col * .55
    if tint is not None:
        t = np.clip(amt * q * wob, 0, .95)[..., None]; inner = inner * (1 - t) + tint * t
    a = m[..., None]; out = img * (1 - a) + np.clip(inner, 0, 1) * a
    # 细亮边：左上最亮、右下次亮
    e = 2 * max(1, round(r * .4)) + 1
    core = cv2.GaussianBlur(cv2.erode(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (e, e))), (0, 0), max(.5, r * .3))
    rim = np.clip(m - core, 0, 1); f = (gx + gy) / (np.hypot(gx, gy) + 1e-4) / 1.414
    base = .12 if mat == "冰霜" else .25
    light = rim * (1.5 if big else 1) * (base + .7 * np.clip(f, 0, 1) ** 1.5 + .4 * np.clip(-f, 0, 1) ** 3)
    if mat == "水滴": light = light + m * np.clip((gx + gy) * 2.2 - .35, 0, 1) * .9
    hi = np.array([1, .95, .75] if mat == "鎏金" else [1, 1, 1], np.float32)
    lt = np.clip(light * min(q, 1.4), 0, .95)[..., None]; out = out * (1 - lt) + hi * lt
    z = int(max(1, r)); sh = np.clip(cv2.GaussianBlur(np.roll(m, (z, z), (0, 1)), (0, 0), r * 1.3) - m, 0, 1)[..., None]
    return np.clip(out * (1 - sh * .28 * min(q, 1.4)), 0, 1)


def draw(im, o, logo=None, boxes=None):
    """返回 (成品, 水印覆盖比例)"""
    o = {**DEFAULT, **o}; x = np.asarray(im.convert("RGB"), np.float32) / 255; h, w = x.shape[:2]
    if o["material"] == "隐纹":                 # 自带全图细线；版权声明是普通文字，机器读得出，所以不加
        m = shape_mask(h, w, o, logo, boxes)
        return Image.fromarray((np.clip(engrave(x, m, o), 0, 1) * 255 + .5).astype(np.uint8)), float((m > .1).mean())
    if o["cover"] == "长虹玻璃": x = reeded(x, o).astype(np.float32)
    elif o["cover"] == "细波纹": x = render(x, wave_mask(h, w, o), {**o, "material": "玻璃", "strength": o["strength"] * .8}, .45)
    m = shape_mask(h, w, o, logo, boxes); x = render(x, m, o)
    if o["notice"]: x = notice(x, o)
    return Image.fromarray((np.clip(x, 0, 1) * 255 + .5).astype(np.uint8)), float((m > .1).mean())


def subject(im):
    """人脸/主体位置。识别失败就当没有，不影响加水印"""
    import json, subprocess, tempfile
    if not compat.MAC:
        try: return compat.subject(im)
        except Exception: return {}
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "a.jpg"; t = im.convert("RGB"); t.thumbnail((1300, 1300)); t.save(p, quality=90)
        try: return json.loads(subprocess.run([str(Path(__file__).resolve().parent / "subject"), str(p)], capture_output=True, timeout=20).stdout)
        except Exception: return {}


_lock = threading.Lock()
@lru_cache(1)
def _tm():
    with contextlib.redirect_stdout(io.StringIO()):
        from trustmark import TrustMark
        return TrustMark(verbose=False, model_type="Q", encoding_type=TrustMark.Encoding.BCH_SUPER, loadRemover=False)


def _grid(w, h):
    """整图 + 四个角各写一份编号，裁掉一大半也可能读得出"""
    return [(0, 0, w // 2, h // 2), (w - w // 2, 0, w, h // 2), (0, h - h // 2, w // 2, h), (w - w // 2, h - h // 2, w, h)]


def hide(im):
    n = secrets.randbits(40); bits = format(n, "040b"); im = im.convert("RGB")
    with _lock:
        im = _tm().encode(im, bits, MODE="binary").convert("RGB")
        if min(im.size) >= 700:
            for b in _grid(*im.size): im.paste(_tm().encode(im.crop(b), bits, MODE="binary").convert("RGB"), b[:2])
    return im, format(n, "010x")


def _read(im):
    with _lock: bits, ok, _ = _tm().decode(im.convert("RGB"), MODE="binary")
    return format(int(bits[:40], 2), "010x") if ok and bits else None


def find(im, deep=False, known=None):
    """known 给定时只认登记过的编号，避免大范围搜索时误报"""
    im = im.convert("RGB"); w, h = im.size
    good = lambda c: c if c and (known is None or c in known) else None
    for v in (im, ImageOps.mirror(im)):
        for b in [(0, 0, w, h), (0, 0, w, h // 2), (0, h // 2, w, h), (0, 0, w // 2, h), (w // 2, 0, w, h)] + _grid(w, h):
            if c := good(_read(v.crop(b))): return c
    if deep:
        for k in (.9, .8, .7, .6, .5, .4):
            cw, ch = int(w * k), int(h * k); st = 4 if k > .6 else 6
            for i in range(st):
                for j in range(st):
                    x, y = (w - cw) * i // (st - 1), (h - ch) * j // (st - 1)
                    if c := good(_read(im.crop((x, y, x + cw, y + ch)))): return c
    return None


def load(src):
    im = ImageOps.exif_transpose(Image.open(src))
    alpha = im.convert("RGBA").getchannel("A") if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info else None
    icc = im.info.get("icc_profile")
    if icc and im.mode in ("RGB", "RGBA"):      # 统一到 sRGB，避免 iPhone 照片变色
        from PIL import ImageCms
        try: im = ImageCms.profileToProfile(im.convert("RGB"), ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"))
        except ImageCms.PyCMSError: pass
    return im.convert("RGB"), alpha


def meta(o, code):
    """把版权信息写进文件：EXIF + XMP（含 IPTC 的禁止 AI 训练声明）"""
    from xml.sax.saxutils import escape, quoteattr
    who = (o["owner"] or o["text"]).strip().lstrip("@"); y = datetime.date.today().year
    ex = Image.Exif(); ex[0x013B] = who; ex[0x8298] = f"(c) {y} {who}. All rights reserved. ID {code}"
    x = f"""<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:xmpRights="http://ns.adobe.com/xap/1.0/rights/" xmlns:plus="http://ns.useplus.org/ldf/xmp/1.0/" xmpRights:Marked="True" plus:DataMining="http://ns.useplus.org/ldf/vocab/DMI-PROHIBITED-AIMLTRAINING"><dc:creator><rdf:Seq><rdf:li>{escape(who)}</rdf:li></rdf:Seq></dc:creator><dc:rights><rdf:Alt><rdf:li xml:lang="x-default">{escape(f"© {y} {who} 版权所有，禁止转载、去除水印及用于AI训练。编号 {code}")}</rdf:li></rdf:Alt></dc:rights></rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>"""
    return ex.tobytes(), x.encode()


def export(raw, name, o, logo, outdir, boxes=None):
    import evidence
    o = {**DEFAULT, **o}; im, alpha = load(io.BytesIO(raw)); clean = im.copy(); warn = []
    if o["limit"] and max(im.size) > o["limit"]:  # 只放出小图，高清原图留在自己手里当证据
        k = o["limit"] / max(im.size); z = (max(1, round(im.width * k)), max(1, round(im.height * k))); im = im.resize(z, Image.LANCZOS)
        if alpha is not None: alpha = alpha.resize(z, Image.LANCZOS)
    if boxes is None and o["focus"]: boxes = subject(im)
    out, _ = draw(im, o, logo, boxes); code = secrets.token_hex(5)
    if o["material"] == "隐纹" and not logo:
        native = set(machine_reads(im, o["text"])); best = None   # 原图里本来就有的字不算
        for k in range(12):
            y = out if k == 0 else draw(im, {**o, "pattern": int(o["pattern"]) + k}, logo, boxes)[0]; r = set(machine_reads(y, o["text"])) - native
            if best is None or len(r) < len(best[0]): best = (r, y)
            if not r: break
        out = best[1]
        if best[0]: warn.append(f"试了 12 种花纹，机器仍能读出「{'、'.join(sorted(best[0]))}」。把「明显程度」调低或把字调大再试")
    if o["hidden"]: out, code = hide(out)
    ext = ".png" if alpha is not None else ".jpg"; stem = Path(name).stem; outdir.mkdir(parents=True, exist_ok=True)
    p, i = outdir / f"{stem}_水印{ext}", 2
    while p.exists(): p = outdir / f"{stem}_水印{i}{ext}"; i += 1
    ex, xmp = meta(o, code)
    if alpha is not None:
        from PIL.PngImagePlugin import PngInfo
        info = PngInfo(); info.add_itxt("XML:com.adobe.xmp", xmp.decode()); info.add_itxt("Copyright", (o["owner"] or o["text"]).strip())
        out.putalpha(alpha); out.save(p, exif=ex, pnginfo=info)
    else: out.save(p, quality=95, subsampling=0, exif=ex, xmp=xmp)
    if o["hidden"] and find(Image.open(p), known={code}) != code: warn.append("隐形编号没写牢（图太小或太花），其他保护正常")
    warn += evidence.record(code, raw, name, clean, p, o)
    return p, "；".join(warn)


if __name__ == "__main__":
    import evidence
    for p in sys.argv[1:]: print(p, evidence.check(Path(p).read_bytes())["text"], sep="\n")
