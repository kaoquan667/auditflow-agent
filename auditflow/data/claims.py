"""样本报销单与历史已报销台账。

这是**合成数据**，用于演示稽核流程，不对应任何真实人员或交易。
但每张单据都按真实业务里会出现的问题来构造：超标、重复、连号、
事由不符、超期、材料不全 —— 这样规则引擎才有东西可查。
"""

from __future__ import annotations

from datetime import date

from ..schemas import Claim, Invoice, InvoiceCategory

SUBMIT_DATE = date(2026, 12, 10)

# 已报销台账：用于跨单据查重（同一发票号不能报两次）
HISTORY_INVOICE_NOS: set[str] = {
    "INV-2026-1012-01",
    "INV-2026-1018-07",
    "INV-2026-1103-03",  # 与 CLM-2026-1103 冲突，构成重复报销
    "INV-2026-1025-11",
    "INV-2026-1108-02",
}


def _inv(no: str, d: date, merchant: str, cat: InvoiceCategory, amount: float,
         city: str, title: str = "某某科技有限公司", tax: float | None = None) -> Invoice:
    return Invoice(
        invoice_no=no,
        invoice_date=d,
        merchant=merchant,
        category=cat,
        amount=amount,
        tax_amount=round(amount / 1.06 * 0.06, 2) if tax is None else tax,
        title=title,
        city=city,
    )


