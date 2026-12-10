"""稽核领域的数据契约。

一条原则：**每一条稽核发现都必须能指向一条制度条款**。
否则这份意见书在财务复核或内审时站不住脚，Agent 也退化成「感觉不对」。
"""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class InvoiceCategory(str, Enum):
    TRAVEL = "交通"
    LODGING = "住宿"
    MEAL = "餐饮"
    ENTERTAIN = "业务招待"
    OFFICE = "办公用品"
    RETAIL = "商超零售"
    OTHER = "其他"


class Invoice(BaseModel):
    invoice_no: str = Field(description="发票号码")
    invoice_date: date
    merchant: str
    category: InvoiceCategory
    amount: float
    tax_amount: float = 0.0
    title: str = "某某科技有限公司"  # 发票抬头
    city: str = ""


class Claim(BaseModel):
    """一张报销单。"""

    claim_id: str
    employee: str
    employee_id: str
    department: str
    purpose: str = Field(description="申报事由，例如「上海客户拜访」")
    trip_start: date | None = None
    trip_end: date | None = None
    destination: str = ""
    submitted_at: date
    invoices: list[Invoice] = Field(default_factory=list)
    declared_total: float = 0.0
    approvals: list[str] = Field(default_factory=list, description="已有的审批节点")
    attachments: list[str] = Field(default_factory=list, description="已附材料")

    @property
    def computed_total(self) -> float:
        return round(sum(i.amount for i in self.invoices), 2)


class Severity(str, Enum):
    MINOR = "minor"      # 提示，不影响通过
    MAJOR = "major"      # 需退回补正或说明
    CRITICAL = "critical"  # 必须人工复核


class Finding(BaseModel):
    """一条稽核发现。"""

    code: str = Field(description="规则编号，如 C-01")
    clause: str = Field(description="制度条款，如《差旅费管理办法》第 12 条")
    severity: Severity
    title: str
    detail: str
    amount_involved: float = 0.0
    invoice_no: str | None = None
    agent: str = Field(default="", description="由哪个 Agent 发现，便于归因")
    evidence_gap: bool = Field(default=False, description="是否属于「材料不全」而非「违规」")


class RiskLevel(str, Enum):
    LOW = "低"
    MEDIUM = "中"
    HIGH = "高"


class Decision(str, Enum):
    PASS = "通过"
    RETURN = "退回补正"
    MANUAL = "转人工复核"


class Verdict(BaseModel):
    """风险裁决结果。"""

    risk_score: int = 0
    risk_level: RiskLevel = RiskLevel.LOW
    decision: Decision = Decision.PASS
    findings: list[Finding] = Field(default_factory=list)
    by_severity: dict[str, int] = Field(default_factory=dict)
    reason: str = ""


class EvidenceRequest(BaseModel):
    """补证要求。复核循环的输入。"""

    items: list[str] = Field(default_factory=list)
    reason: str = ""


class AgentTrace(BaseModel):
    """每个 Agent 的执行记录 —— 用于回答「这条结论是谁下的」。"""

    agent: str
    role: str
    round_index: int = 1
    status: Literal["ok", "failed", "skipped"] = "ok"
    findings: int = 0
    summary: str = ""
    elapsed_ms: float = 0.0
    error: str | None = None


class AuditResult(BaseModel):
    claim_id: str
    employee: str
    decision: Decision
    risk_level: RiskLevel
    risk_score: int
    findings: list[Finding] = Field(default_factory=list)
    narrative: str = ""
    evidence_requests: list[str] = Field(default_factory=list)
    review_rounds: int = 0
    traces: list[AgentTrace] = Field(default_factory=list)
    timeline_ms: float = 0.0
    mode: str = "rule"
    warnings: list[str] = Field(default_factory=list)

    # 供前端展示的派生字段
    declared_total: float = 0.0
    approved_amount: float = 0.0
