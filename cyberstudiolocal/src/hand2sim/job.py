"""子进程适配器的读写（AdapterInput.v1 / outputs.json，见 docs/CONTRACTS.md 第 2 节）。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def fail(message: str):
    print(message, file=sys.stderr)
    raise SystemExit(2)


class Job:
    def __init__(self, argv=None):
        ap = argparse.ArgumentParser()
        ap.add_argument("--input", required=True)
        spec = json.loads(Path(ap.parse_args(argv).input).read_text())
        self.config, self.inputs, self.out = spec["config"], spec["inputs"], Path(spec["output_dir"])
        self._outputs, self._metrics, self._units, self._events = {}, {}, {}, []

    def has(self, name: str) -> bool:
        return name in self.inputs

    def path(self, name: str) -> Path:
        return Path(self.inputs[name]["path"])

    def json(self, name: str) -> dict:
        return json.loads(self.path(name).read_text())

    def artifact_id(self, name: str) -> str:
        return self.inputs[name]["artifact_id"]

    def put(self, name: str, kind: str, file: str, doc: dict | None = None, *, media_type: str = "application/json",
            summary: dict | None = None) -> None:
        """登记一个输出。doc 给了就写成 JSON；没给，就是这个文件已经由调用者写在 out 里了。"""
        if doc is not None:
            (self.out / file).write_text(json.dumps(doc, ensure_ascii=False))
        self._outputs[name] = {"path": file, "kind": kind, "media_type": media_type, "summary": summary or {}}

    def metric(self, name: str, value, unit: str = "") -> None:
        self._metrics[name] = value
        if unit:
            self._units[name] = unit

    def log(self, message: str, **more) -> None:
        self._events.append({"seq": len(self._events) + 1, "type": "log", "payload": {"message": message, **more}})

    def progress(self, fraction: float, message: str = "") -> None:
        with open(self.out / "progress.jsonl", "a") as f:
            f.write(json.dumps({"fraction": round(fraction, 3), "message": message}, ensure_ascii=False) + "\n")

    def finish(self) -> None:
        (self.out / "outputs.json").write_text(json.dumps(
            {"outputs": self._outputs, "metrics": self._metrics, "metric_units": self._units, "events": self._events},
            ensure_ascii=False))
