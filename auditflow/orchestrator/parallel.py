"""并行调度 —— 制度合规 / 异常识别 / 事实核验三路并发。

为什么这三路能并行：它们**只依赖单据本身**，彼此不读对方的结果。
- PolicyAgent：拿制度对照金额，不需要知道有没有重复票；
- AnomalyAgent：拿历史台账查重、查连号，不需要知道住宿标准；
- EvidenceAgent：判断事由与材料是否对得上，不需要知道超标多少。

真正必须串行的只有两处：Intake 在所有人之前（单据不可读就没得查），
Risk 在所有人之（必须先有全部发现才能定级）。

并发的另一层价值是**故障隔离**：某一路失败（比如 LLM 超时），
另外两路的发现仍然可用，失败降级成 warning，整单照常出结论。
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from ..agents.base import AuditContext, BaseAgent
from ..schemas import AgentTrace, Claim, Finding


@dataclass
class AgentOutcome:
    agent: str
    role: str
    findings: list[Finding] = field(default_factory=list)
    summary: str = ""
    elapsed_ms: float = 0.0
    error: str | None = None

    @property
    def status(self) -> str:
        return "failed" if self.error else "ok"

    def to_trace(self) -> AgentTrace:
        return AgentTrace(
            agent=self.agent,
            role=self.role,
            status=self.status,  # type: ignore[arg-type]
            findings=len(self.findings),
            summary=self.summary,
            elapsed_ms=self.elapsed_ms,
            error=self.error,
        )


async def _run_one(agent: BaseAgent, claim: Claim, ctx: AuditContext, timeout: float) -> AgentOutcome:
    started = time.perf_counter()

    def work() -> tuple[list[Finding], str]:
        return agent.run(claim, ctx)

    try:
        # 规则计算很快，但 Agent 内部可能调模型（IO 密集），
        # 所以放线程里跑并加超时，避免单个 Agent 拖住整单。
        findings, summary = await asyncio.wait_for(asyncio.to_thread(work), timeout=timeout)
        return AgentOutcome(
            agent=agent.name,
            role=agent.role,
            findings=findings,
            summary=summary,
            elapsed_ms=(time.perf_counter() - started) * 1000,
        )
    except asyncio.TimeoutError:
        return AgentOutcome(
            agent=agent.name,
            role=agent.role,
            summary="执行超时，本路结论缺失。",
            elapsed_ms=(time.perf_counter() - started) * 1000,
            error=f"超时（>{timeout:.0f}s）",
        )
    except Exception as exc:  # noqa: BLE001 - 单路失败不阻断整单
        return AgentOutcome(
            agent=agent.name,
            role=agent.role,
            summary="执行异常，本路结论缺失。",
            elapsed_ms=(time.perf_counter() - started) * 1000,
            error=f"{type(exc).__name__}: {exc}",
        )


async def run_parallel(
    agents: list[BaseAgent],
    claim: Claim,
    ctx: AuditContext,
    timeout: float = 20.0,
) -> list[AgentOutcome]:
    tasks = [_run_one(a, claim, ctx, timeout) for a in agents]
    return list(await asyncio.gather(*tasks))
