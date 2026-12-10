"""稽核流水线：把六个 Agent 串成一条可解释的链路。

    Intake（串行，把关）
        ↓
    Policy ∥ Anomaly ∥ Evidence（并发）
        ↓
    Risk（汇总定级）
        ↓
    ↺ 有材料缺口 → 补证 → 回到并发段（最多 N 轮）
        ↓
    Report（出意见书）

这条链路的形状不是拍脑袋定的，而是由**数据的依赖关系**决定的：
谁不读对方结果，谁就能并行；谁要拿全体结论，谁就必须在最后。
"""

from __future__ import annotations

import asyncio
import time

from ..agents.anomaly_agent import AnomalyAgent
from ..agents.base import AuditContext
from ..agents.evidence_agent import EvidenceAgent
from ..agents.intake import IntakeAgent
from ..agents.policy_agent import PolicyAgent
from ..agents.report_agent import ReportAgent
from ..agents.risk_agent import RiskAgent
from ..config import Settings, settings
from ..data.claims import HISTORY_INVOICE_NOS, get_claim
from ..llm import LLM
from ..schemas import AgentTrace, AuditResult, Claim
from .review_loop import run_review


class AuditPipeline:
    def __init__(self, conf: Settings | None = None) -> None:
        self.conf = conf or settings
        llm = LLM(self.conf)
        self.intake = IntakeAgent(self.conf, llm)
        # 这三路并发
        self.parallel_agents = [
            PolicyAgent(self.conf, llm),
            AnomalyAgent(self.conf, llm),
            EvidenceAgent(self.conf, llm),
        ]
        self.risk = RiskAgent(self.conf, llm)
        self.report = ReportAgent(self.conf, llm)
        self.history = set(HISTORY_INVOICE_NOS)

    # ---------- 主流程 ----------
    async def audit(self, claim: Claim) -> AuditResult:
        started = time.perf_counter()
        ctx = AuditContext(conf=self.conf, history_invoice_nos=self.history)
        traces: list[AgentTrace] = []
        warnings: list[str] = []

        # ① Intake：单据不可读就不必往下走
        t0 = time.perf_counter()
        intake_findings, intake_summary = self.intake.run(claim, ctx)
        traces.append(
            AgentTrace(
                agent=self.intake.name,
                role=self.intake.role,
                findings=len(intake_findings),
                summary=intake_summary,
                elapsed_ms=(time.perf_counter() - t0) * 1000,
            )
        )
        fatal = [f for f in intake_findings if f.code == "C-00" and f.severity.value == "critical"]
        if fatal:
            verdict = self.risk.assess(claim, intake_findings)
            narrative, deductible = self.report.run(claim, verdict, [])
            return self._build(claim, verdict, narrative, deductible, traces, ctx, 1, started, [])

        # ② 并发段 + 补证循环
        review = await run_review(claim, ctx, self.parallel_agents, self.risk, self.conf)
        for round_no, round_container in enumerate(review.outcomes, start=1):
            for outcome in round_container:
                trace = outcome.to_trace()
                trace.round_index = round_no
                traces.append(trace)
        traces.append(
            AgentTrace(
                agent=self.risk.name,
                role=self.risk.role,
                findings=len(review.verdict.findings),
                summary=review.verdict.reason,
            )
        )
        warnings.extend(ctx.notes)

        # ③ Report
        t2 = time.perf_counter()
        narrative, deductible = self.report.run(claim, review.verdict, review.requests)
        traces.append(
            AgentTrace(
                agent=self.report.name,
                role=self.report.role,
                summary=f"意见书 {len(narrative)} 字，建议核减 {deductible:.2f} 元",
                elapsed_ms=(time.perf_counter() - t2) * 1000,
            )
        )

        result = self._build(
            claim, review.verdict, narrative, deductible, traces, ctx,
            review.rounds, started, review.requests, review.round_notes,
        )
        result.warnings.extend(warnings)
        if review.requests and review.verdict.decision.value != "通过":
            result.warnings.append(
                f"第 {review.rounds} 轮结束时仍有 {len(review.requests)} 项材料缺口，需人工确认。"
            )
        return result

    def audit_sync(self, claim: Claim) -> AuditResult:
        return asyncio.run(self.audit(claim))

    def audit_case(self, claim_id: str) -> AuditResult:
        return self.audit_sync(get_claim(claim_id))

    # ---------- 组装 ----------
    def _build(self, claim, verdict, narrative, deductible, traces, ctx, rounds,
               started, requests, round_notes=None) -> AuditResult:
        result = AuditResult(
            claim_id=claim.claim_id,
            employee=claim.employee,
            decision=verdict.decision,
            risk_level=verdict.risk_level,
            risk_score=verdict.risk_score,
            findings=verdict.findings,
            narrative=narrative,
            evidence_requests=requests,
            review_rounds=rounds,
            traces=traces,
            timeline_ms=(time.perf_counter() - started) * 1000,
            mode="llm" if self.conf.llm_available else "rule",
            warnings=list(ctx.notes),
            declared_total=claim.declared_total,
            approved_amount=round(max(claim.declared_total - deductible, 0.0), 2),
        )
        if round_notes:
            result.warnings.extend(round_notes)
        return result
