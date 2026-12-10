#!/usr/bin/env python3
"""稽核通 Web 服务。"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from auditflow.config import settings
from auditflow.data.claims import CLAIMS, claim_ids, get_claim
from auditflow.orchestrator.pipeline import AuditPipeline

app = FastAPI(title="稽核通 · 费用报销智能稽核", version="1.0.0")
pipeline = AuditPipeline()


class AuditRequest(BaseModel):
    claim_id: str


@app.get("/api/claims")
def claims() -> dict:
    return {
        "mode": "llm" if settings.llm_available else "rule",
        "review_rounds_limit": settings.max_review_rounds,
        "items": [
            {
                "claim_id": c.claim_id,
                "employee": c.employee,
                "department": c.department,
                "purpose": c.purpose,
                "destination": c.destination,
                "declared_total": c.declared_total,
                "invoice_count": len(c.invoices),
            }
            for c in CLAIMS
        ],
    }


@app.get("/api/claims/{claim_id}")
def claim_detail(claim_id: str) -> dict:
    try:
        c = get_claim(claim_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "claim_id": c.claim_id,
        "employee": c.employee,
        "employee_id": c.employee_id,
        "department": c.department,
        "purpose": c.purpose,
        "trip_start": str(c.trip_start) if c.trip_start else None,
        "trip_end": str(c.trip_end) if c.trip_end else None,
        "destination": c.destination,
        "submitted_at": str(c.submitted_at),
        "declared_total": c.declared_total,
        "computed_total": c.computed_total,
        "approvals": c.approvals,
        "attachments": c.attachments,
        "invoices": [
            {
                "invoice_no": i.invoice_no,
                "date": str(i.invoice_date),
                "merchant": i.merchant,
                "category": i.category.value,
                "amount": i.amount,
                "city": i.city,
                "title": i.title,
            }
            for i in c.invoices
        ],
    }


@app.post("/api/audit")
def audit(req: AuditRequest) -> dict:
    try:
        result = pipeline.audit_case(req.claim_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}") from exc
    return result.model_dump()


@app.get("/api/ids")
def ids() -> list[str]:
    return claim_ids()


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return PAGE


PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>稽核通 · 费用报销智能稽核</title>
<style>
:root{
  --bg:#f5f6f8; --panel:#fff; --ink:#1a1d21; --muted:#6b7280; --line:#e2e5ea;
  --brand:#2f6df6; --brand-soft:#eaf1ff;
  --ok:#12784a; --ok-soft:#e6f5ee; --warn:#9a5b00; --warn-soft:#fff3e0;
  --err:#b42318; --err-soft:#fdecea; --code:#f1f3f6;
  --mono:ui-monospace,SFMono-Regular,"Cascadia Code",Consolas,monospace;
}
@media (prefers-color-scheme:dark){
  :root{ --bg:#13161b; --panel:#1a1e24; --ink:#e5e8ed; --muted:#98a2b0; --line:#282e37;
    --brand:#6f9dff; --brand-soft:#1d2942; --ok:#4ade80; --ok-soft:#14301f;
    --warn:#f2b64d; --warn-soft:#332509; --err:#ff8b80; --err-soft:#3a1b17; --code:#222831; }
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-size:14px;line-height:1.6;
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}
header{padding:20px 26px 14px;background:var(--panel);border-bottom:1px solid var(--line)}
h1{margin:0;font-size:19px}
h1 span{color:var(--brand)}
.sub{color:var(--muted);font-size:12.5px;margin-top:3px}
.layout{display:grid;grid-template-columns:270px 1fr;gap:16px;padding:18px 26px 40px;max-width:1440px}
@media (max-width:940px){.layout{grid-template-columns:1fr}}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:15px}
h2{font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);
  margin:0 0 10px;font-weight:600}
.case{padding:10px 11px;border-radius:9px;cursor:pointer;border:1px solid transparent;margin-bottom:7px}
.case:hover{background:var(--code)}
.case.on{background:var(--brand-soft);border-color:var(--brand)}
.case .id{font-family:var(--mono);font-size:11.5px;color:var(--muted)}
.case .who{font-weight:600;margin-top:1px}
.case .amt{font-family:var(--mono);font-size:12px;color:var(--muted)}
.verdict{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:4px}
.pill{padding:4px 12px;border-radius:999px;font-size:13px;font-weight:700}
.pill.pass{background:var(--ok-soft);color:var(--ok)}
.pill.return{background:var(--warn-soft);color:var(--warn)}
.pill.manual{background:var(--err-soft);color:var(--err)}
.kv{display:flex;gap:18px;flex-wrap:wrap;color:var(--muted);font-size:12.5px;
  font-family:var(--mono);margin-top:8px}
.kv b{color:var(--ink)}
.pipeline{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:14px 0 6px}
.stage{background:var(--code);border-radius:8px;padding:7px 11px;font-size:12.5px;font-family:var(--mono)}
.stage.hot{background:var(--brand-soft);color:var(--brand);font-weight:600}
.arrow{color:var(--muted);font-size:13px}
.par{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:8px}
@media (max-width:760px){.par{grid-template-columns:1fr}}
.agent{border:1px solid var(--line);border-radius:9px;padding:10px 12px}
.agent.fail{border-color:var(--err);background:var(--err-soft)}
.agent .n{font-weight:600;font-size:13px}
.agent .r{color:var(--muted);font-size:11.5px}
.agent .ms{font-family:var(--mono);font-size:11.5px;color:var(--muted);margin-top:4px}
.agent .s{font-size:12.5px;margin-top:5px}
.roundtag{display:inline-block;font-family:var(--mono);font-size:11px;background:var(--code);
  padding:2px 8px;border-radius:5px;color:var(--muted);margin:14px 0 6px}
.finding{border-left:3px solid var(--line);padding:8px 0 8px 13px;margin-bottom:10px}
.finding.critical{border-color:var(--err)}
.finding.major{border-color:var(--warn)}
.finding.minor{border-color:var(--muted)}
.finding .t{font-weight:600}
.finding .c{font-family:var(--mono);font-size:11.5px;color:var(--muted)}
.finding .d{font-size:13px;margin-top:3px}
.finding .cls{font-size:12px;color:var(--muted);margin-top:3px}
.tag{font-size:11px;padding:1px 7px;border-radius:5px;font-weight:700;margin-left:6px}
.tag.critical{background:var(--err-soft);color:var(--err)}
.tag.major{background:var(--warn-soft);color:var(--warn)}
.tag.minor{background:var(--code);color:var(--muted)}
pre{margin:0;padding:12px;background:var(--code);border-radius:8px;font-family:var(--mono);
  font-size:12px;white-space:pre-wrap;word-break:break-word;max-height:420px;overflow:auto}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line)}
th{color:var(--muted);font-weight:600;font-size:11.5px;text-transform:uppercase;letter-spacing:.05em}
td.num{font-family:var(--mono);text-align:right}
.loop{border:1px dashed var(--brand);border-radius:9px;padding:10px 13px;
  background:var(--brand-soft);font-size:12.5px;margin-top:10px}
.loop .h{font-weight:700;color:var(--brand);margin-bottom:4px}
.gap{background:var(--warn-soft);border-radius:9px;padding:11px 13px;margin-top:10px;font-size:13px}
.gap b{color:var(--warn)}
.spinner{display:inline-block;width:13px;height:13px;border:2px solid var(--brand-soft);
  border-top-color:var(--brand);border-radius:50%;animation:sp .7s linear infinite;vertical-align:-2px}
@keyframes sp{to{transform:rotate(360deg)}}
.hide{display:none}
.placeholder{color:var(--muted);font-size:13px;padding:26px 0;text-align:center}
</style>
</head>
<body>
<header>
  <h1>稽核<span>通</span> · 费用报销智能稽核</h1>
  <div class="sub">六 Agent 流水线：串行把关 → 三路并发核验 → 汇总定级 → 补证复核循环 → 出具意见书</div>
</header>

<div class="layout">
  <div class="panel">
    <h2>待稽核单据</h2>
    <div id="cases"></div>
  </div>

  <div>
    <div class="panel">
      <div id="placeholder" class="placeholder">从左侧选择一张报销单开始稽核</div>
      <div id="body" class="hide">
        <div class="verdict" id="verdict"></div>
        <div class="kv" id="kv"></div>
        <div class="pipeline" id="pipeline"></div>

        <h2 style="margin-top:18px">单据明细</h2>
        <div id="detail"></div>

        <h2 style="margin-top:18px">稽核发现</h2>
        <div id="findings"></div>
        <div id="gaps"></div>

        <h2 style="margin-top:18px">稽核意见书</h2>
        <pre id="narrative"></pre>

        <h2 style="margin-top:18px">Agent 执行轨迹</h2>
        <div id="traces"></div>

        <div id="warns"></div>
      </div>
    </div>
  </div>
</div>

<script>
const $ = (id) => document.getElementById(id);
function esc(s){return String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}
function money(n){return (Number(n)||0).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2});}
const PILL = {"通过":"pass","退回补正":"return","转人工复核":"manual"};
const SEVCN = {critical:"高风险",major:"需处理",minor:"提示"};

let current = null;

function loadCases(){
  fetch("/api/claims").then(r=>r.json()).then(d=>{
    $("cases").innerHTML = d.items.map(c=>
      '<div class="case" data-id="'+c.claim_id+'">'+
        '<div class="id">'+esc(c.claim_id)+'</div>'+
        '<div class="who">'+esc(c.employee)+' · '+esc(c.department)+'</div>'+
        '<div class="amt">'+esc(c.purpose)+' ｜ '+money(c.declared_total)+' 元 ｜ '+c.invoice_count+' 张票</div>'+
      '</div>').join("");
    $("cases").querySelectorAll(".case").forEach(el=>{
      el.onclick = ()=>{ select(el.dataset.id); };
    });
  });
}

function select(id){
  current = id;
  document.querySelectorAll(".case").forEach(el=>el.classList.toggle("on", el.dataset.id===id));
  $("placeholder").classList.remove("hide");
  $("placeholder").innerHTML = '<span class="spinner"></span> 正在跑稽核流水线…';
  $("body").classList.add("hide");
  fetch("/api/audit",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({claim_id:id})})
    .then(async r=>{ const d = await r.json(); if(!r.ok) throw new Error(d.detail||"稽核失败"); return d; })
    .then(async res=>{
      const detail = await fetch("/api/claims/"+encodeURIComponent(id)).then(r=>r.json());
      render(res, detail);
      $("placeholder").classList.add("hide");
      $("body").classList.remove("hide");
    })
    .catch(e=>{ $("placeholder").innerHTML = '<span style="color:var(--err)">出错：'+esc(e.message)+'</span>'; });
}

function render(r, detail){
  $("verdict").innerHTML =
    '<span class="pill '+PILL[r.decision]+'">'+esc(r.decision)+'</span>'+
    '<span class="pill" style="background:var(--code);color:var(--muted)">风险 '+esc(r.risk_level)+
      '（分 '+r.risk_score+'）</span>';
  $("kv").innerHTML =
    '申报 <b>'+money(r.declared_total)+'</b> 元 · 建议实报 <b>'+money(r.approved_amount)+'</b> 元'+
    ' · 复核 <b>'+r.review_rounds+'</b> 轮 · 耗时 <b>'+Math.round(r.timeline_ms)+'</b> ms';

  $("pipeline").innerHTML =
    '<span class="stage">Intake 串行</span><span class="arrow">→</span>'+
    '<span class="stage hot">Policy ∥ Anomaly ∥ Evidence</span><span class="arrow">→</span>'+
    '<span class="stage">Risk 汇总</span><span class="arrow">→</span>'+
    '<span class="stage">Report</span>';

  // 单据明细
  const rows = detail.invoices.map(i=>
    '<tr><td>'+esc(i.invoice_no)+'</td><td>'+esc(i.date)+'</td><td>'+esc(i.merchant)+'</td>'+
    '<td>'+esc(i.category)+'</td><td class="num">'+money(i.amount)+'</td>'+
    '<td>'+esc(i.city||"—")+'</td><td>'+esc(i.title)+'</td></tr>').join("");
  $("detail").innerHTML =
    '<div style="font-size:12.5px;color:var(--muted);margin-bottom:8px">'+esc(detail.purpose)+
      ' ｜ 行程 '+(detail.trip_start||"—")+' 至 '+(detail.trip_end||"—")+
      ' ｜ 目的地 '+(detail.destination||"—")+' ｜ 已附：'+esc(detail.attachments.join("、")||"无")+'</div>'+
    '<table><thead><tr><th>发票号</th><th>日期</th><th>商户</th><th>类型</th><th>金额</th><th>城市</th><th>抬头</th></tr></thead>'+
    '<tbody>'+rows+'</tbody></table>';

  // 发现
  if (!r.findings.length){
    $("findings").innerHTML = '<div style="color:var(--muted);font-size:13px">未发现违反制度或异常的事项。</div>';
  } else {
    $("findings").innerHTML = r.findings.map(f=>
      '<div class="finding '+f.severity+'">'+
        '<div class="t">'+esc(f.title)+'<span class="tag '+f.severity+'">'+SEVCN[f.severity]+'</span>'+
          (f.evidence_gap?'<span class="tag minor">材料不全</span>':'')+'</div>'+
        '<div class="c">'+esc(f.code)+' ｜ '+esc(f.agent)+
          (f.invoice_no?' ｜ '+esc(f.invoice_no):'')+'</div>'+
        '<div class="d">'+esc(f.detail)+'</div>'+
        '<div class="cls">依据：'+esc(f.clause)+'</div>'+
        (f.amount_involved?'<div class="c">涉及金额 '+money(f.amount_involved)+' 元</div>':'')+
      '</div>').join("");
  }

  // 补证
  if (r.evidence_requests.length){
    $("gaps").innerHTML = '<div class="gap"><b>补证清单（'+r.evidence_requests.length+' 项）</b><br>'+
      r.evidence_requests.map(x=>'· '+esc(x)).join("<br>")+'</div>';
  } else $("gaps").innerHTML = "";

  $("narrative").textContent = r.narrative;

  // 轨迹：按轮次分组
  const byRound = {};
  r.traces.forEach(t=>{ (byRound[t.round_index] = byRound[t.round_index]||[]).push(t); });
  let html = "";
  Object.keys(byRound).sort((a,b)=>a-b).forEach(rk=>{
    html += '<div class="roundtag">第 '+rk+' 轮</div><div class="par">';
    byRound[rk].forEach(t=>{
      html += '<div class="agent'+(t.status!=="ok"?" fail":"")+'">'+
        '<div class="n">'+esc(t.agent)+'</div>'+
        '<div class="r">'+esc(t.role)+'</div>'+
        '<div class="ms">'+t.elapsed_ms.toFixed(1)+' ms · '+(t.findings||0)+' 项发现</div>'+
        '<div class="s">'+esc(t.summary||"—")+'</div>'+
        (t.error?'<div class="s" style="color:var(--err)">'+esc(t.error)+'</div>':'')+
      '</div>';
    });
    html += '</div>';
  });
  $("traces").innerHTML = html;

  const loopNotes = (r.warnings||[]).filter(w=>w.indexOf("轮")>=0);
  if (loopNotes.length){
    $("warns").innerHTML = '<div class="loop"><div class="h">补证复核循环</div>'+
      loopNotes.map(w=>'· '+esc(w)).join("<br>")+'</div>';
  } else $("warns").innerHTML = "";
}

loadCases();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8300)
