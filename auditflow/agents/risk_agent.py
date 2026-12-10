"""RiskAgent —— 风险裁决。

前三个 Agent 各查各的，这里负责**汇总并给出处置结论**。
裁决顺序是刻意设计的：

    有 critical          → 转人工复核（钱可能有问题，机器无权放行）
    有材料不全 / major    → 退回补正（先要材料，再谈钱）
    只有 minor           → 通过，但提示

先看严重度再看分数，是因为「涉额 8000 元的重复报销」和「8 张连号发票」
在金额加权下可能分数接近，但处置完全不同。分数只用于排序和展示。
"""

from __future__ import annotations

from ..config import Settings
from ..schemas import Claim, Decision, Finding, RiskLevel, Severity, Verdict

SEVERITY_SCORE = {Severity.CRITICAL: 40, Severity.MAJOR: 15, Severity.MINOR: 5}


class RiskAgent:
    name = "RiskAgent"
    role = "风险定级与处置裁决"

    def __init__(self, conf: Settings, llm=None) -> None:
        self.conf = conf
        self.llm = llm

    def assess(self, claim: Claim, findings: list[Finding]) -> Verdict:
        findings = self._dedupe(findings)
        score = sum(SEVERITY_SCORE.get(f.severity, 5) for f in findings)
        by_sev = {
            s.value: sum(1 for f in findings if f.severity is s) for s in Severity
        }
        has_critical = by_sev[Severity.CRITICAL.value] > 0
        has_gap = any(f.evidence_gap for f in findings)
        has_major = by_sev[Severity.MAJOR.value] > 0

        if has_critical:
            level, decision = RiskLevel.HIGH, Decision.MANUAL
        elif has_gap or has_major:
            level, decision = RiskLevel.MEDIUM, Decision.RETURN
        else:
            level, decision = RiskLevel.LOW, Decision.PASS

        reason = self._reason(claim, findings, decision, score, has_gap)
        return Verdict(
            risk_score=score,
            risk_level=level,
            decision=decision,
            findings=findings,
            by_severity=by_sev,
            reason=reason,
        )

    # ---------- 内部 ----------
    @staticmethod
    def _dedupe(findings: list[Finding]) -> list[Finding]:
        """同一规则命中同一张发票只计一次，避免 5 张连号票把分数刷满。"""
        seen: set[tuple[str, str | None]] = set()
        out: list[Finding] = []
        for f in findings:
            key = (f.code, f.invoice_no)
            if key in seen:
                continue
            seen.add(key)
            out.append(f)
        return out

    def _reason(self, claim: Claim, findings: list[Finding], decision: Decision,
                score: int, has_gap: bool) -> str:
        if not findings:
            return f"共 {len(claim.invoices)} 张票据，未触发任何制度或异常规则，建议直接通过。"

        top = sorted(findings, key=lambda f: (f.severity is not Severity.CRITICAL, -f.amount_involved))[:3]
        bullets = "；".join(f"{f.code} {f.title}" for f in top)
        base = f"风险分 {score}，命中 {len(findings)} 项（{bullets}）。"
        if decision is Decision.MANUAL:
            base += "存在高风险事项，机器不做放行，转人工复核。"
        elif decision is Decision.RETURN:
            if has_gap:
                base += "存在材料缺失，先退回补证；补齐后可重新稽核。"
            else:
                base += "存在超标准或不合规项，退回补正或按标准核减。"
        else:
            base += "仅有提示级问题，不影响通过。"

        template = base
        if self.llm is not None and getattr(self.llm, "enabled", False):
            text = self.llm.ask(
                "你是财务共享中心的稽核主管。基于给定的规则命中情况，写 2-3 句裁决理由，"
                "要指出最关键的风险点，不要编造事实。",
                f"报销单 {claim.claim_id}，申报 {claim.declared_total:.2f} 元。\n"
                f"规则命中：\n" + "\n".join(f"- {f.code} {f.title}：{f.detail}" for f in findings),
                fallback=template,
            )
            return text or template
        return template
