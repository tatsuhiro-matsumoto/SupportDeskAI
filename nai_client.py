"""NAI（Nutanix Enterprise AI）の OpenAI 互換 API を呼ぶための薄いラッパー。"""
from __future__ import annotations

import time
from dataclasses import dataclass

import httpx
from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI, RateLimitError


@dataclass
class CallResult:
    ok: bool
    text: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    seconds: float = 0.0
    status: int | None = None
    error: str = ""

    @property
    def rate_limited(self) -> bool:
        return self.status == 429


class NAIClient:
    def __init__(self, base_url: str, api_key: str, verify_tls: bool = True, timeout_sec: float = 60):
        self.client = OpenAI(
            base_url=base_url,
            api_key=api_key or "not-set",
            http_client=httpx.Client(verify=verify_tls, timeout=timeout_sec),
            max_retries=0,  # 429 をそのまま画面に見せるため、自動リトライはしない
        )

    def chat(self, model: str, messages: list[dict], max_tokens: int | None = None,
             temperature: float = 0.2) -> CallResult:
        start = time.perf_counter()
        try:
            kwargs = {"model": model, "messages": messages, "temperature": temperature}
            if max_tokens:
                kwargs["max_tokens"] = max_tokens
            resp = self.client.chat.completions.create(**kwargs)
            usage = resp.usage
            return CallResult(
                ok=True,
                text=(resp.choices[0].message.content or "").strip(),
                prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
                total_tokens=getattr(usage, "total_tokens", 0) or 0,
                seconds=time.perf_counter() - start,
                status=200,
            )
        except RateLimitError as e:
            return CallResult(ok=False, status=429, error=_msg(e), seconds=time.perf_counter() - start)
        except APIStatusError as e:
            return CallResult(ok=False, status=e.status_code, error=_msg(e), seconds=time.perf_counter() - start)
        except APITimeoutError:
            return CallResult(ok=False, error="タイムアウトしました", seconds=time.perf_counter() - start)
        except APIConnectionError as e:
            return CallResult(ok=False, error=f"NAIに接続できません: {e}", seconds=time.perf_counter() - start)

    def list_models(self) -> tuple[list[str] | None, str]:
        """このAPIキーで見えるモデル（エンドポイント）の一覧。NAIが対応していなければエラー文を返す。"""
        try:
            return [m.id for m in self.client.models.list().data], ""
        except Exception as e:  # noqa: BLE001
            return None, _msg(e)


def _msg(e: Exception) -> str:
    body = getattr(e, "body", None)
    if isinstance(body, dict):
        err = body.get("error", body)
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
    return str(getattr(e, "message", "") or e)
