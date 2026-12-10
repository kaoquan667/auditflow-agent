"""规则引擎：把制度条款实现成一个个可单独测试的函数。

每条检查都返回 Finding 列表（而不是抛异常或返回 bool），原因有三：
1. 一张单据可能同时违反多条，需要一次全查出来，不能查到一个就返回；
2. Finding 自带条款号与涉及金额，报告和前端可以直接用；
3. 「材料不全」与「确实违规」在业务上是两种处置（退回补证 vs. 转人工），
   所以用 evidence_gap 标记区分，而不是混在一起。
"""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

from ..data.claims import HISTORY_INVOICE_NOS
from ..schemas import Claim, Finding, InvoiceCategory, Severity
from . import policy

# --------------------------------------------------------------------------
# 制度合规类（PolicyAgent）
# --------------------------------------------------------------------------


def check_lodging_standard(claim: Claim) -> list[Finding]:
    """住宿是否超标准。按「住宿总额 ÷ 住宿晚数」判定，而不是看单张发票金额。"""
    lodging = [i for i in claim.invoices if i.category is InvoiceCategory.LODGING]
    if not lodging:
        return []

    nights = 1
    if claim.trip_start and claim.trip_end:
        nights = max(1, (claim.trip_end - claim.trip_start).days)
    else:
        nights = max(1, len(lodging))

    total = sum(i.amount for i in lodging)
    cap, clause_note = policy.lodging_cap(claim.destination or lodging[0].city)
    allowed = cap * nights
    if total <= allowed:
        return []

    over = round(total - allowed, 2)
    severity = Severity.CRITICAL if total > allowed * 1.5 else Severity.MAJOR
    return [
        Finding(
            code="C-01",
            clause=clause_note,
            severity=severity,
            title="住宿费超出标准",
            detail=(
                f"{claim.destination or lodging[0].city} 住宿 {nights} 晚共 {total:.2f} 元，"
                f"人均每晚上限 {cap:.0f} 元（合计上限 {allowed:.2f} 元），超出 {over:.2f} 元。"
            ),
            amount_involved=over,
            agent="PolicyAgent",
        )
    ]


def check_entertain_standard(claim: Claim) -> list[Finding]:
    """业务招待：单次总额上限 + 占报销总额比例上限。"""
    findings: list[Finding] = []
    entertain = [i for i in claim.invoices if i.category is InvoiceCategory.ENTERTAIN]
    if not entertain:
        return findings

    for inv in entertain:
        if inv.amount > policy.MEAL_TOTAL_CAP:
            findings.append(
                Finding(
                    code="C-02",
                    clause=policy.CLAUSES["C-02"],
                    severity=Severity.MAJOR,
                    title="单次业务招待超总额上限",
                    detail=f"发票 {inv.invoice_no} 金额 {inv.amount:.2f} 元，超过单次 {policy.MEAL_TOTAL_CAP:.0f} 元上限。",
                    amount_involved=round(inv.amount - policy.MEAL_TOTAL_CAP, 2),
                    invoice_no=inv.invoice_no,
                    agent="PolicyAgent",
                )
            )

    total = claim.computed_total
    entertain_sum = sum(i.amount for i in entertain)
    if total > 0:
        ratio = entertain_sum / total
        if ratio > policy.ENTERTAIN_RATIO_CAP:
            findings.append(
                Finding(
                    code="C-12",
                    clause=policy.CLAUSES["C-12"],
                    severity=Severity.MAJOR,
                    title="业务招待费占比过高",
                    detail=(
                        f"招待费 {entertain_sum:.2f} 元占本次报销总额 {total:.2f} 元的 {ratio:.1%}，"
                        f"超过 {policy.ENTERTAIN_RATIO_CAP:.0%} 上限。"
                    ),
                    amount_involved=round(entertain_sum - total * policy.ENTERTAIN_RATIO_CAP, 2),
                    agent="PolicyAgent",
                )
            )
    return findings


