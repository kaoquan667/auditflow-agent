"""稽核流水线测试。

每个用例对应一条业务判断，而不只是「函数能跑」：
- 合规的单不能误报（误报比漏报更伤稽核的可信度）
- 住宿超标只核减超出部分，不是整笔作废
- 程序性问题（超期、抬头）不核减，只要求补正
- 重复报销必须转人工，机器不放行
- 材料不全要走补证循环，补上之后结论应当改变
- 某一路 Agent 崩溃，其余结论仍然可用
"""

from __future__ import annotations

import asyncio
import copy

import pytest

from auditflow.agents.base import AuditContext, BaseAgent
from auditflow.config import Settings
from auditflow.data.claims import get_claim
from auditflow.orchestrator.parallel import run_parallel
from auditflow.orchestrator.pipeline import AuditPipeline
from auditflow.rules import checks
from auditflow.schemas import Claim, Decision, Finding, Severity


@pytest.fixture(scope="module")
def pipeline() -> AuditPipeline:
    return AuditPipeline(Settings(max_review_rounds=2))


def codes(result) -> set[str]:
    return {f.code for f in result.findings}


# ---------- 单条规则 ----------
def test_clean_claim_has_no_finding() -> None:
    claim = get_claim("CLM-2026-1101")
    findings = (
        checks.check_lodging_standard(claim)
        + checks.check_invoice_age(claim)
        + checks.check_invoice_title(claim)
        + checks.check_duplicate(claim, set())
        + checks.check_purpose_category(claim)
    )
    assert findings == [], f"合规单据被误报：{[f.title for f in findings]}"


def test_lodging_over_standard_amount_is_only_the_excess() -> None:
    claim = get_claim("CLM-2026-1102")  # 深圳 880×2，上限 600×2
    findings = checks.check_lodging_standard(claim)
    assert len(findings) == 1
    assert findings[0].amount_involved == pytest.approx(560.0)


def test_consecutive_invoices_require_note() -> None:
    claim = get_claim("CLM-2026-1104")  # 5 张连号商超发票
    findings = checks.check_consecutive_invoices(claim)
    assert any(f.code == "C-06" for f in findings)


def test_purpose_mismatch_flagged() -> None:
    claim = get_claim("CLM-2026-1104")  # 客户拜访却出现商超零售
    findings = checks.check_purpose_category(claim)
    assert any(f.code == "C-09" and f.severity is Severity.CRITICAL for f in findings)


def test_other_category_is_not_flagged() -> None:
    """快递费这类「其他」票据不应被当成事由不符。"""
    claim = get_claim("CLM-2026-1106")
    assert not any(f.code == "C-09" for f in checks.check_purpose_category(claim))


def test_expired_invoice_detected() -> None:
    claim = get_claim("CLM-2026-1105")  # 9 月发票，12 月提交
    findings = checks.check_invoice_age(claim)
    assert len(findings) == 3
    assert all(f.code == "C-03" for f in findings)


# ---------- 端到端裁决 ----------
def test_compliant_claim_passes(pipeline: AuditPipeline) -> None:
    result = pipeline.audit_case("CLM-2026-1101")
    assert result.decision is Decision.PASS
    assert result.approved_amount == pytest.approx(result.declared_total)
    assert result.findings == []


def test_lodging_claim_is_returned_with_partial_deduction(pipeline: AuditPipeline) -> None:
    result = pipeline.audit_case("CLM-2026-1102")
    assert result.decision is Decision.RETURN
    assert result.declared_total - result.approved_amount == pytest.approx(560.0)
    assert result.approved_amount > 0  # 不能整单归零


def test_duplicate_invoice_goes_to_manual_review(pipeline: AuditPipeline) -> None:
    result = pipeline.audit_case("CLM-2026-1103")
    assert result.decision is Decision.MANUAL
    assert "C-05" in codes(result)


def test_multi_violation_claim(pipeline: AuditPipeline) -> None:
    result = pipeline.audit_case("CLM-2026-1104")
    assert result.decision is Decision.MANUAL
    assert {"C-06", "C-09"} <= codes(result)
    assert result.review_rounds >= 1


def test_procedural_issues_are_not_deducted(pipeline: AuditPipeline) -> None:
    """超期与抬头问题属于程序性，核减应为 0，而不是把三张票都扣掉。"""
    result = pipeline.audit_case("CLM-2026-1105")
    assert result.decision is Decision.RETURN
    assert {"C-03", "C-04"} <= codes(result)
    assert result.approved_amount == pytest.approx(result.declared_total)


def test_evidence_gap_triggers_review_loop(pipeline: AuditPipeline) -> None:
    """缺交通票据 → 第 1 轮要求补证 → 补上后第 2 轮通过。"""
    result = pipeline.audit_case("CLM-2026-1106")
    assert result.review_rounds == 2
    assert result.decision is Decision.PASS
    assert any("补证" in w or "材料缺口" in w for w in result.warnings)


def test_review_loop_is_bounded() -> None:
    """把复核上限设为 0 时，缺口无法消除，应转人工而不是死循环。"""
    pipeline = AuditPipeline(Settings(max_review_rounds=0))
    result = pipeline.audit_case("CLM-2026-1106")
    assert result.review_rounds == 1
    assert result.decision in (Decision.RETURN, Decision.MANUAL)
    assert result.evidence_requests


def test_all_claims_produce_report(pipeline: AuditPipeline) -> None:
    from auditflow.data.claims import claim_ids

    for cid in claim_ids():
        r = pipeline.audit_case(cid)
        assert r.narrative
        assert "稽核结论" in r.narrative
        assert any(t.agent == "ReportAgent" for t in r.traces)


# ---------- 并发容错 ----------
class _Boom(BaseAgent):
    name = "BoomAgent"
    role = "故意失败"

    def run(self, claim: Claim, ctx: AuditContext):
        raise RuntimeError("模拟某一路 Agent 崩溃")


class _Ok(BaseAgent):
    name = "OkAgent"
    role = "正常"

    def run(self, claim: Claim, ctx: AuditContext):
        claim = copy.deepcopy(claim)
        return [Finding(code="T-01", clause="测试", severity=Severity.MINOR, title="t", detail="d")], "ok"


def test_one_agent_failure_does_not_break_others(pipeline: AuditPipeline) -> None:
    conf = pipeline.conf
    ctx = AuditContext(conf=conf)
    outcomes = asyncio.run(
        run_parallel([_Boom(conf), _Ok(conf)], get_claim("CLM-2026-1101"), ctx, timeout=5)
    )
    boom = next(o for o in outcomes if o.agent == "BoomAgent")
    ok = next(o for o in outcomes if o.agent == "OkAgent")
    assert boom.error is not None
    assert ok.error is None
    assert len(ok.findings) == 1
