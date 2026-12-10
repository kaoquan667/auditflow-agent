"""制度库 —— 稽核的唯一裁判依据。

把制度写成数据结构，而不是散落在 if 里的魔法数字，有三个好处：
1. Agent 引用依据时能直接拿到条款号，报告可追溯；
2. 制度调整（比如住宿标准从 600 提到 700）只改一处，不用翻代码；
3. 测试可以针对「某条制度」单独断言，而不是断言一段输出文本。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

# 城市分级：影响住宿与餐补标准
TIER_1 = {"北京", "上海", "广州", "深圳"}
TIER_2 = {"杭州", "南京", "成都", "武汉", "西安", "苏州", "天津", "重庆", "长沙", "青岛"}

COMPANY_TITLE = "某某科技有限公司"
INVOICE_VALID_DAYS = 60          # 发票日期距提交日的最大天数
RECEIPT_CHAIN_LIMIT = 5          # 连续连号发票达到该数量需说明
LARGE_INVOICE_THRESHOLD = 5000.0 # 单张大额发票需审批
MEAL_PER_PERSON_CAP = 200.0      # 业务招待人均上限
MEAL_TOTAL_CAP = 2000.0          # 单次招待总额上限
ENTERTAIN_RATIO_CAP = 0.30       # 招待费占报销总额比例上限


@dataclass(frozen=True)
class LodgingStandard:
    """住宿标准，按城市分级。"""

    tier: str
    per_night: float
    clause: str = "《差旅费管理办法》第 12 条"

    def limit_for(self, city: str) -> float:
        return self.per_night


LODGING = {
    "一线": LodgingStandard("一线", 600.0),
    "二线": LodgingStandard("二线", 450.0),
    "其他": LodgingStandard("其他", 350.0),
}

CLAUSES = {
    "C-01": "《差旅费管理办法》第 12 条：一线城市住宿每人每晚不超过 600 元，二线城市不超过 450 元，其他城市不超过 350 元。",
    "C-02": "《业务招待费管理办法》第 7 条：业务招待人均不超过 200 元，单次总额不超过 2000 元。",
    "C-03": "《费用报销管理办法》第 5 条：发票日期距报销提交日不得超过 60 天。",
    "C-04": "《费用报销管理办法》第 6 条：发票抬头须为公司全称「某某科技有限公司」。",
    "C-05": "《费用报销管理办法》第 8 条：同一发票号码不得重复报销。",
    "C-06": "《费用报销管理办法》第 9 条：连续 5 张及以上连号发票须附书面说明。",
    "C-07": "《费用报销管理办法》第 14 条：消费发生日期须落在申报出差行程内（前后不超过 1 天）。",
    "C-08": "《费用报销管理办法》第 14 条：消费发生地须与申报出差城市一致。",
    "C-09": "《费用报销管理办法》第 16 条：申报事由须与票据类型相符。",
    "C-10": "《费用报销管理办法》第 11 条：单张发票金额达到 5000 元须经部门负责人书面审批。",
    "C-11": "《费用报销管理办法》第 19 条：申报金额须与票据合计金额一致。",
    "C-12": "《业务招待费管理办法》第 9 条：业务招待费不得超过本次报销总额的 30%。",
    "C-13": "《费用报销管理办法》第 20 条：出差行程须有对应的交通票据佐证。",
}

# 事由关键词 → 允许的票据类型。不在允许集合内即为「事由与票种不符」。
PURPOSE_CATEGORY_MAP: list[tuple[tuple[str, ...], set[str]]] = [
    (("客户拜访", "客户", "商务洽谈", "洽谈"), {"交通", "住宿", "业务招待", "餐饮"}),
    (("培训", "会议", "研讨会"), {"交通", "住宿", "餐饮", "办公用品"}),
    (("出差", "差旅", "驻场"), {"交通", "住宿", "餐饮", "办公用品"}),
    (("办公采购", "采购", "物料"), {"办公用品", "商超零售"}),
]

SUSPICIOUS_CATEGORIES = {"商超零售", "其他"}


def city_tier(city: str) -> str:
    if city in TIER_1:
        return "一线"
    if city in TIER_2:
        return "二线"
    return "其他"


def lodging_cap(city: str) -> tuple[float, str]:
    """返回 (每人每晚上限, 适用条款)。"""
    tier = city_tier(city)
    std = LODGING[tier]
    return std.per_night, f"{std.clause}（{tier}城市 {std.per_night:.0f} 元/晚）"


def days_between(a: date, b: date) -> int:
    return abs((b - a).days)


def allowed_categories(purpose: str) -> set[str]:
    for keywords, cats in PURPOSE_CATEGORY_MAP:
        if any(k in purpose for k in keywords):
            return cats
    return {"交通", "住宿", "餐饮", "办公用品", "业务招待"}