def check_invoice_age(claim: Claim) -> list[Finding]:
    """发票是否超期。"""
    findings = []
    for inv in claim.invoices:
        gap = policy.days_between(inv.invoice_date, claim.submitted_at)
        if gap > policy.INVOICE_VALID_DAYS:
            findings.append(
                Finding(
                    code="C-03",
                    clause=policy.CLAUSES["C-03"],
                    severity=Severity.MAJOR,
                    title="发票超期报销",
                    detail=(
                        f"发票 {inv.invoice_no} 开票日期 {inv.invoice_date}，距提交日 "
                        f"{claim.submitted_at} 已 {gap} 天，超过 {policy.INVOICE_VALID_DAYS} 天时限。"
                    ),
                    amount_involved=inv.amount,
                    invoice_no=inv.invoice_no,
                    agent="PolicyAgent",
                )
            )
    return findings


def check_invoice_title(claim: Claim) -> list[Finding]:
    """抬头是否为公司全称。"""
    findings = []
    for inv in claim.invoices:
        if inv.title.strip() != policy.COMPANY_TITLE:
            findings.append(
                Finding(
                    code="C-04",
                    clause=policy.CLAUSES["C-04"],
                    severity=Severity.MAJOR,
                    title="发票抬头不合规",
                    detail=f"发票 {inv.invoice_no} 抬头为「{inv.title}」，须为公司全称「{policy.COMPANY_TITLE}」。",
                    amount_involved=inv.amount,
                    invoice_no=inv.invoice_no,
                    agent="PolicyAgent",
                )
            )
    return findings


def check_large_invoice(claim: Claim) -> list[Finding]:
    """单张大额发票是否附带负责人审批。"""
    findings = []
    has_lead_approval = any("负责人" in a or "总经理" in a for a in claim.approvals)
    for inv in claim.invoices:
        if inv.amount >= policy.LARGE_INVOICE_THRESHOLD and not has_lead_approval:
            findings.append(
                Finding(
                    code="C-10",
                    clause=policy.CLAUSES["C-10"],
                    severity=Severity.MAJOR,
                    title="大额发票缺少负责人审批",
                    detail=(
                        f"发票 {inv.invoice_no} 金额 {inv.amount:.2f} 元达到 "
                        f"{policy.LARGE_INVOICE_THRESHOLD:.0f} 元审批线，未见部门负责人书面审批。"
                    ),
                    amount_involved=inv.amount,
                    invoice_no=inv.invoice_no,
                    agent="PolicyAgent",
                )
            )
    return findings


# --------------------------------------------------------------------------
# 异常检测类（AnomalyAgent）
# --------------------------------------------------------------------------


def check_duplicate(claim: Claim, history: set[str] | None = None) -> list[Finding]:
    """跨单据查重：同一发票号是否已报销过。"""
    history = HISTORY_INVOICE_NOS if history is None else history
    findings = []
    seen: dict[str, int] = {}
    for inv in claim.invoices:
        seen[inv.invoice_no] = seen.get(inv.invoice_no, 0) + 1
        if inv.invoice_no in history:
            findings.append(
                Finding(
                    code="C-05",
                    clause=policy.CLAUSES["C-05"],
                    severity=Severity.CRITICAL,
                    title="发票已报销过（重复报销）",
                    detail=(
                        f"发票 {inv.invoice_no}（{inv.merchant}，{inv.amount:.2f} 元）"
                        "已存在于历史已报销台账中，本次属于重复提交。"
                    ),
                    amount_involved=inv.amount,
                    invoice_no=inv.invoice_no,
                    agent="AnomalyAgent",
                )
            )
    for no, cnt in seen.items():
        if cnt > 1 and no not in history:
            findings.append(
                Finding(
                    code="C-05",
                    clause=policy.CLAUSES["C-05"],
                    severity=Severity.CRITICAL,
                    title="同一单据内发票重复",
                    detail=f"发票 {no} 在本单据内出现 {cnt} 次。",
                    invoice_no=no,
                    agent="AnomalyAgent",
                )
            )
    return findings


