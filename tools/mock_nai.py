"""NAI の代わりに動く練習用のモックサーバー（OpenAI 互換の一部だけ）。

NAI につながらない場所で、画面の流れや上限（429）の出方を練習するためのもの。
起動: uvicorn tools.mock_nai:app --port 8000
アプリ側: NAI_BASE_URL=http://localhost:8000/v1 、KEY_TENANT_A=mock-a 、KEY_TENANT_B=mock-b
遅い応答を試すとき: MOCK_DELAY=3 uvicorn ...（1回の呼び出しごとに3秒待つ）
"""
from __future__ import annotations

import json
import os
import re
import time
from collections import defaultdict

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse

app = FastAPI(title="mock NAI")

KEYS = {
    "mock-a": {"limit": 2000, "models": ["uep-a-local", "uep-a-frontier"]},
    "mock-b": {"limit": 200, "models": ["uep-b-chat"]},
}
USED: dict[str, list[tuple[float, int]]] = defaultdict(list)

NAME_RE = re.compile(r"(?:の|^|\n|。)([一-龥]{2}[一-龥ぁ-ん]{1,3})(?:と申します|です)")
COMPANY_RE = re.compile(r"株式会社[^\s　のが、。]+|[^\s　、。]+?株式会社")
ADDR_RE = re.compile(r"[一-龥]{2,3}[都道府県市][一-龥]{1,4}?[区市町村][一-龥]+?\d+-\d+-\d+(?:\s\S+?\d+(?:号室|階))?")


def _key(auth: str | None) -> str:
    return (auth or "").removeprefix("Bearer ").strip()


def _err(status: int, msg: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"message": msg}})


@app.get("/v1/models")
def models(authorization: str | None = Header(None)):
    k = KEYS.get(_key(authorization))
    if not k:
        return _err(401, "invalid api key")
    return {"object": "list", "data": [{"id": m, "object": "model"} for m in k["models"]]}


@app.post("/v1/chat/completions")
def chat(body: dict, authorization: str | None = Header(None)):
    key = _key(authorization)
    k = KEYS.get(key)
    if not k:
        return _err(401, "invalid api key")
    time.sleep(float(os.getenv("MOCK_DELAY", "0")))  # 遅い応答の練習用（秒）
    if body.get("model") not in k["models"]:
        return _err(403, f"model {body.get('model')} is not allowed for this key")
    now = time.time()
    USED[key] = [(t, n) for t, n in USED[key] if now - t < 60]
    if sum(n for _, n in USED[key]) >= k["limit"]:
        return _err(429, "Rate limit exceeded: tokens per minute")

    msgs = body.get("messages", [])
    system = next((m["content"] for m in msgs if m["role"] == "system"), "")
    user = msgs[-1]["content"] if msgs else ""

    if "個人情報を検出" in system:
        names = sorted({m.group(1) for m in NAME_RE.finditer(user)})
        addrs = sorted({m.group(0) for m in ADDR_RE.finditer(user)})
        comps = sorted({m.group(0) for m in COMPANY_RE.finditer(user)})
        text = json.dumps({"names": names, "companies": comps, "addresses": addrs}, ensure_ascii=False)
    elif "サポート担当" in system:
        who = " ".join(re.findall(r"［(?:会社|氏名)\d+］", user)[:2]) or "お客さま"
        text = ("【状況の整理】\nお問い合わせの内容を確認しました（モック応答）。\n"
                "【対応方針】\n- 契約内容と直近の請求明細を確認する\n- 必要な手続きをご案内する\n"
                f"【回答案】\n{who}様\n\nお問い合わせいただきありがとうございます。"
                "いただいた情報をもとに確認を進め、担当よりご連絡いたします。")
    elif "整えて" in system:
        text = user.replace("ご連絡いたします。", "改めてご連絡いたします。何卒よろしくお願いいたします。")
    else:
        text = "（モック応答）" + user[:200] + "\n" + "春は桜、夏は海、秋は紅葉、冬は雪。" * 4

    prompt_tokens = sum(len(m.get("content", "")) for m in msgs) // 2
    completion_tokens = len(text) // 2
    USED[key].append((now, prompt_tokens + completion_tokens))
    return {
        "id": "mock", "object": "chat.completion", "created": int(now), "model": body.get("model"),
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                  "total_tokens": prompt_tokens + completion_tokens},
    }
