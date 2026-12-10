"""AnomalyAgent —— 异常模式识别。

和 PolicyAgent 的区别：它不判断「是否符合标准」，而是找「这张单据哪里不正常」。
重复报销、连号、行程外消费、异地消费、金额对不上，这些都不一定违反某条金额标准，
但都是财务舞弊的典型信号，必须交人工看。
"""

from __future__ import annotations

from ..rules import checks
from ..schemas import Claim, Finding
from .base import AuditContext, BaseAgent


class AnomalyAgent(BaseAgent):
    name = "AnomalyAgent"
    role = "异常模式与舞弊信号识别"

    def run(self, claim: Claim, ctx: AuditContext) -> tuple[list[Finding], str]:
        history = ctx.history_invoice_nos or None
        findings: list[Finding] = []
        findings += checks.check_duplicate(claim, history)
        findings += checks.check_consecutive_invoices(claim)
        findings += checks.check_trip_window(claim)
        findings += checks.check_city_match(claim)
        findings += checks.check_total_match(claim)

        if not findings:
            return [], f"未发现重复开票、连号聚集、行程外消费或金额不符等异常（比对历史台账 {len(ctx.history_invoice_nos)} 条）。"

        critical = [f for f in findings if f.severity.value == "critical"]
        head = f"发现 {len(findings)} 项异常"
        if critical:
            head += f"，其中 {len(critical)} 项为高风险（{'、'.join(f.code for f in critical)}）"
        return findings, head + "。"
