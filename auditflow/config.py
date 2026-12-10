"""稽核通运行配置。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=False)
ROOT = Path(__file__).resolve().parent.parent


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass
class Settings:
    llm_base_url: str = os.getenv("LLM_BASE_URL", "").rstrip("/")
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_model: str = os.getenv("LLM_MODEL", "")
    llm_timeout: int = _int("LLM_TIMEOUT", 45)

    # 单据提交日（用于计算报销时限），默认取运行当天
    submit_date: date = field(default_factory=date.today)

    max_review_rounds: int = _int("MAX_REVIEW_ROUNDS", 2)
    agent_timeout: float = float(os.getenv("AGENT_TIMEOUT", "20"))

    # 风控阈值
    risk_manual_threshold: int = _int("RISK_MANUAL_THRESHOLD", 60)
    risk_return_threshold: int = _int("RISK_RETURN_THRESHOLD", 25)

    @property
    def llm_available(self) -> bool:
        return bool(self.llm_base_url and self.llm_api_key and self.llm_model)


settings = Settings()