def _serial_tail(invoice_no: str) -> int | None:
    """取发票号尾部流水号，用于判连号。"""
    digits = ""
    for ch in reversed(invoice_no):
        if ch.isdigit():
            digits = ch + digits
        elif digits:
            break
    return int(digits) if digits else None


def check_consecutive_invoices(claim: Claim) -> list[Finding]:
    """同一商户、同一天、流水号连续的发票达到阈值需说明。"""
    groups: dict[tuple[str, object], list] = {}
    for inv in claim.invoices:
        groups.setdefault((inv.merchant, inv.invoice_date), []).append(inv)

    findings = []
    for (merchant, inv_date), items in groups.items():
        if len(items) < policy.RECEIPT_CHAIN_LIMIT:
            continue
        tails = [_serial_tail(i.invoice_no) for i in items]
        if any(t is None for t in tails):
            continue
        ordered = sorted(tails)
        consecutive = all(ordered[i + 1] - ordered[i] == 1 for i in range(len(ordered) - 1))
        if not consecutive:
            continue
        total = sum(i.amount for i in items)
        findings.append(
            Finding(
                code="C-06",
                clause=policy.CLAUSES["C-06"],
                severity=Severity.MAJOR,
                title="同商户连续连号发票",
                detail=(
                    f"{merchant} 于 {inv_date} 开具 {len(items)} 张连续连号发票"
                    f"（{items[0].invoice_no} 起），合计 {total:.2f} 元，未附书面说明。"
                ),
                amount_involved=total,
                invoice_no=items[0].invoice_no,
                agent="AnomalyAgent",
            )
        )
    return findings


def check_trip_window(claim: Claim) -> list[Finding]:
    """发票日期是否落在行程内（前后放宽 1 天）。"""
    if not claim.trip_start or not claim.trip_end:
        return []
    low = claim.trip_start - timedelta(days=1)
    high = claim.trip_end + timedelta(days=1)
    findings = []
    for inv in claim.invoices:
        if inv.invoice_date < low or inv.invoice_date > high:
            findings.append(
                Finding(
                    code="C-07",
                    clause=policy.CLAUSES["C-07"],
                    severity=Severity.CRITICAL,
                    title="消费日期不在出差行程内",
                    detail=(
                        f"发票 {inv.invoice_no} 日期 {inv.invoice_date} 不在行程 "
                        f"{claim.trip_start} 至 {claim.trip_end} 期间，无法与本次出差关联。"
                    ),
                    amount_involved=inv.amount,
                    invoice_no=inv.invoice_no,
                    agent="AnomalyAgent",
                )
            )
    return findings


def check_city_match(claim: Claim) -> list[Finding]:
    """消费地是否与出差地一致。"""
    if not claim.destination:
        return []
    findings = []
    for inv in claim.invoices:
        if inv.city and inv.city != claim.destination:
            findings.append(
                Finding(
                    code="C-08",
                    clause=policy.CLAUSES["C-08"],
                    severity=Severity.CRITICAL,
                    title="消费地与出差地不一致",
                    detail=(
                        f"发票 {inv.invoice_no}（{inv.merchant}）消费地「{inv.city}」，"
                        f"与申报出差地「{claim.destination}」不符。"
                    ),
                    amount_involved=inv.amount,
                    invoice_no=inv.invoice_no,
                    agent="AnomalyAgent",
                )
            )
    return findings


