"""PolicyAgent —— 制度合规比对。

只做「对照制度条款判定是否超标」，不做揣测、不做主观推断。
把制度判定和异常识别拆成两个 Agent，是为了职责清晰：
制度问题要退回补正或按标准核减，异常问题要走人工复核，处置路径不同。
"""

from __future__ import annotations

from ..rules import checks
from ..schemas import Claim, Finding
from .base import AuditContext, BaseAgent


class PolicyAgent(BaseAgent):
    name = "PolicyAgent"
    role = "报销制度合规比对"

    def run(self, claim: Claim, ctx: AuditContext) -> tuple[list[Finding], str]:
        findings: list[Finding] = []
        findings += checks.check_lodging_standard(claim)
        findings += checks.check_entertain_standard(claim)
        findings += checks.check_invoice_age(claim)
        findings += checks.check_invoice_title(claim)
        findings += checks.check_large_invoice(claim)

        if not findings:
            return [], "住宿、招待、开票时限、抬头、大额审批五项标准均未发现超限。"

        total = sum(f.amount_involved for f in findings)
        codes = "、".join(sorted({f.code for f in findings}))
        return findings, f"命中 {len(findings)} 条制度问题（{codes}），涉及金额合计 {total:.2f} 元。"
