"""Embedded assets for the offline snapshot. Only fixed code is executable."""

from base64 import b64encode
from hashlib import sha256
from html import escape

SCRIPT = """
const projects = document.querySelector('#projects');
const panels = document.querySelectorAll('section');
function filter(panel) {
    const value = panel.querySelector('select').value;
    let count = 0;
    for (const row of panel.querySelectorAll('[data-state]')) {
        row.hidden = !!value && value !== row.dataset.state;
        if (!row.hidden) count++;
    }
    panel.querySelector('[role=status]').hidden = count > 0;
}
function switchProject() {
    panels.forEach((panel, index) => {
        panel.hidden = index !== projects.selectedIndex;
        panel.querySelector('select').value = '';
        panel.querySelectorAll('details').forEach(row => row.open = false);
        filter(panel);
    });
}
projects.onchange = switchProject;
for (const panel of panels) {
    const select = panel.querySelector('select');
    select.onchange = () => filter(panel);
    for (const link of panel.querySelectorAll('a')) {
        link.onclick = event => {
            event.preventDefault();
            const target = panel.querySelector('.' + link.hash.slice(1));
            if (target.classList.contains('tasks')) {
                select.value = link.dataset.filter || '';
                filter(panel);
            }
            target.focus();
            target.scrollIntoView({block:'start'});
        };
    }
}
switchProject();
"""

STYLE = """
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;background:#f5f6f8;color:#20242b;font:14px/1.55 system-ui,sans-serif;
font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
nav{background:white;border-bottom:1px solid #dddfe3}
main,nav>div{width:min(1200px,94%);margin:auto}
nav>div,header,.heading,.brand{display:flex;align-items:center;gap:14px}
nav>div{min-height:68px;flex-wrap:wrap;padding:10px 0}
.brand{font:bold 20px system-ui;gap:8px;letter-spacing:1px}
svg{width:29px}
nav label{margin-left:auto;color:#515965;display:flex;gap:10px;align-items:center;min-width:0}
select{min-width:0;padding:0 12px;min-height:44px;border-radius:8px;background:white;
color:#262c36;border:1px solid #d5d9df;font:inherit}
nav select{min-width:112px;max-width:60vw}
.title{border-left:1px solid #ddd;padding-left:16px;font-weight:600}
.heading,header{justify-content:space-between;flex-wrap:wrap}
.heading{margin:28px 0 20px}
h1,h2,p{margin:0} h1{font-size:25px} h2{font-size:17px}
small,.columns,footer,p{font-size:13px;color:#5d6774}
small{display:block}
.notice{color:#834908;background:#fff6e5;padding:10px 16px;border-radius:8px}
.stats{display:grid;grid-template-columns:repeat(4,1fr);background:#212730;
border-radius:14px;padding:20px 0;margin-bottom:24px;color:white}
a{color:#cbd2de;text-decoration:none;padding:0 24px;font-size:13px}
a+a{border-left:1px solid #434954}
a b{display:block;color:white;font-size:30px;letter-spacing:-1px}
a small{color:#cbd2de}
a:hover{color:white;text-decoration:underline}
.grid{display:grid;grid-template-columns:minmax(0,2.2fr) minmax(275px,1fr);gap:20px;align-items:start}
article{background:white;border:1px solid #e0e3e8;border-radius:12px;scroll-margin:12px}
header{min-height:70px;padding:12px 20px}
.columns,.tasks summary{display:grid;grid-template-columns:1.55fr 1fr .85fr 1fr;gap:8px;align-items:center}
.columns{background:#f7f8fa;padding:9px 42px 9px 20px}
summary{list-style:none;position:relative;padding:14px 42px 14px 20px;cursor:pointer}
summary::-webkit-details-marker{display:none}
summary:after{content:'›';position:absolute;right:18px;top:calc(50% - 15px);font-size:20px;color:#646e7d}
[open] summary:after{transform:rotate(90deg)}
details{border-top:1px solid #ebedf0}
summary:hover,[open]{background:#f9fafc}
.badge{display:inline-block;border-radius:6px;padding:3px 8px;font-size:13px;
color:#4b5563;background:#edf0f4}
.active,.online{color:#096148;background:#def6eb}
.reserved,.in_review{color:#354daa;background:#eaeeff}
.blocked,.offline{color:#aa263c;background:#ffe8ec}
.handed_off{color:#884907;background:#fff1d6}
.workers summary{display:grid;grid-template-columns:1fr auto;align-items:center}
.workers small{grid-column:span 2}
.extra,p{padding:10px 20px 16px;color:#515965}
footer{padding:20px 0 32px}
.actions{display:inline-flex;gap:6px;margin-left:8px}
button{min-height:36px;padding:0 12px;border-radius:8px;border:1px solid #d5d9df;
background:white;color:#262c36;font:inherit;cursor:pointer}
.quota-form{display:flex;gap:10px;flex-wrap:wrap;align-items:end;padding:0 20px 16px}
.quota-form label{display:grid;gap:4px;font-size:13px;color:#5d6774}
.quota-form input{min-height:36px;padding:0 8px;border-radius:8px;border:1px solid #d5d9df;font:inherit}
.pause-hint{color:#aa263c;font-weight:600}
:focus-visible{outline:3px solid #467bdc;outline-offset:2px}
@media(max-width:940px){.grid{grid-template-columns:1fr}}
@media(max-width:680px){
main,nav>div{width:92%}
nav label{width:100%;justify-content:space-between}
.heading{margin:16px 0}
.stats{grid-template-columns:1fr 1fr;padding:0;margin-bottom:16px}
a{padding:12px 16px} a b{font-size:24px} a:nth-child(3){border-left:0}
a:nth-child(n+3){border-top:1px solid #434954}
.columns{display:none}
.tasks summary{grid-template-columns:1.35fr 1fr}
header{padding:12px;gap:6px}
summary{padding-left:12px;padding-right:32px}
.notice{font-size:13px}
}
"""


def page(panels, *, github=False, live=None):
    source = "GitHub · 私有只读快照" if github else "模拟环境 · 只读快照"
    note = (
        "Active 表示派单类型，不证明正在执行。仅统计已登记且非当前 Leader 的成员，"
        "不含待注册账号。无心跳时在线人数仅计已确认者，注册和交接不证明会话停止或租约释放。"
        if github
        else "在线状态以查询时的心跳为准，心跳过期不能证明任务已停止。"
    )
    options = "".join(f"<option>{escape(project)}</option>" for project in panels)
    from .live import live_script, validate_write_base_url, write_status_region

    script = SCRIPT + live_script(live)
    digest = b64encode(sha256(script.encode()).digest()).decode()
    connect = ""
    if live is not None and live.writes_enabled:
        connect = f" connect-src {validate_write_base_url(live.write_base_url)};"
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none';{connect}">
<title>MADK · 状态总览</title><style>{STYLE}</style></head><body>
<nav aria-label="项目选择"><div><span class="brand">
<svg viewBox="0 0 36 32" fill="#ed542b" aria-hidden="true"><path d="M0 28V13L9 4v15zm12 0V4l7 7 7-7v10l-7 7-3-3v6zm17-24 7 7v17l-7-7z"/></svg>
MADK</span><span class="title">状态总览</span><small>{source}</small>
<label>项目<select aria-label="项目" id="projects">{options}</select></label></div></nav>
<main>{write_status_region(live)}<noscript>请启用 JavaScript 查看本地快照。</noscript>{"".join(panels.values())}
<footer>历史快照 · 展开各行查看详情。{note}</footer>
</main><script>{script}</script></body></html>"""