def check_total_match(claim: Claim) -> list[Finding]:
    """申报金额与票据合计是否一致。"""
    computed = claim.computed_total
    diff = round(abs(claim.declared_total - computed), 2)
    if diff < 0.01:
        return []
    return [
        Finding(
            code="C-11",
            clause=policy.CLAUSES["C-11"],
            severity=Severity.MAJOR,
            title="申报金额与票据合计不符",
            detail=f"申报 {claim.declared_total:.2f} 元，票据合计 {computed:.2f} 元，差额 {diff:.2f} 元。",
            amount_involved=diff,
            agent="AnomalyAgent",
        )
    ]


# --------------------------------------------------------------------------
# 事实核验类（EvidenceAgent）
# --------------------------------------------------------------------------


def check_purpose_category(claim: Claim) -> list[Finding]:
    """申报事由与票据类型是否匹配。

    「其他」类别（快递、打印等杂费）不参与判定：它在任何事由下都可能出现，
    一律按不符处理会造成大量误报 —— 误报比漏报更消耗稽核人员的信任。
    """
    allowed = policy.allowed_categories(claim.purpose)
    findings = []
    offenders = [
        i for i in claim.invoices
        if i.category is not InvoiceCategory.OTHER and i.category.value not in allowed
    ]
    if not offenders:
        return findings

    by_cat = Counter(i.category.value for i in offenders)
    total = sum(i.amount for i in offenders)
    cats = "、".join(f"{c}（{n} 张）" for c, n in by_cat.items())
    findings.append(
        Finding(
            code="C-09",
            clause=policy.CLAUSES["C-09"],
            severity=Severity.CRITICAL,
            title="票据类型与申报事由不符",
            detail=(
                f"申报事由为「{claim.purpose}」，允许的票据类型为 {'、'.join(sorted(allowed))}，"
                f"但出现了 {cats}，合计 {total:.2f} 元。"
            ),
            amount_involved=total,
            agent="EvidenceAgent",
        )
    )
    return findings


def check_travel_proof(claim: Claim) -> list[Finding]:
    """有出差行程却无交通票据 → 属于材料不全，而不是直接判违规。"""
    if not claim.trip_start or not claim.trip_end:
        return []
    has_travel = any(i.category is InvoiceCategory.TRAVEL for i in claim.invoices)
    if has_travel:
        return []
    has_doc = any("交通" in a or "行程单" in a for a in claim.attachments)
    if has_doc:
        return []
    return [
        Finding(
            code="C-13",
            clause=policy.CLAUSES["C-13"],
            severity=Severity.MAJOR,
            title="缺少交通票据佐证",
            detail=(
                f"申报 {claim.trip_start} 至 {claim.trip_end} 出差至 {claim.destination or '—'}，"
                "但单据中既无交通类发票，也未附行程单，无法证明行程真实发生。"
            ),
            agent="EvidenceAgent",
            evidence_gap=True,
        )
    ]


def check_weekend_entertain(claim: Claim) -> list[Finding]:
    """周末发生的业务招待需要额外说明（常见于虚构招待）。

    已经补过「客户单位名称与洽谈记录」就不再重复要求 —— 否则补证循环
    会陷入「补了还报、报了再补」的空转，轮次耗尽后误判为未处理。
    """
    supplied = any(
        ("洽谈记录" in a) or ("客户名单" in a) or ("客户单位" in a)
        for a in claim.attachments
    )
    if supplied:
        return []

    findings = []
    for inv in claim.invoices:
        if inv.category is InvoiceCategory.ENTERTAIN and inv.invoice_date.weekday() >= 5:
            findings.append(
                Finding(
                    code="C-02",
                    clause=policy.CLAUSES["C-02"],
                    severity=Severity.MINOR,
                    title="周末发生业务招待",
                    detail=(
                        f"发票 {inv.invoice_no} 日期 {inv.invoice_date} 为周末，"
                        "业务招待发生在非工作日，建议补充说明客户信息。"
                    ),
                    amount_involved=inv.amount,
                    invoice_no=inv.invoice_no,
                    agent="EvidenceAgent",
                    evidence_gap=True,
                )
            )
    return findings
