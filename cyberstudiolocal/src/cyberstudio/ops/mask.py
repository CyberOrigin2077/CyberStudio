"""打码：日志与记录入库之前，把给作业的密钥换成 ***。

也能单独当一个小进程跑（jobs._log_files 用它接作业的输出）：标准输入打码之后写到标准输出，要打码的值在环境变量里。
所以只用标准库，也不引用包里别的模块。"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from urllib.parse import quote, quote_plus

MIN_SECRET = 8                           # 更短的值不给作业：打码会误伤正常的内容，不打码会漏
MASKED = "***"
VALUES = "CYBER_MASK"                    # 当小进程跑时，放要打码的值（JSON）的环境变量


class Mask:
    """把这次给作业的密钥值按字面换成 ***，连同它的每一行，以及写进 JSON、网址与 Python 报错时的样子。
    只认平台自己给出去的值；没有就什么都不做。"""

    def __init__(self, values=()):
        self.values = list(values)
        forms = set()
        for s in {part for v in self.values for part in (v, v.strip(), *(ln.strip() for ln in v.splitlines()))}:
            forms |= {s, json.dumps(s)[1:-1], json.dumps(s, ensure_ascii=False)[1:-1], repr(s)[1:-1]}
            with_utf8 = s.encode("utf-8", "surrogateescape")
            forms |= {quote(with_utf8), quote(with_utf8, safe=""), quote_plus(with_utf8)}
        forms = sorted((f for f in forms if len(f) >= MIN_SECRET), key=len, reverse=True)      # 长的先认
        self._raw = [f.encode("utf-8", "surrogateescape") for f in forms]
        self._text = re.compile("|".join(map(re.escape, forms)))
        self._bytes = re.compile(b"|".join(map(re.escape, self._raw)))

    def __bool__(self) -> bool:
        return bool(self._raw)

    def text(self, s: str) -> str:
        return self._text.sub(MASKED, s) if self else s

    def deep(self, o):
        """JSON 里的每个字符串（键也算）。"""
        if not self or o is None or isinstance(o, bool):
            return o
        if isinstance(o, dict):
            return {self.deep(k): self.deep(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [self.deep(x) for x in o]
        if isinstance(o, str):
            return self.text(o)
        return MASKED if self._text.fullmatch(str(o)) else o

    def copy(self, src, dst) -> None:
        """把 src 里的字节打码之后抄进 dst，边读边写。末尾像是密钥的开头、还没读完的，等下一块来了再说。"""
        if not self:
            return shutil.copyfileobj(src, dst)
        rest = b""
        while True:
            chunk = src.read(65536)
            data = rest + chunk
            cut = len(data) - (self._begun(data) if chunk else 0)
            cut = max([cut] + [m.end() for m in self._bytes.finditer(data) if m.start() < cut])      # 别从认出来的中间切开
            dst.write(self._bytes.sub(MASKED.encode(), data[:cut]))
            dst.flush()
            rest = data[cut:]
            if not chunk:
                return

    def _begun(self, data: bytes) -> int:
        """末尾最多有几个字节是某个密钥的开头。"""
        most = min(len(data), max(map(len, self._raw)) - 1)
        return next((n for n in range(most, 0, -1) if any(len(f) > n and f.startswith(data[-n:]) for f in self._raw)), 0)

    def tidy(self, out_dir: Path) -> None:
        """适配器按协议写在 out/ 里的 outputs.json 与 progress.jsonl。产物文件的内容不动。"""
        for p in (out_dir / "outputs.json", out_dir / "progress.jsonl") if self else ():
            if not p.is_file():
                continue
            raw = p.read_bytes()
            try:
                doc = json.loads(raw)
                new = raw if (masked := self.deep(doc)) == doc else json.dumps(masked, ensure_ascii=False).encode()
            except ValueError:                   # 不是一份完整的 JSON：按字节换
                new = self._bytes.sub(MASKED.encode(), raw)
            if new != raw:
                p.write_bytes(new)


if __name__ == "__main__":
    with open(0, "rb", buffering=0) as src, open(1, "wb") as dst:
        Mask(json.loads(os.environ[VALUES])).copy(src, dst)
