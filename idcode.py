"""隐形编号：TrustMark Q（MIT，Adobe）的写入和读取，用 onnxruntime 跑，不需要 PyTorch。和原版互相读得出。"""
import threading
from functools import lru_cache
import cv2, numpy as np, onnxruntime as ort
from PIL import Image
import compat
from ecc.datalayer import DataLayer
_ecc = DataLayer(100, verbose=False, encoding_mode=0)


@lru_cache(2)
def _net(n): return ort.InferenceSession((compat.HERE / f"models/{n}.onnx").read_bytes(), providers=["CPUExecutionProvider"])


def _box(w, h):
    """太长的图只用中间的正方形，和原版一致"""
    if max(w, h) / min(w, h) <= 2: return 0, 0, w, h
    s = min(w, h); x, y = (w - s) // 2, (h - s) // 2; return x, y, x + s, y + s


def _in(im, n): return np.asarray(im.resize((n, n), Image.BILINEAR), np.float32).transpose(2, 0, 1)[None] / 127.5 - 1


def encode(im, bits):
    b = _box(*im.size); c = im.crop(b); w, h = c.size; x = _in(c, 256)
    y = _net("tm_enc").run(None, {"x": x, "k": _ecc.encode_binary([bits]).astype(np.float32)})[0]
    d = np.clip(y, -1, 1) - x; d -= d.mean((2, 3), keepdims=True); d = cv2.resize(d[0].transpose(1, 2, 0), (w, h), interpolation=cv2.INTER_LINEAR)
    src = np.asarray(im); old = src[b[1]:b[3], b[0]:b[2]].astype(np.float32); new = np.clip(d + old / 127.5 - 1, -1, 1) * 127.5 + 127.5
    n = min(50, max(1, int(min(w, h) * .01))); r = np.minimum(1, (np.minimum(np.arange(w), np.arange(w)[::-1]) + 1) / n); v = np.minimum(1, (np.minimum(np.arange(h), np.arange(h)[::-1]) + 1) / n)
    a = np.where(r[None] < 1, r[None], v[:, None])[..., None]             # 四边渐变，看不出接缝
    out = src.copy(); out[b[1]:b[3], b[0]:b[2]] = (new * a + old * (1 - a)).astype(np.uint8); return Image.fromarray(out)


def decode(im):
    """返回 40 位编号，读不到返回 None"""
    y = _net("tm_dec").run(None, {"x": _in(im.crop(_box(*im.size)), 245)})[0]
    s, ok, _ = _ecc.decode_bitstream(y > 0, "binary")[0]; return s if ok and s else None
