"""IntakeAgent —— 单据结构化与完整性校验。

它是整条流水线的第一道关：后面所有 Agent 都假设「单据是可读的」。
如果单据本身缺字段、金额非正、没有明细，那么继续做制度比对没有意义，
应该立刻退回。这就是把它放在串行段而不是并发段的原因。
"""

from __future__ import annotations

from ..schemas import Claim, Finding, Severity
from .base import AuditContext, BaseAgent


class IntakeAgent(BaseAgent):
    name = "IntakeAgent"
    role = "单据解析与完整性校验"

    def run(self, claim: Claim, ctx: AuditContext) -> tuple[list[Finding], str]:
        findings: list[Finding] = []

        if not claim.invoices:
            findings.append(
                Finding(
                    code="C-00",
                    clause="《费用报销管理办法》第 3 条",
                    severity=Severity.CRITICAL,
                    title="单据无任何票据",
                    detail="报销单未附任何发票明细，无法进入稽核流程。",
                    agent=self.name,
                )
            )
            return findings, "单据无票据，已终止后续稽核。"

        missing = [
            label
            for label, value in (
                ("报销人", claim.employee),
                ("部门", claim.department),
                ("申报事由", claim.purpose),
            )
            if not str(value or "").strip()
        ]
        if missing:
            findings.append(
                Finding(
                    code="C-00",
                    clause="《费用报销管理办法》第 3 条",
                    severity=Severity.MAJOR,
                    title="单据必填信息缺失",
                    detail=f"缺失字段：{'、'.join(missing)}。",
                    agent=self.name,
                )
            )

        bad_amount = [i for i in claim.invoices if i.amount <= 0]
        for inv in bad_amount:
            findings.append(
                Finding(
                    code="C-00",
                    clause="《费用报销管理办法》第 3 条",
                    severity=Severity.MAJOR,
                    title="发票金额异常",
                    detail=f"发票 {inv.invoice_no} 金额为 {inv.amount:.2f} 元，应大于 0。",
                    invoice_no=inv.invoice_no,
                    agent=self.name,
                )
            )

        # 票据构成概览，供后续 Agent 与报告使用
        by_cat: dict[str, int] = {}
        for inv in claim.invoices:
            by_cat[inv.category.value] = by_cat.get(inv.category.value, 0) + 1
        comp = "、".join(f"{k}{v}张" for k, v in sorted(by_cat.items()))
        summary = (
            f"共 {len(claim.invoices)} 张票据（{comp}），票面合计 {claim.computed_total:.2f} 元，"
            f"申报 {claim.declared_total:.2f} 元。"
        )
        if findings:
            summary = f"发现 {len(findings)} 项完整性问题；" + summary
        return findings, summary
