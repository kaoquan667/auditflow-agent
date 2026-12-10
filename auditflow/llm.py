"""可选的 LLM 能力。

稽核的判定**不依赖模型**：制度是硬规则，用规则引擎判定才可复现、可审计。
模型在这里只做两件事：把结论写成更像人写的文字，以及在语义边界上给个参考意见。
这样即使没有 API Key，整条稽核链路依然完整可跑。
"""

from __future__ import annotations

import httpx

from .config import Settings


class LLM:
    def __init__(self, conf: Settings) -> None:
        self.conf = conf
        self.enabled = conf.llm_available
        if self.enabled:
            self.client = httpx.Client(
                base_url=conf.llm_base_url,
                timeout=conf.llm_timeout,
                headers={"Authorization": f"Bearer {conf.llm_api_key}"},
            )

    def ask(self, system: str, user: str, fallback: str = "") -> str:
        """失败一律回退到 fallback —— 稽核流程不能因为模型抖动而中断。"""
        if not self.enabled:
            return fallback
        try:
            resp = self.client.post(
                "/chat/completions",
                json={
                    "model": self.conf.llm_model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "temperature": 0.2,
                    "max_tokens": 900,
                },
            )
            if resp.status_code >= 400:
                return fallback
            data = resp.json()
            text = data["choices"][0]["message"].get("content") or ""
            return text.strip() or fallback
        except Exception:  # noqa: BLE001
            return fallback
