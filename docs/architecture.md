# 稽核通 · 架构与设计取舍

README 讲怎么用，这份文档讲**为什么这么设计**，以及哪些地方我改过主意。

---

## 一、分层

```
┌──────────────────────────────────────────────────────────┐
│ 入口层    cli.py            app.py (FastAPI + 单页前端)    │
├──────────────────────────────────────────────────────────┤
│ 编排层    pipeline.py       串起六个 Agent                 │
│           parallel.py       三路并发 + 超时 + 异常隔离      │
│           review_loop.py    补证复核状态机                  │
├──────────────────────────────────────────────────────────┤
│ Agent层   intake / policy / anomaly / evidence            │
│           risk / report                                   │
├──────────────────────────────────────────────────────────┤
│ 规则层    rules/policy.py   制度库（条款号、阈值、城市分级）│
│           rules/checks.py   13 条可单测的检查函数           │
├──────────────────────────────────────────────────────────┤
│ 数据层    data/claims.py    样本单据 + 历史发票台账         │
├──────────────────────────────────────────────────────────┤
│ 可选      llm.py            只做措辞，不做判定              │
└──────────────────────────────────────────────────────────┘
```

一条硬边界：**Agent 不写判定逻辑，判定逻辑全在 `rules/checks.py`。**
Agent 只负责「调哪几条检查、怎么汇总、怎么写理由」。
这样规则能被单独测试，也能被财务直接审阅。

---

## 二、七条核心取舍

### 取舍 1：判定用规则，模型只润色

这是整个项目最重要的一条。

如果让模型判断「这 480 元住宿超标了吗」，会得到两个问题：
- **不可复现**：同一张单跑两次，可能一次说超、一次说不超
- **不可审计**：财务问「依据是什么」，模型只能说「我觉得」

所以判定走 `checks.py`，每条对应一条写死的制度：

```python
def check_lodging_standard(claim) -> list[Finding]:
    ...
    cap, clause = policy.lodging_cap(claim.destination)
    if total <= allowed: return []
    return [Finding(code="C-01", clause=clause, amount_involved=total-allowed, ...)]
```

模型在这里的位置是：`RiskAgent` 写裁决理由、`ReportAgent` 润色意见书。
**它失败了会自动回退到模板文本**，稽核流程不受影响。

### 取舍 2：住宿按「总额 ÷ 晚数」判，不按单张发票判

住宿通常开一张总额发票（如 1760 元 / 2 晚）。如果按单张发票金额判，
一张 800 元的 3 晚发票会被误判超标（实际每晚 267 元）。

```python
nights = max(1, (claim.trip_end - claim.trip_start).days)
cap, _ = policy.lodging_cap(city)
if total <= cap * nights: return []
```

同理，核减金额只算**超出部分**，不是整笔住宿作废。

### 取舍 3：并发只在「互不依赖」的地方开

三路 Agent 只依赖单据本身，所以能并发。
`Intake` 必须在所有人前面，`Risk` 必须在所有人后面 —— 这两个强行并发会得到错结论。

并发实现用 `asyncio.to_thread` + `wait_for`：

```python
findings, summary = await asyncio.wait_for(
    asyncio.to_thread(work), timeout=timeout
)
```

为什么用 `to_thread` 而不是直接调：Agent 内部可能调模型（网络 IO），
扔进线程池才不会阻塞事件循环。规则计算本身很快，线程开销可以忽略。

### 取舍 4：异常隔离在「每个 task 内部」，不是 gather 外面

```python
async def _run_one(...):
    try:
        ...
    except asyncio.TimeoutError:
        return AgentOutcome(error="超时")
    except Exception as exc:
        return AgentOutcome(error=f"{type(exc).__name__}: {exc}")
```

如果 try 包在 `gather` 外面，一个 task 抛异常会让 `gather` 整体失败，
另外两路的结果全丢。包在每个 task 内部，才能做到「一路崩、两路照用」。

测试 `test_one_agent_failure_does_not_break_others` 就是验证这一点。

### 取舍 5：补证循环每轮重判，不做增量修正

```python
for round_index in range(max_review_rounds + 1):
    outcomes = await run_parallel(agents, ...)
    findings = [f for o in outcomes for f in o.findings]   # 全量重算
    verdict = risk.assess(claim, findings)
    if not requests: break
    ctx.supplemented.extend(materials)
```

为什么不缓存上一轮结果只算新增：补一张交通票，可能让「缺佐证」消失、
同时让「事由不符」浮出来（因为票种集合变了）。增量修正会漏掉这类联动。

### 取舍 6：先看严重度，再看分数

