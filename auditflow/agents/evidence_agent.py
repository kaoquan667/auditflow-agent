"""EvidenceAgent —— 事实核验。

它回答的问题不是「合不合规」「奇不奇怪」，而是**「这件事到底发生过没有」**。
所以它处理的是「材料够不够支撑申报事由」，产出里 evidence_gap 标记的条目
会进入补证循环：先要材料，而不是直接判违规 —— 这是稽核和审计的区别。
"""

from __future__ import annotations

from ..rules import checks
from ..schemas import Claim, Finding
from .base import AuditContext, BaseAgent

GAP_MATERIAL = {
    "C-13": "交通票据或出差行程单",
    "C-02": "客户单位名称与洽谈记录",
    "C-09": "该笔消费的业务用途说明",
}


class EvidenceAgent(BaseAgent):
    name = "EvidenceAgent"
    role = "申报事由与材料真实性的交叉核验"

    def run(self, claim: Claim, ctx: AuditContext) -> tuple[list[Finding], str]:
        # 把补证材料并入单据再判一次：复核循环的每一轮都会走到这里
        merged = claim.model_copy(
            update={"attachments": list(claim.attachments) + list(ctx.supplemented)}
        )

        findings: list[Finding] = []
        findings += checks.check_purpose_category(merged)
        findings += checks.check_travel_proof(merged)
        findings += checks.check_weekend_entertain(merged)

        # 可选：让模型补一句语义判断（无 Key 时直接跳过，不影响判定）
        if self.llm.enabled and findings:
            hint = self.llm.ask(
                "你是费用稽核助手。只根据给定事实，用一句话说明这些发现可能意味着什么业务风险。不要编造事实。",
                self.brief(merged) + "\n\n发现：\n" + "\n".join(f"- {f.title}：{f.detail}" for f in findings),
                fallback="",
            )
            if hint:
                ctx.notes.append(f"[模型参考意见] {hint}")

        gaps = [f for f in findings if f.evidence_gap]
        if not findings:
            return [], "申报事由与票据类型相符，且行程佐证材料齐全。"
        if gaps and len(gaps) == len(findings):
            return findings, f"无直接违规，但 {len(gaps)} 项材料不足，需补充后方可判定。"
        return findings, f"发现 {len(findings)} 项事由/材料问题，其中 {len(gaps)} 项属于材料不全。"


def evidence_requests(findings: list[Finding]) -> list[str]:
    """把 evidence_gap 的发现翻译成给人看的补证清单。"""
    items: list[str] = []
    for f in findings:
        if not f.evidence_gap:
            continue
        material = GAP_MATERIAL.get(f.code, "相关说明材料")
        entry = f"{material}（对应规则 {f.code}：{f.title}）"
        if entry not in items:
            items.append(entry)
    return items
