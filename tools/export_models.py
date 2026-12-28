"""只在开发时用：把 TrustMark Q（MIT，Adobe）转成不依赖 PyTorch 的 onnx，并把所有模型的权重压成 8 位存放。
加载时还原成浮点再计算，只有存放时是 8 位，所以精度几乎不变。用法：python tools/export_models.py 输出目录 [其他要压的.onnx ...]"""
import sys
from pathlib import Path
import numpy as np, onnx, torch
from onnx import TensorProto, helper, numpy_helper
from trustmark import TrustMark


def shrink(m, half=False):
    """大的卷积/矩阵权重 → 每通道 int8 × 缩放系数（Cast + Mul，加载时会被预先算好，不拖慢）。half=True 时存 16 位浮点，几乎无损"""
    g = m.graph; ops = {}
    for n in [n for n in g.node if n.op_type == "Constant" and n.attribute[0].name == "value"]:   # 有的模型把权重写成常量节点
        t = n.attribute[0].t; t.name = n.output[0]; g.initializer.append(t); g.node.remove(n)
    for n in g.node:
        for i, x in enumerate(n.input): ops.setdefault(x, []).append((n, i))
    new, keep = [], []
    for t in g.initializer:
        a = numpy_helper.to_array(t); us = ops.get(t.name, [])
        ok = a.dtype == np.float32 and a.size > 2000 and us and all(i == 1 and n.op_type in ("Conv", "ConvTranspose", "MatMul", "Gemm") for n, i in us)
        if not ok: keep.append(t); continue
        if half:
            keep.append(numpy_helper.from_array(a.astype(np.float16), t.name + "_h")); new.append(helper.make_node("Cast", [t.name + "_h"], [t.name], to=TensorProto.FLOAT)); continue
        n = us[0][0]; ax = {"Conv": 0, "ConvTranspose": 1}.get(n.op_type, a.ndim - 1)
        if n.op_type == "Gemm" and any(x.name == "transB" and x.i for x in n.attribute): ax = 0
        s = np.abs(a).max(tuple(i for i in range(a.ndim) if i != ax)) / 127; s[s == 0] = 1; sh = [1] * a.ndim; sh[ax] = -1
        keep += [numpy_helper.from_array(np.round(a / s.reshape(sh)).clip(-127, 127).astype(np.int8), t.name + "_q"),
                 numpy_helper.from_array(s.reshape(sh).astype(np.float32), t.name + "_s")]
        new += [helper.make_node("Cast", [t.name + "_q"], [t.name + "_f"], to=TensorProto.FLOAT), helper.make_node("Mul", [t.name + "_f", t.name + "_s"], [t.name])]
    nodes = list(g.node); del g.node[:], g.initializer[:]; g.node.extend(new + nodes); g.initializer.extend(keep)
    names = {t.name for t in keep}; ins = [i for i in g.input if i.name in {n.output[0] for n in new} | names]
    for i in ins: g.input.remove(i)             # 老格式把权重也列成输入
    onnx.checker.check_model(m); return m


class Enc(torch.nn.Module):
    def __init__(s, m): super().__init__(); s.m = m
    def forward(s, x, k): return s.m(x, k)[0]


if __name__ == "__main__":
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    tm = TrustMark(verbose=False, model_type="Q", loadRemover=False, device="cpu")
    for name, net, args, names in (("tm_enc", Enc(tm.encoder), (torch.zeros(1, 3, 256, 256), torch.zeros(1, 100)), ["x", "k"]), ("tm_dec", tm.decoder.decoder, (torch.zeros(1, 3, 245, 245),), ["x"])):
        net.eval(); f = out / f"{name}_full.onnx"
        torch.onnx.export(net, args, str(f), input_names=names, output_names=["y"], opset_version=17, dynamo=False)
        onnx.save(shrink(onnx.load(f)), out / f"{name}.onnx")
    for f in map(Path, sys.argv[2:]): onnx.save(shrink(onnx.load(f), half=not f.name.startswith("tm_")), out / f.name)   # 识字、找主体的模型压 8 位偏差太大，用 16 位