```python
if has_critical:      level, decision = HIGH, MANUAL
elif has_gap or has_major: level, decision = MEDIUM, RETURN
else:                 level, decision = LOW, PASS
```

分数（critical 40 / major 15 / minor 5）只用于展示和排序。
因为「8000 元重复报销」和「8 张连号发票」在分数上可能接近，但处置完全不同：
前者机器必须停手，后者退回说明即可。

### 取舍 7：程序性问题不核减（这条是踩坑改出来的）

第一版把所有 `amount_involved` 直接相加当核减额。结果 `CLM-2026-1105`：

```
3 张发票都是 9 月开票、12 月提交（超期 86 天）
→ 核减 800 + 620 + 1500 = 2920 元 → 实报 0 元
```

这在业务上是荒谬的：超期是**流程问题**，正确处置是让员工书面说明延迟原因，
不是把三张票的钱全扣掉。

改法：两个集合分开

```python
DEDUCTIBLE_CODES = {"C-01","C-02","C-05","C-07","C-08","C-09","C-11"}  # 实质违规 → 核减
PROCEDURAL_CODES = {"C-03","C-04","C-06","C-10","C-12"}                 # 程序问题 → 只补正
```

现在 1105 的核减额是 0，意见书里写「需申报人书面说明延迟原因 / 需供应商重开」。
测试 `test_procedural_issues_are_not_deducted` 锁住这个行为。

---

## 三、13 条规则一览

| 编号 | 检查内容 | 判定方 | 严重度 | 可核减 |
|---|---|---|---|---|
| C-00 | 单据完整性（无票/缺字段/金额非正） | Intake | critical/major | 否 |
| C-01 | 住宿超标准（总额 ÷ 晚数 vs 城市分级） | Policy | major / critical(>1.5倍) | **是**（超出部分） |
| C-02 | 招待超单次上限 / 周末招待 | Policy / Evidence | major / minor | 是 / 否 |
| C-03 | 发票超期（>60 天） | Policy | major | 否 |
| C-04 | 抬头非公司全称 | Policy | major | 否 |
| C-05 | 发票重复报销（跨单 / 单内） | Anomaly | critical | **是**（全额） |
| C-06 | 同商户同日连号 ≥5 张 | Anomaly | major | 否 |
| C-07 | 消费日期不在行程内 | Anomaly | critical | **是** |
| C-08 | 消费地与出差地不符 | Anomaly | critical | **是** |
| C-09 | 票种与申报事由不符 | Evidence | critical | **是** |
| C-10 | 单张 ≥5000 元缺负责人审批 | Policy | major | 否 |
| C-11 | 申报金额 ≠ 票据合计 | Anomaly | major | **是**（差额） |
| C-12 | 招待费占比 >30% | Policy | major | 是 |
| C-13 | 有行程但无交通佐证 | Evidence | major（材料不全） | 否 |

其中 C-13、C-02(周末)、C-09(用途不明) 会标记 `evidence_gap=True`，进入补证循环。

---

## 四、裁决矩阵

| 条件 | 风险 | 处置 | 典型单据 |
|---|---|---|---|
| 任意 critical | 高 | **转人工复核** | 1103 重复报销、1104 事由不符 |
| 有材料缺口 / 任意 major | 中 | **退回补正** | 1102 住宿超标、1105 超期 |
| 只有 minor | 低 | 通过（附提示） | — |
| 无发现 | 低 | 通过 | 1101 |

---

## 五、补证循环时序

```
claim ──┐
        │ round 1
        ├─► Policy ─┐
        ├─► Anomaly ├─► Risk ─► 有 evidence_gap?
        └─► Evidence┘              │
                                   ├─ 否 → Report
                                   └─ 是 → requests = 补证清单
                                              │
                                    ctx.supplemented += 材料
                                              │
        │ round 2 (全量重判)                   ▼
        ├─► Policy ─┐
        ├─► Anomaly ├─► Risk ─► 还有缺口?
        └─► Evidence┘              │
                                   ├─ 否 → Report（结论可能已变成「通过」）
                                   └─ 是且轮次用尽 → 转人工
```

`CLM-2026-1106` 走的正是这条：第 1 轮「缺交通票据」→ 第 2 轮「通过」。

---

## 六、如果要继续演进

1. **发票验真** —— 接税局接口校验发票号真伪，目前假设字段可信
2. **OCR 接入** —— 现在假设发票已结构化，真实场景需要从 PDF/图片抽取
3. **规则可配置化** —— 把 `policy.py` 的常量挪到 YAML，让财务自己改阈值
4. **历史行为画像** —— 同员工近 6 个月报销频次/金额分布，识别「小额高频」模式
5. **审批流对接** —— 现在只出意见，实际应回写 OA 系统扭转单状态
