"""Mac 和 Windows 的差别都放在这里：数据位置、字体、找人脸、时间戳验证、打开窗口。
Mac 用系统自带的 Vision 和 openssl；Windows 用 models/ 里的小模型和 自带的 openssl。WM_PORTABLE=1 可在 Mac 上试跑 Windows 那套。"""
import os, subprocess, sys
from functools import lru_cache
from pathlib import Path
WIN = sys.platform == "win32"; MAC = sys.platform == "darwin" and not os.environ.get("WM_PORTABLE")
HERE = Path(__file__).resolve().parent


def _folder(key, default):
    """Windows 的图片/文档可能被挪到 OneDrive 或别的盘，按系统登记的位置找"""
    if WIN:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                return Path(os.path.expandvars(winreg.QueryValueEx(k, key)[0]))
        except OSError: pass
    return Path.home() / default


PICTURES, DOCUMENTS = _folder("My Pictures", "Pictures"), _folder("Personal", "Documents")
PACKED = getattr(sys, "frozen", False)              # 打包版的档案和字体放在软件外面，重装、升级都不会丢；从源码跑就放在源码旁边
if PACKED: sys.OpenCV_REPLACE_SYS_PATH_0 = True     # Mac 软件包里 cv2 会认错路径、反复加载自己；必须在 import cv2 之前设
DATA = DOCUMENTS / "防AI水印" if WIN else Path.home() / "Library/Application Support/防AI水印" if PACKED else HERE


def win_fonts():
    out = {}
    for n, fs in {"粗黑": ("msyhbd.ttc", "simhei.ttf", "msyh.ttc", "arialbd.ttf"), "黑体": ("simhei.ttf", "msyh.ttc"), "粗宋": ("STZHONGS.TTF", "simsun.ttc"),
                  "楷体": ("simkai.ttf",), "行楷": ("STXINGKA.TTF",), "圆体": ("SIMYOU.TTF",), "圆润英文": ("ARLRDBD.TTF", "comicbd.ttf"),
                  "花体英文": ("segoescb.ttf", "Gabriola.ttf"), "时装英文": ("BOD_B.TTF", "constanb.ttf", "georgiab.ttf")}.items():
        for d in (Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts", Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Windows/Fonts"):
            if p := next((d / f for f in fs if (d / f).exists()), None): out[n] = (str(p), 0); break
    return out


def open_path(p):
    if os.environ.get("NO_OPEN"): return
    os.startfile(str(p)) if WIN else subprocess.run(["open", str(p)])


def open_ui(url):
    a = [f"--app={url}", "--window-size=1280,860"]
    if WIN:
        for b in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            for e in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
                if (x := Path(os.environ.get(b, "C:\\")) / e).exists(): return subprocess.Popen([str(x), *a])
        os.startfile(url)
    elif Path("/Applications/Google Chrome.app").exists(): subprocess.run(["open", "-na", "Google Chrome", "--args", *a])
    else: subprocess.run(["open", url])


@lru_cache(1)
def _nets():
    import cv2, numpy as np, onnxruntime as ort   # 都从内存读，安装路径里有中文也不出错
    return (cv2.FaceDetectorYN.create("onnx", np.frombuffer((HERE / "models/yunet.onnx").read_bytes(), np.uint8), np.zeros(0, np.uint8), (320, 320), .7),
            ort.InferenceSession((HERE / "models/u2netp.onnx").read_bytes(), providers=["CPUExecutionProvider"]))


def subject(im):
    """人脸（YuNet）和画面主体（U²-Net 小模型），返回 0~1 的方框，格式同 subject.swift"""
    import cv2, numpy as np
    face, sal = _nets(); im = im.convert("RGB"); im.thumbnail((1000, 1000)); w, h = im.size; x = np.asarray(im)
    face.setInputSize((w, h)); fs = face.detect(np.ascontiguousarray(x[..., ::-1]))[1]
    box = lambda a, b, c, d: [float(a / w), float(b / h), float(c / w), float(d / h)]
    faces = [box(*f[:4]) for f in fs] if fs is not None else []
    t = cv2.resize(x, (320, 320)).astype(np.float32) / 255; t = ((t - (.485, .456, .406)) / (.229, .224, .225)).transpose(2, 0, 1)[None].astype(np.float32)
    m = sal.run(None, {sal.get_inputs()[0].name: t})[0][0, 0]; m = cv2.resize((m - m.min()) / (np.ptp(m) + 1e-6), (w, h))
    n, _, st, _ = cv2.connectedComponentsWithStats((m > .5).astype(np.uint8)); main = []
    if n > 1:
        s = st[1:][st[1:, 4].argmax()]
        if s[4] > w * h * .01: main = [box(*s[:4])]
    return {"faces": faces, "animals": [], "main": main}


def openssl(files, *a, input=None):
    """在临时文件夹里用纯英文文件名跑 openssl，避开中文路径。files: {名字: 内容}；ca.pem 自动放好。返回 stdout+stderr"""
    import tempfile
    exe, ca = "/usr/bin/openssl", Path("/etc/ssl/cert.pem")
    if not MAC:
        import certifi
        ca = Path(certifi.where())
    if WIN: exe = str(HERE / "openssl" / "openssl.exe")
    with tempfile.TemporaryDirectory() as d:
        for n, b in {**files, "ca.pem": ca.read_bytes()}.items(): (Path(d) / n).write_bytes(b)
        r = subprocess.run([exe, *a], cwd=d, input=input, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.stdout + r.stderr if input is None and "-token_out" not in a else r.stdout
