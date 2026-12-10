"""补证复核循环 —— 这台「状态机」而不是一次 if。

稽核里最常见的处置不是「罚」也不是「放」，而是**「材料不够，先补」**。
所以流程必须有环：

    跑三路 → 汇总定级 → 有材料缺口？
        ├─ 否 → 出意见书
        └─ 是 → 生成补证清单 → 收到材料 → 重跑三路（缺口消失）→ 重新定级

这里的关键设计是**每轮都从单据重新判一次**，而不是在旧结论上打补丁。
因为补进来一张交通票，可能同时让「缺交通佐证」消失、又让「事由不符」浮出来 ——
只改增量会漏掉这种联动。

（演示环境的补证材料由样例数据模拟注入；真实系统里这一步是等人工上传，
接口和状态机完全一致，只是把「注入」换成「等待」。）
"""

from __future__ import annotations

import copy
from dataclasses import dataclass

from ..agents.base import AuditContext, BaseAgent
from ..agents.evidence_agent import evidence_requests
from ..agents.risk_agent import RiskAgent
from ..config import Settings
from ..schemas import Claim, Finding, Verdict
from .parallel import AgentOutcome, run_parallel


@dataclass
class ReviewOutcome:
    verdict: Verdict
    findings: list[Finding]
    rounds: int
    requests: list[str]
    outcomes: list[list[AgentOutcome]]
    round_notes: list[str]


async def run_review(
    claim: Claim,
    ctx: AuditContext,
    agents: list[BaseAgent],
    risk: RiskAgent,
    conf: Settings,
) -> ReviewOutcome:
    outcomes_by_round: list[list[AgentOutcome]] = []
    round_notes: list[str] = []
    verdict = Verdict()
    findings: list[Finding] = []
    requests: list[str] = []
    rounds = 0

    for round_index in range(conf.max_review_rounds + 1):
        rounds = round_index + 1
        ctx.round_index = round_index
        outcomes = await run_parallel(agents, claim, ctx, timeout=conf.agent_timeout)
        outcomes_by_round.append(outcomes)

        findings = [f for o in outcomes for f in o.findings]
        failures = [o for o in outcomes if o.error]
        if failures:
            ctx.notes.append(
                f"第 {rounds} 轮有 {len(failures)} 路 Agent 失败："
                + "；".join(f"{o.agent}({o.error})" for o in failures)
            )

        verdict = risk.assess(claim, findings)
        requests = evidence_requests(findings)

        if not requests:
            round_notes.append(f"第 {rounds} 轮：无材料缺口，直接定级为「{verdict.decision.value}」。")
            break

        if round_index >= conf.max_review_rounds:
            round_notes.append(
                f"第 {rounds} 轮：材料缺口仍存在，已达复核上限 {conf.max_review_rounds} 轮，转人工。"
            )
            break

        round_notes.append(
            f"第 {rounds} 轮：发现 {len(requests)} 项材料缺口，发出补证通知后重跑。"
        )
        # 演示环境：模拟收到补充材料
        ctx.supplemented.extend(_materials_for(requests))

    return ReviewOutcome(
        verdict=verdict,
        findings=findings,
        rounds=rounds,
        requests=requests if verdict.decision.value != "通过" else [],
        outcomes=outcomes_by_round,
        round_notes=round_notes,
    )


def _materials_for(requests: list[str]) -> list[str]:
    """从补证清单里抽出材料关键词，模拟为「已收到」。"""
    materials: list[str] = []
    for req in requests:
        head = req.split("（")[0].strip()
        for token in head.replace("或", "、").split("、"):
            token = token.strip()
            if token:
                materials.append(token)
    return list(dict.fromkeys(materials))


def clone_context(ctx: AuditContext) -> AuditContext:
    """复核可能重跑，给每次外部调用一份干净的上下文副本。"""
    return copy.deepcopy(ctx)
