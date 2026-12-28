import sys, numpy as np, onnx
from onnx import helper as h, TensorProto as T, numpy_helper as nh
sys.path.insert(0, "/home/user/esrcode"); from loadpth import load
sd = load(sys.argv[1])["params"]; out = sys.argv[2]
if len(sys.argv) > 4:  # blend: argv[3]=wdn pth, argv[4]=strength of general
    wd = load(sys.argv[3])["params"]; s_ = float(sys.argv[4])
    sd = {k: s_*sd[k] + (1-s_)*wd[k] for k in sd}
inits, nodes = [], []
def W(name, arr): inits.append(nh.from_array(arr.astype(np.float32), name)); return name
x = "input"; cur = x; i = 0; n = 0
while f"body.{i}.weight" in sd:
    w = sd[f"body.{i}.weight"]
    if w.ndim == 4:
        o = f"c{i}"; nodes.append(h.make_node("Conv", [cur, W(f"w{i}", w), W(f"b{i}", sd[f"body.{i}.bias"])], [o], pads=[1,1,1,1], kernel_shape=[3,3])); cur = o
    else:
        o = f"p{i}"; nodes.append(h.make_node("PRelu", [cur, W(f"s{i}", w.reshape(-1,1,1))], [o])); cur = o
    i += 1
nodes.append(h.make_node("DepthToSpace", [cur], ["ps"], blocksize=4, mode="CRD"))
inits.append(nh.from_array(np.array([1,1,4,4], np.float32), "scales"))
nodes.append(h.make_node("Resize", [x, "", "scales"], ["up"], mode="nearest"))
nodes.append(h.make_node("Add", ["ps", "up"], ["output"]))
g = h.make_graph(nodes, "realesr_general_x4v3", [h.make_tensor_value_info("input", T.FLOAT, [1,3,"h","w"])],
                 [h.make_tensor_value_info("output", T.FLOAT, [1,3,"H","W"])], inits)
m = h.make_model(g, opset_imports=[h.make_opsetid("", 17)]); m.ir_version = 8
onnx.checker.check_model(m); onnx.save(m, out); print("saved", out, i, "layers")
