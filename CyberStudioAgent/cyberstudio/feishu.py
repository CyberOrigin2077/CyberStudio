"""Optional convenience: send the practice report to Feishu with lark-cli. Any other channel can use report.build_report."""

import json
import os
import shutil
import subprocess
import time
from typing import Dict, Optional

from .paths import load_config
from .report import format_morning_report


def default_user_id() -> Optional[str]:
    """`CYBERSTUDIO_FEISHU_USER_ID`, else `feishu_user_id` in the local config.json. Never stored in the repository."""
    return os.environ.get("CYBERSTUDIO_FEISHU_USER_ID") or load_config().get("feishu_user_id")


def send_feishu_report(state: Dict, user_id: Optional[str] = None) -> Dict:
    text_body = format_morning_report(state)
    target = user_id or default_user_id()
    if not target:
        return {"ok": False, "text_sent": text_body,
                "error": "No Feishu recipient. Pass user_id, or set CYBERSTUDIO_FEISHU_USER_ID, or put feishu_user_id in config.json."}
    if shutil.which("lark-cli") is None:
        return {"ok": False, "text_sent": text_body, "error": "lark-cli is not installed. Use get_morning_report and send the text yourself."}
    cmd = [
        "lark-cli", "im", "+messages-send",
        "--as", "bot",
        "--user-id", target,
        "--text", text_body,
        "--idempotency-key", f"co-cyberstudio-report-{int(time.time())}",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    out = proc.stdout.strip() or proc.stderr.strip()
    idx = out.find("{")
    if idx >= 0:
        try:
            parsed = json.loads(out[idx:])
        except json.JSONDecodeError:
            return {"ok": False, "error": out, "text_sent": text_body}
        return {
            "ok": bool(parsed.get("ok")),
            "message_id": (parsed.get("data") or {}).get("message_id") or parsed.get("message_id"),
            "error": None if parsed.get("ok") else json.dumps(parsed.get("error") or parsed, ensure_ascii=False)[:300],
            "text_sent": text_body,
        }
    return {"ok": False, "error": out, "text_sent": text_body}
