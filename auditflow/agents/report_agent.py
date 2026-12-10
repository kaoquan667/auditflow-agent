"""ReportAgent —— 稽核意见书生成。

它的输出是给人看的（财务复核、部门负责人、内审），所以必须做到三条：
1. 每个结论后面跟条款号，便于对质；
2. 违规金额与申报金额分开写，避免「一笔超标覆盖全单」的误读；
3. 处置建议要可执行（补什么材料、核减多少、找谁批）。

这里还做了一个容易被忽略的区分：**程序性问题不等于实质违规**。
发票超期、抬头写错、缺审批，正确处置是退回说明或补审批，
而不是把这张票上的钱全扣掉。所以核减金额只统计「实质性违规」的规则，
程序性问题单独列成补正事项 —— 这个区分直接决定了核减结果合不合理。
"""

from __future__ import annotations

from ..config import Settings
from ..schemas import Claim, Decision, Finding, Verdict

# 实质性违规：这些规则的涉及金额可以核减
DEDUCTIBLE_CODES = {
    "C-01",  # 住宿超标 → 核减超出部分
    "C-02",  # 招待超标
    "C-05",  # 重复报销 → 全额核减
    "C-07",  # 行程外消费
    "C-08",  # 异地消费
    "C-09",  # 事由与票种不符
    "C-11",  # 金额不符
}

# 程序性问题：核减之外的处理方式
PROCEDURAL_CODES = {
    "C-03": "发票超期，需申报人书面说明延迟原因",
    "C-04": "发票抬头不合规，需供应商重开或出具说明",
    "C-06": "连号发票，需附消费清单与书面说明",
    "C-10": "大额发票，需补部门负责人书面审批",
    "C-12": "招待费占比过高，需说明招待对象与业务背景",
}


class ReportAgent:
    name = "ReportAgent"
    role = "稽核意见书撰写"

    def __init__(self, conf: Settings, llm=None) -> None:
        self.conf = conf
        self.llm = llm

    def run(self, claim: Claim, verdict: Verdict, evidence_requests: list[str]) -> tuple[str, float]:
        """返回 (意见书正文, 建议核减金额)。"""
        deductible = round(
            sum(
                f.amount_involved
                for f in verdict.findings
                if f.code in DEDUCTIBLE_CODES and not f.evidence_gap
            ),
            2,
        )
        deductible = min(deductible, claim.declared_total)
        # 程序性事项按规则去重：3 张发票都超期，处置办法是同一条
        procedural: list[tuple[Finding, str]] = []
        seen_codes: set[str] = set()
        for f in verdict.findings:
            if f.code in PROCEDURAL_CODES and f.code not in seen_codes:
                seen_codes.add(f.code)
                procedural.append((f, PROCEDURAL_CODES[f.code]))

        lines: list[str] = []
        lines.append(f"稽核结论：{verdict.decision.value}｜风险等级 {verdict.risk_level.value}"
                     f"（风险分 {verdict.risk_score}）")
        lines.append("")
        lines.append("一、单据概况")
        lines.append(
            f"{claim.employee}（{claim.department}）于 {claim.submitted_at} 提交 {claim.claim_id}，"
            f"事由「{claim.purpose}」"
            + (f"，行程 {claim.trip_start} 至 {claim.trip_end}，目的地 {claim.destination}" if claim.trip_start else "")
            + f"。共 {len(claim.invoices)} 张票据，申报金额 {claim.declared_total:.2f} 元。"
        )

        lines.append("")
        lines.append("二、发现问题")
        if not verdict.findings:
            lines.append("未发现违反报销制度或异常的事项。")
        else:
            for idx, f in enumerate(verdict.findings, 1):
                tag = {"critical": "高风险", "major": "需处理", "minor": "提示"}[f.severity.value]
                gap = "（材料不全）" if f.evidence_gap else ""
                lines.append(f"{idx}. [{tag}] {f.title}{gap}")
                lines.append(f"   依据：{f.clause}")
                lines.append(f"   说明：{f.detail}")
                if f.amount_involved:
                    lines.append(f"   涉及金额：{f.amount_involved:.2f} 元")
                lines.append(f"   发现方：{f.agent}｜规则编号 {f.code}")

        lines.append("")
        lines.append("三、处置建议")
        if verdict.decision is Decision.PASS:
            lines.append("建议按申报金额通过，无需核减。")
        elif verdict.decision is Decision.RETURN:
            if evidence_requests:
                lines.append("1）先退回补充材料，补齐后重新稽核：")
                for item in evidence_requests:
                    lines.append(f"   · {item}")
            if procedural:
                lines.append(("2）" if evidence_requests else "1）") + "同时要求补正以下程序性事项（不涉及金额核减）：")
                for f, advice in procedural:
                    lines.append(f"   · {f.code} {f.title}：{advice}")
            if deductible > 0:
                lines.append(
                    f"建议核减 {deductible:.2f} 元（实质性违规涉及金额），"
                    f"实报 {max(claim.declared_total - deductible, 0):.2f} 元。"
                )
            elif not evidence_requests and not procedural:
                lines.append("待材料补齐后按实际合规金额报销。")
            else:
                lines.append("完成上述补证/补正后，本单可按申报金额重新审核，暂不核减。")
        else:
            lines.append("存在高风险事项，机器不予放行，转财务经理与内审人工复核。")
            if procedural:
                lines.append("复核前须先补齐以下事项：")
                for f, advice in procedural:
                    lines.append(f"  · {f.code} {f.title}：{advice}")
            if deductible > 0:
                lines.append(f"复核前建议暂缓支付涉及金额 {deductible:.2f} 元。")

        narrative = "\n".join(lines)

        if self.llm is not None and getattr(self.llm, "enabled", False):
            polished = self.llm.ask(
                "你是财务共享中心稽核岗。把下面这份稽核意见书改写得更正式、更简洁，"
                "保留全部数字、条款号和处置建议，不得新增任何事实。",
                narrative,
                fallback="",
            )
            if polished and len(polished) > 80:
                narrative = polished

        return narrative, deductible