CLAIMS: list[Claim] = [
    # ① 完全合规：用来验证「不该误报」
    Claim(
        claim_id="CLM-2026-1101",
        employee="张伟",
        employee_id="E10231",
        department="华东销售部",
        purpose="上海客户拜访",
        trip_start=date(2026, 11, 3),
        trip_end=date(2026, 11, 5),
        destination="上海",
        submitted_at=SUBMIT_DATE,
        declared_total=2031.50,
        approvals=["直属主管：王磊", "部门负责人：周涛"],
        attachments=["行程单", "交通票据", "酒店水单"],
        invoices=[
            _inv("INV-2026-1103-01", date(2026, 11, 3), "铁路电子客票", InvoiceCategory.TRAVEL, 553.50, "上海"),
            _inv("INV-2026-1103-02", date(2026, 11, 3), "如家精选酒店", InvoiceCategory.LODGING, 1160.00, "上海"),
            _inv("INV-2026-1103-04", date(2026, 11, 4), "外婆家餐饮", InvoiceCategory.MEAL, 88.00, "上海"),
            _inv("INV-2026-1103-05", date(2026, 11, 4), "星巴克", InvoiceCategory.MEAL, 120.00, "上海"),
            _inv("INV-2026-1103-06", date(2026, 11, 5), "滴滴出行", InvoiceCategory.TRAVEL, 45.00, "上海"),
            _inv("INV-2026-1103-08", date(2026, 11, 5), "便利店", InvoiceCategory.MEAL, 65.00, "上海"),
        ],
    ),
    # ② 住宿明显超标：深圳 880/晚 × 2
    Claim(
        claim_id="CLM-2026-1102",
        employee="李娜",
        employee_id="E10887",
        department="市场部",
        purpose="深圳客户拜访",
        trip_start=date(2026, 11, 10),
        trip_end=date(2026, 11, 12),
        destination="深圳",
        submitted_at=SUBMIT_DATE,
        declared_total=3300.00,
        approvals=["直属主管：陈曦"],
        attachments=["行程单", "登机牌"],
        invoices=[
            _inv("INV-2026-1110-01", date(2026, 11, 10), "南方航空", InvoiceCategory.TRAVEL, 1280.00, "深圳"),
            _inv("INV-2026-1110-02", date(2026, 11, 10), "深圳湾万怡酒店", InvoiceCategory.LODGING, 1760.00, "深圳"),
            _inv("INV-2026-1111-03", date(2026, 11, 11), "海底捞", InvoiceCategory.MEAL, 260.00, "深圳"),
        ],
    ),
    # ③ 重复报销：INV-2026-1103-03 已在历史台账中
    Claim(
        claim_id="CLM-2026-1103",
        employee="王强",
        employee_id="E11004",
        department="技术研发部",
        purpose="杭州技术培训",
        trip_start=date(2026, 11, 18),
        trip_end=date(2026, 11, 19),
        destination="杭州",
        submitted_at=SUBMIT_DATE,
        declared_total=1139.00,
        approvals=["直属主管：刘敏", "部门负责人：赵宇"],
        attachments=["行程单", "培训通知"],
        invoices=[
            _inv("INV-2026-1118-01", date(2026, 11, 18), "铁路电子客票", InvoiceCategory.TRAVEL, 219.00, "杭州"),
            _inv("INV-2026-1103-03", date(2026, 11, 18), "杭州西湖假日酒店", InvoiceCategory.LODGING, 420.00, "杭州"),
            _inv("INV-2026-1118-05", date(2026, 11, 18), "楼外楼", InvoiceCategory.MEAL, 180.00, "杭州"),
            _inv("INV-2026-1119-06", date(2026, 11, 19), "文具店", InvoiceCategory.OFFICE, 320.00, "杭州"),
        ],
    ),
    # ④ 事由不符 + 连号发票 + 住宿略超
    Claim(
        claim_id="CLM-2026-1104",
        employee="赵敏",
        employee_id="E10555",
        department="华东销售部",
        purpose="南京客户拜访",
        trip_start=date(2026, 11, 20),
        trip_end=date(2026, 11, 21),
        destination="南京",
        submitted_at=SUBMIT_DATE,
        declared_total=2274.00,
        approvals=["直属主管：王磊"],
        attachments=["行程单"],
        invoices=[
            _inv("INV-2026-1120-01", date(2026, 11, 20), "铁路电子客票", InvoiceCategory.TRAVEL, 130.00, "南京"),
            _inv("INV-2026-1120-02", date(2026, 11, 20), "南京金鹰国际酒店", InvoiceCategory.LODGING, 480.00, "南京"),
            _inv("INV-2026-1120-11", date(2026, 11, 20), "华润万家超市", InvoiceCategory.RETAIL, 168.00, "南京"),
            _inv("INV-2026-1120-12", date(2026, 11, 20), "华润万家超市", InvoiceCategory.RETAIL, 199.00, "南京"),
            _inv("INV-2026-1120-13", date(2026, 11, 20), "华润万家超市", InvoiceCategory.RETAIL, 156.00, "南京"),
            _inv("INV-2026-1120-14", date(2026, 11, 20), "华润万家超市", InvoiceCategory.RETAIL, 210.00, "南京"),
            _inv("INV-2026-1120-15", date(2026, 11, 20), "华润万家超市", InvoiceCategory.RETAIL, 132.00, "南京"),
            _inv("INV-2026-1121-21", date(2026, 11, 21), "金陵饭店中餐厅", InvoiceCategory.ENTERTAIN, 800.00, "南京"),
        ],
    ),
    # ⑤ 超期报销 + 抬头不合规
    Claim(
        claim_id="CLM-2026-1105",
        employee="陈刚",
        employee_id="E10120",
        department="行政部",
        purpose="办公采购",
        destination="上海",
        submitted_at=SUBMIT_DATE,
        declared_total=2920.00,
        approvals=["直属主管：孙倩"],
        attachments=["采购申请单"],
        invoices=[
            _inv("INV-2026-0915-01", date(2026, 9, 15), "晨光文具", InvoiceCategory.OFFICE, 800.00, "上海"),
            _inv("INV-2026-0915-02", date(2026, 9, 15), "得力办公", InvoiceCategory.OFFICE, 620.00, "上海"),
            _inv("INV-2026-0915-03", date(2026, 9, 15), "震坤行工业超市", InvoiceCategory.OFFICE, 1500.00, "上海",
                 title="某某科技有限公司上海分公司"),
        ],
    ),
    # ⑥ 材料不全：缺交通票据，应触发补证而非直接判违规
    Claim(
        claim_id="CLM-2026-1106",
        employee="刘洋",
        employee_id="E10777",
        department="西南销售部",
        purpose="成都客户拜访",
        trip_start=date(2026, 11, 25),
        trip_end=date(2026, 11, 27),
        destination="成都",
        submitted_at=SUBMIT_DATE,
        declared_total=1096.00,
        approvals=["直属主管：何静"],
        attachments=["酒店水单"],
        invoices=[
            _inv("INV-2026-1125-01", date(2026, 11, 25), "成都天府丽都酒店", InvoiceCategory.LODGING, 760.00, "成都"),
            _inv("INV-2026-1126-02", date(2026, 11, 26), "小龙翻大江火锅", InvoiceCategory.MEAL, 186.00, "成都"),
            _inv("INV-2026-1126-03", date(2026, 11, 26), "顺丰速运", InvoiceCategory.OTHER, 150.00, "成都"),
        ],
    ),
]


def get_claim(claim_id: str) -> Claim:
    for c in CLAIMS:
        if c.claim_id == claim_id:
            return c
    raise KeyError(f"未找到报销单 {claim_id}，可用：{', '.join(c.claim_id for c in CLAIMS)}")


def claim_ids() -> list[str]:
    return [c.claim_id for c in CLAIMS]
