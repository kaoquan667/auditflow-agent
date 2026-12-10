#!/usr/bin/env python3
"""稽核通命令行入口。

    python cli.py                       # 跑全部样本单据
    python cli.py --case CLM-2026-1104  # 只跑一张
    python cli.py --list                # 列出样本单据
"""

from __future__ import annotations

import argparse
import sys

from auditflow.config import settings
from auditflow.data.claims import CLAIMS, claim_ids
from auditflow.orchestrator.pipeline import AuditPipeline
from auditflow.schemas import AuditResult

DIM, B, CYAN, GREEN, YELLOW, RED, OFF = (
    "\033[2m", "\033[1m", "\033[36m", "\033[32m", "\033[33m", "\033[31m", "\033[0m"
)
DECISION_COLOR = {"通过": GREEN, "退回补正": YELLOW, "转人工复核": RED}
SEV_LABEL = {"critical": "高风险", "major": "需处理", "minor": "提示"}


def render(result: AuditResult, verbose: bool = True) -> None:
    color = DECISION_COLOR.get(result.decision.value, "")
    print()
    print(f"{B}{result.claim_id}{OFF}  {result.employee}"
          f" ｜ 申报 {result.declared_total:.2f} 元")
    print(f"结论 {color}{result.decision.value}{OFF}"
          f" ｜ 风险 {result.risk_level.value}（分 {result.risk_score}）"
          f" ｜ 建议实报 {result.approved_amount:.2f} 元"
          f" ｜ {result.timeline_ms:.0f}ms"
          f" ｜ 复核 {result.review_rounds} 轮")

    if verbose:
        print(f"\n{B}Agent 执行轨迹{OFF}")
        for t in result.traces:
            mark = f"{GREEN}✓{OFF}" if t.status == "ok" else f"{RED}✗{OFF}"
            print(f"  {mark} {CYAN}{t.agent:<14}{OFF} {t.role}"
                  f"  {t.elapsed_ms:>6.1f}ms"
                  + (f"  {DIM}{t.findings} 项发现{OFF}" if t.findings else ""))
            if t.summary:
                print(f"      {DIM}{t.summary[:110]}{OFF}")

        if result.findings:
            print(f"\n{B}发现明细{OFF}")
            for f in result.findings:
                tag = {"critical": f"{RED}高风险{OFF}", "major": f"{YELLOW}需处理{OFF}",
                       "minor": f"{DIM}提示{OFF}"}[f.severity.value]
                gap = f" {DIM}[材料不全]{OFF}" if f.evidence_gap else ""
                print(f"  · [{tag}] {f.code} {f.title}{gap}")
                print(f"    {DIM}{f.detail}{OFF}")
                print(f"    {DIM}依据：{f.clause}{OFF}")

    print(f"\n{B}稽核意见书{OFF}")
    for line in result.narrative.splitlines():
        print(f"  {line}")

    if result.warnings:
        print(f"\n{YELLOW}过程提示{OFF}")
        for w in result.warnings:
            print(f"  - {w}")


def main() -> int:
    parser = argparse.ArgumentParser(description="稽核通 · 费用报销智能稽核")
    parser.add_argument("--case", help="指定报销单编号")
    parser.add_argument("--list", action="store_true", help="列出样本单据")
    parser.add_argument("--quiet", action="store_true", help="只输出意见书")
    args = parser.parse_args()

    if args.list:
        for c in CLAIMS:
            print(f"{c.claim_id}  {c.employee}（{c.department}）  {c.purpose}"
                  f"  {c.declared_total:.2f} 元  {len(c.invoices)} 张票")
        return 0

    pipeline = AuditPipeline()
    if not args.quiet:
        print(f"{B}稽核通{OFF} ｜ 模型："
              f"{'已配置 ' + settings.llm_model if settings.llm_available else '未配置，纯规则引擎'}"
              f" ｜ 复核上限 {settings.max_review_rounds} 轮")

    targets = [args.case] if args.case else claim_ids()
    results = []
    for cid in targets:
        r = pipeline.audit_case(cid)
        results.append(r)
        render(r, verbose=not args.quiet)

    if len(results) > 1 and not args.quiet:
        print(f"\n{'=' * 70}\n{B}汇总{OFF}")
        print(f"  {'单据':<16}{'结论':<10}{'风险':<6}{'申报':>10}{'建议实报':>11}{'轮次':>5}")
        for r in results:
            color = DECISION_COLOR.get(r.decision.value, "")
            print(f"  {r.claim_id:<16}{color}{r.decision.value:<8}{OFF}"
                  f"{r.risk_level.value:<6}{r.declared_total:>10.2f}"
                  f"{r.approved_amount:>11.2f}{r.review_rounds:>5}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
