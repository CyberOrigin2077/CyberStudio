"""策略推理后端：ONNX Runtime（部署主路径）与纯 numpy MLP（独立参考实现）。

两者都接收完整策略输入（含历史），输出网络原始动作（tanh 后，未经 EMA）。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np


class NumpyPolicy:
    """(x-μ)/denom → [Linear+ELU]* → Linear → tanh，float32。参数来自 adapters.*.numpy_actor_params。"""

    backend = "numpy"

    def __init__(self, params: dict):
        self.mean = np.asarray(params["mean"], dtype=np.float32)
        self.denom = np.asarray(params["denom"], dtype=np.float32)
        self.W = [np.asarray(w, dtype=np.float32) for w in params["weights"]]
        self.b = [np.asarray(b, dtype=np.float32) for b in params["biases"]]

    @classmethod
    def from_npz(cls, path: str | Path) -> "NumpyPolicy":
        z = np.load(path)
        n = int(z["n_layers"])
        return cls({"mean": z["mean"], "denom": z["denom"],
                    "weights": [z[f"W{i}"] for i in range(n)], "biases": [z[f"b{i}"] for i in range(n)]})

    @staticmethod
    def save_npz(params: dict, path: str | Path) -> None:
        arrays = {"mean": params["mean"], "denom": params["denom"], "n_layers": np.int64(len(params["weights"]))}
        for i, (w, b) in enumerate(zip(params["weights"], params["biases"])):
            arrays[f"W{i}"], arrays[f"b{i}"] = w, b
        np.savez(path, **arrays)

    def __call__(self, obs: np.ndarray) -> np.ndarray:
        x = (np.asarray(obs, dtype=np.float32) - self.mean) / self.denom
        for w, b in zip(self.W[:-1], self.b[:-1]):
            x = x @ w.T + b
            x = np.where(x > 0, x, np.expm1(np.minimum(x, 0)))
        return np.tanh(x @ self.W[-1].T + self.b[-1])


class OnnxPolicy:
    backend = "onnxruntime"

    def __init__(self, path: str | Path, *, threads: int = 1):
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(str(path), sess_options=so, providers=["CPUExecutionProvider"])
        self.inp = self.sess.get_inputs()[0].name
        self.out = self.sess.get_outputs()[0].name
        self.version = ort.__version__

    def __call__(self, obs: np.ndarray) -> np.ndarray:
        x = np.asarray(obs, dtype=np.float32)
        squeeze = x.ndim == 1
        y = self.sess.run([self.out], {self.inp: x[None] if squeeze else x})[0]
        return y[0] if squeeze else y
