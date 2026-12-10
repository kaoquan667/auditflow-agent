"""Agent 基类与共享上下文。

所有 Agent 遵循同一个契约：吃一张报销单 + 上下文，吐「发现列表 + 一句话小结」。
统一的契约带来三个好处：
- 编排层可以并发调度它们，不必关心内部差异；
- 某个 Agent 失败时，其余结果依然可用（失败降级为 warning）；
- 每个 Agent 的产出都能单独回归测试。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..config import Settings
from ..llm import LLM
from ..schemas import Claim, Finding


@dataclass
class AuditContext:
    """一次稽核任务中，所有 Agent 共享的只读信息 + 少量可变状态。"""

    conf: Settings
    history_invoice_nos: set[str] = field(default_factory=set)
    round_index: int = 0
    # 补证材料：复核循环每轮会追加，EvidenceAgent 据此重判
    supplemented: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


class BaseAgent:
    name: str = "BaseAgent"
    role: str = ""

    def __init__(self, conf: Settings, llm: LLM | None = None) -> None:
        self.conf = conf
        self.llm = llm or LLM(conf)

    def run(self, claim: Claim, ctx: AuditContext) -> tuple[list[Finding], str]:
        raise NotImplementedError

    # 供子类复用：给单据做一个适合喂给模型的紧凑描述
    @staticmethod
    def brief(claim: Claim) -> str:
        lines = [
            f"报销单 {claim.claim_id}｜{claim.employee}（{claim.department}）",
            f"事由：{claim.purpose}｜行程：{claim.trip_start or '—'} 至 {claim.trip_end or '—'}"
            f"｜目的地：{claim.destination or '—'}",
            f"申报总额 {claim.declared_total:.2f} 元，票据 {len(claim.invoices)} 张",
        ]
        for inv in claim.invoices:
            lines.append(
                f"  {inv.invoice_no} {inv.invoice_date} {inv.merchant} {inv.category.value} "
                f"{inv.amount:.2f} 元 抬头:{inv.title} 地:{inv.city or '—'}"
            )
        return "\n".join(lines)
