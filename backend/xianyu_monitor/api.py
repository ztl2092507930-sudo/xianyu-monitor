import logging
import time
from pathlib import Path

from fastapi import FastAPI, WebSocket, HTTPException, Depends, Request, status, Query, Form
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from xianyu_monitor import webbind
from xianyu_monitor.auth import (
    _build_deps, create_session, DEFAULT_SESSION_TTL, SESSION_COOKIE,
    extract_token, verify_token,
)
from xianyu_monitor.models import Task, TaskCreate, TaskUpdate, User, UserCreate, UserUpdate
from xianyu_monitor.push import PushHub, _match_to_event
from xianyu_monitor.store import UsersRepo, SessionsRepo, LastAdminError

_log = logging.getLogger(__name__)


_LOGIN_PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>闲鱼监控 · 登录</title>
<style>
body{{font-family:system-ui,-apple-system,Segoe UI,sans-serif;background:#f6f7fb;margin:0;
     display:flex;align-items:center;justify-content:center;min-height:100vh}}
.card{{background:#fff;padding:2rem 2.2rem;border-radius:14px;box-shadow:0 8px 24px rgba(0,0,0,.08);width:340px}}
h1{{font-size:1.1rem;margin:0 0 1rem;color:#111}}
label{{display:block;font-size:.85rem;color:#555;margin-bottom:.3rem}}
input{{width:100%;box-sizing:border-box;padding:.6rem .75rem;border:1px solid #cfd5e0;border-radius:8px;font-size:.95rem}}
button{{width:100%;margin-top:1rem;padding:.7rem;border:0;border-radius:8px;background:#2563eb;color:#fff;font-weight:600;cursor:pointer}}
button:hover{{background:#1d4ed8}}
.err{{color:#c0392b;background:#fdecea;border:1px solid #f8c6c0;border-radius:8px;padding:.55rem .7rem;margin-bottom:1rem;font-size:.85rem}}
</style></head><body>
<form class="card" method="post" action="/login">
  <h1>闲鱼上新监测 · 登录</h1>
  {err_html}
  <label for="username">用户名</label>
  <input id="username" name="username" autofocus autocomplete="username" required>
  <button type="submit">登录</button>
</form>
</body></html>"""


APP_HTML = """<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>闲鱼上新监控管理台</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:linear-gradient(180deg,#f8fafc 0,#f1f5f9 100%);color:#1e293b;min-height:100vh}
.topbar{display:flex;align-items:center;justify-content:space-between;padding:14px 28px;background:linear-gradient(135deg,#ff6034,#ff7e3c);position:sticky;top:0;z-index:50;box-shadow:0 2px 12px rgba(255,96,52,.2)}
.brand{font-size:1.2rem;font-weight:800;color:#fff;letter-spacing:.5px}
.userpill{display:inline-flex;align-items:center;gap:6px;padding:7px 16px;background:rgba(255,255,255,.2);border-radius:999px;font-size:.85rem;color:#fff;cursor:pointer;transition:.2s}
.userpill:hover{background:rgba(255,255,255,.3)}
.tabs{display:flex;gap:4px;padding:0 28px;background:#fff;border-bottom:1px solid #e5e7eb;overflow-x:auto}
.tab{padding:14px 20px;font-size:.92rem;cursor:pointer;color:#64748b;white-space:nowrap;border-bottom:3px solid transparent;transition:.2s;font-weight:500}
.tab:hover{color:#ff6034}
.tab.active{color:#ff6034;border-bottom-color:#ff6034;font-weight:700}
.content{padding:24px 28px;max-width:1200px;margin:0 auto}
.panel{display:none;animation:fadeIn .2s ease-out}
.panel.active{display:block}
@keyframes fadeIn{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:translateY(0)}}
.card{background:#fff;border:1px solid #e5e7eb;border-radius:16px;padding:22px;margin-bottom:18px;box-shadow:0 2px 8px rgba(0,0,0,.04);transition:.2s}
.card:hover{box-shadow:0 4px 16px rgba(0,0,0,.06)}
.card-title{font-size:1.05rem;font-weight:700;margin:0 0 16px;color:#1e293b}
.form-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-bottom:12px;align-items:end}
.form-row-full{display:grid;grid-template-columns:1fr;gap:12px;margin-bottom:12px}
label{display:block;font-size:.8rem;color:#64748b;margin-bottom:4px;font-weight:500}
input[type=text],input[type=number],select{width:100%;padding:9px 12px;border:1.5px solid #e2e8f0;border-radius:10px;font-size:.9rem;background:#fff;transition:.2s}
input:focus,select:focus{outline:none;border-color:#ff6034;box-shadow:0 0 0 3px rgba(255,96,52,.1)}
.btn{padding:9px 18px;border:0;border-radius:10px;font-size:.88rem;font-weight:600;cursor:pointer;display:inline-flex;align-items:center;gap:6px;transition:.2s;text-decoration:none}
.btn-primary{background:linear-gradient(135deg,#ff6034,#ff7e3c);color:#fff;box-shadow:0 2px 8px rgba(255,96,52,.3)}
.btn-primary:hover{box-shadow:0 4px 12px rgba(255,96,52,.4);transform:translateY(-1px)}
.btn-danger{background:#ef4444;color:#fff}
.btn-danger:hover{background:#dc2626}
.btn-ghost{background:#f3f4f6;color:#374151}
.btn-ghost:hover{background:#e5e7eb}
.btn-sm{padding:4px 10px;font-size:.8rem}
.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.row-between{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px}
.task-card{display:flex;align-items:center;gap:14px;padding:16px 18px;background:#fff;border:1.5px solid #e5e7eb;border-radius:14px;margin-bottom:10px;flex-wrap:wrap;transition:.2s}
.task-card:hover{border-color:#ffd4c5;box-shadow:0 2px 12px rgba(255,96,52,.08)}
.task-main{flex:1;min-width:200px}
.task-keyword{font-size:1rem;font-weight:600;color:#111}
.task-meta{font-size:.82rem;color:#64748b;margin-top:4px;display:flex;gap:10px;flex-wrap:wrap}
.pill{display:inline-block;padding:2px 8px;background:#f1f5f9;color:#475569;border-radius:999px;font-size:.75rem}
.pill-owner{background:#fef3c7;color:#92400e}
.pill-paused{background:#e2e8f0;color:#64748b}
.pill-admin{background:#dbeafe;color:#1e40af}
.pill-user{background:#dcfce7;color:#166534}
.switch{position:relative;display:inline-block;width:40px;height:22px;flex-shrink:0}
.switch input{opacity:0;width:0;height:0}
.slider{position:absolute;cursor:pointer;inset:0;background:#cbd5e1;border-radius:22px;transition:.2s}
.slider:before{position:absolute;content:"";height:16px;width:16px;left:3px;bottom:3px;background:#fff;border-radius:50%;transition:.2s}
input:checked+.slider{background:linear-gradient(135deg,#ff6034,#ff7e3c)}
input:checked+.slider:before{transform:translateX(18px)}
table{width:100%;border-collapse:collapse;font-size:.88rem}
th,td{padding:10px 12px;text-align:left;border-bottom:1px solid #f1f5f9}
th{background:#f8fafc;font-weight:600;color:#475569;font-size:.8rem}
tr:hover td{background:#fafafa}
.thumb{width:64px;height:64px;object-fit:cover;border-radius:10px;background:#f1f5f9;flex-shrink:0;box-shadow:0 1px 4px rgba(0,0,0,.08)}
.match-row{display:flex;align-items:center;gap:14px;padding:12px 14px;border-bottom:1px solid #f1f5f9;transition:.15s;border-radius:10px}
.match-row:hover{background:#fff7f3}
.match-main{flex:1;min-width:0}
.match-title{font-size:.92rem;color:#1e293b;font-weight:600;text-decoration:none;display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;transition:.15s}
.match-title:hover{color:#ff6034}
.match-meta{font-size:.78rem;color:#64748b;margin-top:5px;display:flex;gap:14px;flex-wrap:wrap}
.price{color:#ef4444;font-weight:700;font-size:1rem}
.empty{text-align:center;padding:40px 20px;color:#94a3b8;font-size:.9rem}
#toast-stack{position:fixed;top:16px;left:50%;transform:translateX(-50%);z-index:9999;display:flex;flex-direction:column;gap:8px;max-width:90vw}
.toast{padding:10px 16px;border-radius:10px;font-size:.88rem;box-shadow:0 6px 20px rgba(0,0,0,.12);color:#fff;cursor:pointer;animation:toastIn .25s ease-out}
.toast-success{background:#16a34a}
.toast-error{background:#dc2626}
.toast-info{background:linear-gradient(135deg,#ff6034,#ff7e3c)}
@keyframes toastIn{from{opacity:0;transform:translateY(-8px)}to{opacity:1;transform:translateY(0)}}
.actions{display:flex;gap:6px;flex-wrap:wrap}
.badge{display:inline-block;padding:1px 7px;border-radius:4px;font-size:.72rem;font-weight:600}
.counter{font-size:.78rem;color:#475569;background:#f1f5f9;padding:4px 10px;border-radius:8px;font-weight:500}
#scan-countdown{background:linear-gradient(135deg,#fff7ed,#ffedd5);color:#c2410c;border:1px solid #fed7aa}
#scan-countdown b{font-size:.95rem}
.edit-modal-bg{position:fixed;inset:0;background:rgba(0,0,0,.5);z-index:1000;display:flex;align-items:center;justify-content:center;animation:fadeIn .15s}
.edit-modal{background:#fff;border-radius:16px;padding:24px;width:380px;max-width:92vw;box-shadow:0 12px 40px rgba(0,0,0,.2)}
.edit-modal h3{font-size:1.1rem;margin:0 0 16px;color:#1e293b}
.edit-modal label{display:block;font-size:.82rem;color:#475569;margin-bottom:4px;font-weight:600}
.edit-modal input{width:100%;padding:9px 12px;border:1.5px solid #e2e8f0;border-radius:10px;font-size:.9rem;margin-bottom:12px;box-sizing:border-box}
.edit-modal input:focus{outline:none;border-color:#ff6034;box-shadow:0 0 0 3px rgba(255,96,52,.1)}
.edit-modal .modal-actions{display:flex;gap:10px;justify-content:flex-end;margin-top:8px}
.sidebar{width:200px;flex-shrink:0;background:#fff;border-right:1px solid #e5e7eb;padding:0;height:calc(100vh - 0px);position:sticky;top:0;overflow-y:auto}
.sidebar-promo{padding:20px 18px;background:linear-gradient(135deg,#fff7ed,#ffedd5);border-bottom:1px solid #fed7aa}
.sidebar-promo .promo-title{font-size:1rem;font-weight:800;color:#c2410c;margin-bottom:8px}
.sidebar-promo .promo-wx{font-size:.85rem;color:#9a3412;line-height:1.6}
.sidebar-promo .promo-wx b{font-size:.9rem;color:#7c2d12}
.sidebar-promo .promo-tag{display:inline-block;margin-top:8px;padding:3px 10px;background:linear-gradient(135deg,#ff6034,#ff7e3c);color:#fff;border-radius:8px;font-size:.72rem;font-weight:600}
.sidebar-ad{margin:12px 14px;padding:14px 12px;border:1.5px dashed #cbd5e1;border-radius:12px;background:linear-gradient(135deg,#f8fafc,#f1f5f9);text-align:center;transition:.2s}
.sidebar-ad:hover{border-color:#94a3b8;background:linear-gradient(135deg,#f1f5f9,#e2e8f0)}
.sidebar-ad .ad-label{font-size:.7rem;color:#94a3b8;letter-spacing:1px;margin-bottom:6px}
.sidebar-ad .ad-title{font-size:.88rem;font-weight:700;color:#475569;margin-bottom:4px}
.sidebar-ad .ad-desc{font-size:.74rem;color:#64748b;line-height:1.5}
.sidebar-ad .ad-cta{display:inline-block;margin-top:8px;padding:2px 8px;background:#e2e8f0;color:#475569;border-radius:6px;font-size:.68rem;font-weight:600}
.sidebar-ad-gold{border-color:#fcd34d;background:linear-gradient(135deg,#fffbeb,#fef3c7)}
.sidebar-ad-gold:hover{border-color:#f59e0b}
.sidebar-ad-gold .ad-title{color:#92400e}
.sidebar-ad-gold .ad-cta{background:#fde68a;color:#92400e}
.sidebar-ad-blue{border-color:#93c5fd;background:linear-gradient(135deg,#eff6ff,#dbeafe)}
.sidebar-ad-blue:hover{border-color:#3b82f6}
.sidebar-ad-blue .ad-title{color:#1e40af}
.sidebar-ad-blue .ad-cta{background:#bfdbfe;color:#1e40af}
.body-wrap{display:flex;min-height:100vh}
</style></head><body>

<div class="topbar">
  <div class="brand">🐟 闲鱼上新监控</div>
  <div id="userpill" class="userpill" title="退出登录">👤 <span id="username-span">--</span> · <span id="role-span">--</span> · 退出登录</div>
</div>

<div class="body-wrap">
<div class="sidebar">
  <div class="sidebar-promo">
    <div class="promo-title">🔧 定制开发</div>
    <div class="promo-wx">微信：<b>16673162075</b><br>联系人：周同乐</div>
    <span class="promo-tag">功能定制 · 技术支持</span>
  </div>
  <div class="sidebar-ad" id="bind-card" style="text-align:left;border-style:solid;border-color:#a7f3d0;background:linear-gradient(135deg,#ecfdf5,#d1fae5)">
    <div class="ad-label" style="font-size:.82rem;font-weight:800;color:#065f46;margin-bottom:6px">🦑 我的闲鱼号</div>
    <div class="ad-desc" id="bind-state" style="margin-bottom:8px">加载中...</div>
    <div style="display:flex;gap:6px">
      <button class="btn btn-primary btn-sm" id="btn-bind" style="flex:1">绑定 / 换绑</button>
      <button class="btn btn-ghost btn-sm" id="btn-unbind" style="display:none">解绑</button>
    </div>
  </div>
  <div class="sidebar-ad" id="tier-card" style="text-align:left;border-style:solid;border-color:#fcd34d;background:linear-gradient(135deg,#fffbeb,#fef3c7)">
    <div class="ad-label" style="font-size:.82rem;font-weight:800;color:#92400e;margin-bottom:6px">⚡ 扫描速度</div>
    <div style="font-size:.78rem;color:#78350f;line-height:1.9">
      <label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="radio" name="scan-tier" value="eco"> 经济（约15分钟/次）</label>
      <label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="radio" name="scan-tier" value="normal"> 标准（约10分钟/次）</label>
      <label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="radio" name="scan-tier" value="fast"> 极速（约5分钟/次）</label>
    </div>
  </div>
  <div class="sidebar-ad" id="push-card" style="text-align:left;border-style:solid;border-color:#fcd34d;background:linear-gradient(135deg,#fff7ed,#fee2c7)">
    <div class="ad-label" style="font-size:.82rem;font-weight:800;color:#9a3412;margin-bottom:6px">📱 微信推送</div>
    <div class="ad-desc" id="push-state" style="margin-bottom:8px">加载中...</div>
    <input id="input-sendkey" placeholder="SCT... 粘贴 Server酱 SendKey" style="width:100%;padding:6px 8px;font-size:.78rem;margin-bottom:6px;border:1px solid #d6d3d1;border-radius:6px;box-sizing:border-box">
    <div style="display:flex;gap:6px;flex-wrap:wrap">
      <button class="btn btn-primary btn-sm" id="btn-save-sendkey" style="flex:1;min-width:80px">保存</button>
      <button class="btn btn-ghost btn-sm" id="btn-test-push" style="flex:1;min-width:90px">发送测试推送</button>
    </div>
  </div>
  <div class="sidebar-ad" id="cpolar-card" style="text-align:left;border-style:solid;border-color:#93c5fd;background:linear-gradient(135deg,#eff6ff,#dbeafe)">
    <div class="ad-label" style="font-size:.82rem;font-weight:800;color:#1e40af;margin-bottom:6px">🌐 外网地址</div>
    <div class="ad-desc" id="cpolar-state" style="margin-bottom:8px">加载中...</div>
    <div style="display:flex;gap:6px;flex-wrap:wrap">
      <button class="btn btn-primary btn-sm" id="btn-copy-url" style="flex:1;min-width:80px">复制链接</button>
      <button class="btn btn-ghost btn-sm" id="btn-check-push" style="flex:1;min-width:110px">立即检测&推送</button>
    </div>
  </div>
  <div class="sidebar-ad">
    <div class="ad-label">— 广告位招商 —</div>
    <div class="ad-title">您的广告位</div>
    <div class="ad-desc">闲置数码 · 二手好物<br>精准触达买家群体</div>
    <span class="ad-cta">微信 16673162075</span>
  </div>
  <div class="sidebar-ad sidebar-ad-gold">
    <div class="ad-label">★ 黄金广告位 ★</div>
    <div class="ad-title">品牌推广位</div>
    <div class="ad-desc">高曝光 · 低成本<br>每日千次精准展示</div>
    <span class="ad-cta">咨询定制开发</span>
  </div>
  <div class="sidebar-ad sidebar-ad-blue">
    <div class="ad-label">◆ 推荐位招商 ◆</div>
    <div class="ad-title">店铺引流位</div>
    <div class="ad-desc">闲鱼卖家 · 数码商家<br>一站式流量导入</div>
    <span class="ad-cta">联系 周同乐</span>
  </div>
</div>

<div style="flex:1;min-width:0">
<div class="tabs" id="tabs">
  <div class="tab active" data-tab="tasks">📋 任务管理</div>
  <div class="tab" data-tab="matches">✨ 实时匹配 <span class="counter" id="match-count">0</span></div>
  <div class="tab" data-tab="users" id="tab-users">👥 用户管理</div>
</div>

<div class="content">

<div id="panel-tasks" class="panel active">
  <div class="card">
    <div class="row-between">
      <h3 class="card-title">➕ 新增任务</h3>
    </div>
    <div class="form-row">
      <div>
        <label>关键词 *</label>
        <input type="text" id="f-keyword" placeholder="空格分隔=全部需命中，如：固态硬盘 512 nvme" required>
      </div>
      <div>
        <label>价格下限 (¥)</label>
        <input type="number" id="f-pricemin" placeholder="不限" min="0">
      </div>
      <div>
        <label>价格上限 (¥)</label>
        <input type="number" id="f-pricemax" placeholder="不限" min="0">
      </div>
      <div>
        <label>负面提示词 (逗号分隔)</label>
        <input type="text" id="f-exclude" placeholder="如：碎屏,有锁,卡贴">
      </div>
      <div>
        <label>上架时间 (天)</label>
        <input type="number" id="f-maxage" placeholder="不限" min="1">
      </div>
      <div style="display:flex;align-items:center;gap:10px;">
        <label style="margin:0;">启用任务</label>
        <label class="switch"><input type="checkbox" id="f-enabled" checked><span class="slider"></span></label>
      </div>
      <div>
        <button class="btn btn-primary" id="btn-add-task">➕ 新增任务</button>
      </div>
    </div>
  </div>
  <div class="card">
    <div class="row-between">
      <h3 class="card-title">📋 我的任务</h3>
      <div class="row">
        <select id="task-filter-user" style="padding:4px 8px;border-radius:8px;border:1px solid #e5e7eb;font-size:.85rem;background:#fff;display:none">
          <option value="all">全部用户</option>
        </select>
        <button class="btn btn-ghost btn-sm" id="btn-refresh-tasks">🔄 刷新</button>
      </div>
    </div>
    <div id="tasks-list"><div class="empty">加载中...</div></div>
  </div>
</div>

<div id="panel-matches" class="panel">
  <div class="card">
    <div class="row-between">
      <h3 class="card-title">✨ 实时匹配结果</h3>
      <div class="row">
        <select id="match-filter-user" style="padding:4px 8px;border-radius:8px;border:1px solid #e5e7eb;font-size:.85rem;background:#fff;display:none">
          <option value="all">全部用户</option>
        </select>
        <select id="match-filter-task" style="padding:4px 8px;border-radius:8px;border:1px solid #e5e7eb;font-size:.85rem;background:#fff;display:none">
          <option value="all">全部关键词</option>
        </select>
        <span class="counter">last_event_id: <b id="last-event-id">0</b></span>
        <span class="counter" id="scan-countdown">⏳ 下次刷新 <b id="countdown-num">60</b>s</span>
        <button class="btn btn-ghost btn-sm" id="btn-refresh-matches">🔄 刷新</button>
        <button class="btn btn-danger btn-sm" id="btn-clear-matches">🗑 清空</button>
      </div>
    </div>
    <div id="matches-list"><div class="empty">暂无匹配，等待首轮扫描...</div></div>
  </div>
</div>

<div id="health-banner" style="display:none;margin-bottom:12px;padding:10px 16px;border-radius:10px;font-size:.88rem;color:#fff;background:#dc2626"></div>
<div id="panel-users" class="panel">
  <div class="card">
    <h3 class="card-title">➕ 新增用户</h3>
    <div class="form-row">
      <div>
        <label>用户名</label>
        <input type="text" id="u-username" placeholder="新用户名">
      </div>
      <div>
        <label>角色</label>
        <select id="u-role">
          <option value="user">普通用户</option>
          <option value="admin">管理员</option>
        </select>
      </div>
      <div>
        <button class="btn btn-primary" id="btn-add-user">➕ 新增用户</button>
      </div>
    </div>
  </div>
  <div class="card">
    <div class="row-between">
      <h3 class="card-title">👥 用户管理</h3>
      <button class="btn btn-ghost btn-sm" id="btn-refresh-users">🔄 刷新</button>
    </div>
    <div id="users-table-wrap">
      <div class="empty">加载中...</div>
    </div>
  </div>
</div>

</div>

<div id="toast-stack"></div>

<script>
(function(){
'use strict';

var state = {
  me: null,
  ws: null,
  wsRetry: 1000,
  lastEventId: 0,
  matches: [],
  tasks: [],
  users: [],
  matchFilterUser: 'all',
  matchFilterTask: 'all',
  taskFilterUser: 'all',
  pollTimer: null
};

function $(id){return document.getElementById(id)}

function toast(msg, type){
  type = type || 'info';
  var stack = $('toast-stack');
  var el = document.createElement('div');
  el.className = 'toast toast-' + type;
  el.textContent = msg;
  el.onclick = function(){ el.remove(); };
  stack.appendChild(el);
  setTimeout(function(){ if(el.parentNode) el.remove(); }, 4000);
}

function fmtTime(ts){
  if(!ts) return '-';
  var d = new Date(ts * 1000);
  function pad(n){ return n<10?'0'+n:n; }
  return d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate())+' '+pad(d.getHours())+':'+pad(d.getMinutes())+':'+pad(d.getSeconds());
}

async function req(url, opt){
  opt = opt || {};
  opt.credentials = 'same-origin';
  if(opt.body && typeof opt.body === 'object' && !(opt.body instanceof FormData)){
    opt.headers = opt.headers || {};
    opt.headers['Content-Type'] = 'application/json';
    opt.body = JSON.stringify(opt.body);
  }
  var r = await fetch(url, opt);
  if(r.status === 401){ location.href = '/login'; return; }
  if(r.status === 204){ return {ok:true, status:204}; }
  var text = await r.text();
  var data;
  try{ data = text ? JSON.parse(text) : {}; }catch(e){ data = {message:text}; }
  if(r.status === 403){ toast('无权访问', 'error'); throw new Error('forbidden'); }
  if(r.status === 409){
    var m = (data && data.message) || (data && data.detail && data.detail.message) || '操作冲突';
    if(data && (data.detail === 'last_admin_protected' || (data.detail && data.detail.detail === 'last_admin_protected'))){
      m = '❌ 操作被禁止：不能降级最后一个管理员';
    }
    toast(m, 'error');
    throw new Error(m);
  }
  if(r.status >= 400){
    toast('错误 ' + r.status + ': ' + (data.message || data.detail || JSON.stringify(data)), 'error');
    throw new Error('http '+r.status);
  }
  return data;
}

function switchTab(tab){
  document.querySelectorAll('.tab').forEach(function(t){ t.classList.toggle('active', t.dataset.tab === tab); });
  document.querySelectorAll('.panel').forEach(function(p){ p.classList.toggle('active', p.id === 'panel-' + tab); });
}

document.querySelectorAll('.tab').forEach(function(t){
  t.addEventListener('click', function(){ switchTab(t.dataset.tab); });
});

$('userpill').addEventListener('click', async function(){
  try{
    await req('/logout', {method:'POST'});
  }catch(e){}
  location.href = '/login';
});

// ---- Tasks ----
async function loadTasks(){
  var list = await req('/tasks');
  state.tasks = list;
  renderTasks();
  updateMatchFilterTask();
  updateTaskFilter();
}
function updateTaskFilter(){
  var sel = $('task-filter-user');
  if(!state.me || state.me.role !== 'admin'){ sel.style.display='none'; return; }
  sel.style.display='inline-block';
  var opts = '<option value="all">全部用户</option>';
  state.users.forEach(function(u){
    opts += '<option value="'+u.id+'">'+escapeHtml(u.username)+'</option>';
  });
  sel.innerHTML = opts;
  sel.value = state.taskFilterUser;
}
function renderTasks(){
  var el = $('tasks-list');
  if(!state.tasks.length){ el.innerHTML = '<div class="empty">暂无任务，快新增一个吧～</div>'; return; }
  var html = '';
  var isAdmin = state.me && state.me.role === 'admin';
  var filtered = state.tasks;
  if(isAdmin && state.taskFilterUser !== 'all'){
    filtered = state.tasks.filter(function(t){ return String(t.owner_id) === String(state.taskFilterUser); });
  }
  var usersById = {};
  state.users.forEach(function(u){ usersById[String(u.id)] = u; });
  filtered.forEach(function(t){
    var excl = (t.exclude_words||[]).map(function(w){return '<span class="pill">'+escapeHtml(w)+'</span>'}).join(' ');
    var price = (t.price_min != null ? '¥'+t.price_min : '不限') + ' ~ ' + (t.price_max != null ? '¥'+t.price_max : '不限');
    var ownerBadge = (isAdmin && t.owner_username && t.owner_username !== state.me.username) ? ' <span class="pill pill-owner">属于: '+escapeHtml(t.owner_username)+'</span>' : '';
    // 未登录暂停标记：owner 超过 10 天未登录 → 任务扫描暂停
    var pausedBadge = '';
    if(isAdmin){
      var owner = usersById[String(t.owner_id)];
      if(owner && owner.last_login_at && (Date.now()/1000 - owner.last_login_at) > 10*86400){
        pausedBadge = ' <span class="pill pill-paused">未登录已暂停</span>';
      }
    }
    html += '<div class="task-card" data-id="'+t.id+'">'
      + '<label class="switch"><input type="checkbox" class="task-toggle" '+(t.enabled?'checked':'')+'><span class="slider"></span></label>'
      + '<div class="task-main">'
      + '<div class="task-keyword">'+escapeHtml(t.keyword)+ownerBadge+pausedBadge+'</div>'
      + '<div class="task-meta"><span>💰 '+price+'</span>'
      + (t.max_age_days != null ? '<span>📅 '+t.max_age_days+'天内</span>' : '')
      + (excl ? '<span>🚫 负面词: '+excl+'</span>' : '')
      + '<span>🕒 '+fmtTime(t.updated_at || t.created_at)+'</span>'
      + '</div></div>'
      + '<div class="actions">'
      + '<button class="btn btn-ghost btn-sm task-edit">✏️ 编辑</button>'
      + '<button class="btn btn-danger btn-sm task-del">🗑 删除</button>'
      + '</div></div>';
  });
  el.innerHTML = html;
  el.querySelectorAll('.task-toggle').forEach(function(cb, i){
    cb.addEventListener('change', function(){
      var t = filtered[i];
      req('/tasks/'+t.id, {method:'PATCH', body:{enabled: cb.checked}}).then(function(){
        toast(cb.checked ? '已启用任务' : '已停用任务', 'success');
        loadTasks();
      }).catch(function(){});
    });
  });
  el.querySelectorAll('.task-edit').forEach(function(btn, i){
    btn.addEventListener('click', function(){ editTask(filtered[i]); });
  });
  el.querySelectorAll('.task-del').forEach(function(btn, i){
    btn.addEventListener('click', function(){
      var t = filtered[i];
      if(!confirm('确定删除任务 "'+t.keyword+'" ?')) return;
      req('/tasks/'+t.id, {method:'DELETE'}).then(function(){ toast('已删除', 'success'); loadTasks(); }).catch(function(){});
    });
  });
}

async function editTask(task){
  var bg = document.createElement('div');
  bg.className = 'edit-modal-bg';
  bg.innerHTML = '<div class="edit-modal">'
    + '<h3>✏️ 编辑任务</h3>'
    + '<label>关键词（空格分隔，全部需命中）</label>'
    + '<input id="edit-kw" value="'+escapeAttr(task.keyword)+'">'
    + '<label>价格下限 (¥，空=不限)</label>'
    + '<input id="edit-pmin" type="number" min="0" value="'+(task.price_min!=null?task.price_min:'')+'">'
    + '<label>价格上限 (¥，空=不限)</label>'
    + '<input id="edit-pmax" type="number" min="0" value="'+(task.price_max!=null?task.price_max:'')+'">'
    + '<label>负面提示词（逗号分隔，命中则排除）</label>'
    + '<input id="edit-excl" value="'+escapeAttr((task.exclude_words||[]).join(', '))+'">'
    + '<label>上架时间 (天，空=不限)</label>'
    + '<input id="edit-maxage" type="number" min="1" value="'+(task.max_age_days!=null?task.max_age_days:'')+'">'
    + '<div class="modal-actions">'
    + '<button class="btn btn-ghost" id="edit-cancel">取消</button>'
    + '<button class="btn btn-primary" id="edit-save">保存</button>'
    + '</div></div>';
  document.body.appendChild(bg);
  bg.addEventListener('click', function(e){ if(e.target===bg) bg.remove(); });
  bg.querySelector('#edit-cancel').addEventListener('click', function(){ bg.remove(); });
  bg.querySelector('#edit-save').addEventListener('click', async function(){
    var kw = bg.querySelector('#edit-kw').value.trim();
    if(!kw){ toast('关键词不能为空','error'); return; }
    var pmin = bg.querySelector('#edit-pmin').value.trim();
    var pmax = bg.querySelector('#edit-pmax').value.trim();
    var exclStr = bg.querySelector('#edit-excl').value.trim();
    var maxageStr = bg.querySelector('#edit-maxage').value.trim();
    var body = {keyword: kw};
    body.price_min = pmin ? parseInt(pmin,10) : null;
    body.price_max = pmax ? parseInt(pmax,10) : null;
    body.exclude_words = exclStr ? exclStr.split(',').map(function(s){return s.trim();}).filter(Boolean) : [];
    body.max_age_days = maxageStr ? parseInt(maxageStr,10) : null;
    try{
      await req('/tasks/'+task.id, {method:'PATCH', body: body});
      toast('已更新任务 "'+kw+'"','success');
      bg.remove();
      loadTasks();
    }catch(e){ toast('更新失败: '+(e.message||e),'error'); }
  });
}

$('btn-refresh-tasks').addEventListener('click', function(){ loadTasks().catch(function(){}); });
$('btn-add-task').addEventListener('click', function(){
  var kw = $('f-keyword').value.trim();
  if(!kw){ toast('请填写关键词', 'error'); return; }
  var pmin = $('f-pricemin').value;
  var pmax = $('f-pricemax').value;
  var excl = $('f-exclude').value;
  var maxage = $('f-maxage').value;
  var enabled = $('f-enabled').checked;
  var body = {keyword: kw, enabled: enabled};
  if(pmin !== '') body.price_min = parseInt(pmin, 10);
  if(pmax !== '') body.price_max = parseInt(pmax, 10);
  if(excl.trim()) body.exclude_words = excl.split(/[,，]/).map(function(s){return s.trim()}).filter(Boolean);
  if(maxage !== '') body.max_age_days = parseInt(maxage, 10);
  req('/tasks', {method:'POST', body: body}).then(function(){
    toast('✅ 任务已创建', 'success');
    $('f-keyword').value = ''; $('f-pricemin').value = ''; $('f-pricemax').value = ''; $('f-exclude').value = ''; $('f-maxage').value = ''; $('f-enabled').checked = true;
    loadTasks();
  }).catch(function(){});
});

// ---- Matches ----
function updateMatchFilter(){
  var sel = $('match-filter-user');
  if(!state.me || state.me.role !== 'admin'){ sel.style.display='none'; return; }
  sel.style.display='inline-block';
  var opts = '<option value="all">全部用户</option>';
  state.users.forEach(function(u){
    opts += '<option value="'+u.id+'">'+escapeHtml(u.username)+'</option>';
  });
  sel.innerHTML = opts;
  sel.value = state.matchFilterUser;
}
function updateMatchFilterTask(){
  var sel = $('match-filter-task');
  var opts = '<option value="all">全部关键词</option>';
  var uid = state.matchFilterUser;
  state.tasks.forEach(function(t){
    // 管理员选了特定用户时，只列该用户的任务关键词
    if(uid && uid !== 'all' && String(t.owner_id) !== String(uid)) return;
    opts += '<option value="'+t.id+'">'+escapeHtml(t.keyword)+'</option>';
  });
  sel.innerHTML = opts;
  // 切换用户后当前关键词可能不在新列表里，兜底回退到 all
  var exists = false;
  for(var i=0;i<sel.options.length;i++){ if(sel.options[i].value === String(state.matchFilterTask)){exists=true;break;} }
  if(!exists) state.matchFilterTask = 'all';
  sel.value = state.matchFilterTask;
  sel.style.display = opts.indexOf('</option>') !== opts.lastIndexOf('</option>') ? 'inline-block' : 'none';
}
function renderMatches(){
  var el = $('matches-list');
  var isAdmin = state.me && state.me.role === 'admin';
  var filtered = state.matches;
  if(isAdmin && state.matchFilterUser !== 'all'){
    filtered = filtered.filter(function(m){ return String(m.owner_id) === String(state.matchFilterUser); });
  }
  if(state.matchFilterTask !== 'all'){
    filtered = filtered.filter(function(m){ return String(m.task_id) === String(state.matchFilterTask); });
  }
  $('match-count').textContent = filtered.length;
  if(!filtered.length){ el.innerHTML = '<div class="empty">暂无匹配，等待首轮扫描...</div>'; return; }
  var html = '';
  var seen = {};
  filtered.slice().sort(function(a,b){return (b.event_id||0)-(a.event_id||0)}).forEach(function(m){
    if(seen[m.event_id]) return;
    seen[m.event_id] = true;
    var ownerBadge = (isAdmin && m.owner_username) ? ' <span class="pill pill-owner">用户: '+escapeHtml(m.owner_username)+'</span>' : '';
    html += '<div class="match-row">'
      + (m.image ? '<img class="thumb" src="'+escapeAttr(m.image)+'" onerror="this.style.display=\\'none\\'" alt="缩略图">' : '<div class="thumb"></div>')
      + '<div class="match-main">'
      + '<a class="match-title" href="'+escapeAttr(m.url)+'" target="_blank" rel="noopener">'+escapeHtml(m.title || '(无标题)')+'</a>'
      + '<div class="match-meta"><span class="price">¥'+(m.price!=null?m.price:'-')+'</span>'
      + '<span>关键词: <b>'+escapeHtml(taskKeywordFor(m.task_id))+'</b></span>'
      + ownerBadge
      + '<span>🕒 '+fmtTime(m.created_at)+'</span>'
      + '</div></div></div>';
  });
  el.innerHTML = html;
}

function taskKeywordFor(taskId){
  for(var i=0;i<state.tasks.length;i++) if(state.tasks[i].id === taskId) return state.tasks[i].keyword;
  return '#'+taskId;
}

function pushMatch(m, silent){
  if(!m || !m.event_id) return;
  for(var i=0;i<state.matches.length;i++) if(state.matches[i].event_id === m.event_id) return;
  state.matches.unshift(m);
  if(state.matches.length > 200) state.matches.length = 200;
  if(m.event_id > state.lastEventId) state.lastEventId = m.event_id;
  $('last-event-id').textContent = state.lastEventId;
  renderMatches();
  _cdSec = 60;
  if(!silent) toast('🔔 新匹配：' + (m.title||'') + ' ¥' + (m.price!=null?m.price:''), 'info');
}

async function pollMatches(){
  try{
    var list = await req('/matches?since=' + state.lastEventId);
    (list||[]).forEach(function(m){ pushMatch(m, true); });
  }catch(e){}
}

// 健康检查：每 30 秒检测闲鱼登录态，异常时弹窗提醒
async function checkHealth(){
  try{
    var h = await req('/health');
    if(h.state === 'down' || h.state === 'captcha'){
      var d = h.detail || '';
      var msg;
      if(d.indexOf('RGV587') !== -1){
        msg = '⚠️ 触发闲鱼风控(RGV587)：请用闲鱼App扫风控页二维码自助验证，或等待冷却自动解除（系统已自动降频重试）。';
        if(!(state.me && state.me.xianyu_bound)){
          msg += ' 💡 提示：在左侧「我的闲鱼号」绑定你自己的闲鱼号，任务改用你自己的号扫描，与系统账号风险隔离。';
        }
      }else if(d.indexOf('not logged in') !== -1 || d.indexOf('no storage state') !== -1 || d.indexOf('没有') !== -1){
        msg = '⚠️ 闲鱼登录已过期，请重新扫码登录！';
      }else{
        msg = '⚠️ 闲鱼接口异常：' + d.slice(0, 120);
      }
      toast(msg, 'error');
      var banner = $('health-banner');
      if(banner){
        banner.style.display = 'block';
        banner.textContent = msg;
        banner.className = 'health-banner-error';
      }
    }else{
      var banner = $('health-banner');
      if(banner){
        banner.style.display = 'none';
      }
    }
  }catch(e){}
}
checkHealth();
setInterval(checkHealth, 30000);

// 刷新倒计时（后端扫描完成后通过 WebSocket 推送下次刷新预估时间）
var _cdSec = 60;
setInterval(function(){
  if(_cdSec > 0) _cdSec--;
  var el = document.getElementById('countdown-num');
  if(el) el.textContent = _cdSec > 0 ? _cdSec : '扫描中';
}, 1000);

$('btn-refresh-matches').addEventListener('click', async function(){
  var btn = this;
  btn.disabled = true;
  try{
    state.matches = [];
    state.lastEventId = 0;
    $('last-event-id').textContent = '0';
    renderMatches();
    var list = await req('/matches?since=0');
    (list||[]).forEach(function(m){ pushMatch(m, true); });
    toast('已刷新，共 ' + state.matches.length + ' 条匹配', 'success');
  }catch(e){
    toast('刷新失败: ' + (e.message||e), 'error');
  }finally{
    btn.disabled = false;
  }
});

$('btn-clear-matches').addEventListener('click', async function(){
  if(!confirm('确定清空所有匹配历史？此操作不可撤销。')) return;
  try{
    var r = await req('/matches', {method:'DELETE'});
    state.matches = [];
    state.lastEventId = 0;
    $('last-event-id').textContent = '0';
    renderMatches();
    toast('已清空 ' + (r.deleted||0) + ' 条匹配', 'success');
  }catch(e){ toast('清空失败: ' + (e.message||e), 'error'); }
});

// ---- Users (admin only) ----
async function loadUsers(){
  var list = await req('/users');
  state.users = list;
  renderUsers();
  updateMatchFilter();
  updateTaskFilter();
}

function renderUsers(){
  var el = $('users-table-wrap');
  if(!state.users.length){ el.innerHTML = '<div class="empty">暂无用户</div>'; return; }
  var html = '<table><thead><tr><th>ID</th><th>用户名</th><th>角色</th><th>任务数</th><th>创建时间</th><th>操作</th></tr></thead><tbody>';
  state.users.forEach(function(u){
    var isSelf = state.me && u.id === state.me.id;
    var rolePill = u.role === 'admin'
      ? '<span class="pill pill-admin">管理员</span>'
      : '<span class="pill pill-user">普通用户</span>';
    html += '<tr>'
      + '<td>'+u.id+'</td>'
      + '<td><span class="uname" data-id="'+u.id+'">'+escapeHtml(u.username)+'</span></td>'
      + '<td>'+rolePill+'</td>'
      + '<td>'+(u.task_count!=null?u.task_count:0)+'</td>'
      + '<td>'+fmtTime(u.created_at)+'</td>'
      + '<td class="actions">';
    if(u.role === 'user'){
      html += '<button class="btn btn-primary btn-sm user-promote" data-id="'+u.id+'">升级</button>';
    }else{
      html += '<button class="btn btn-ghost btn-sm user-demote" data-id="'+u.id+'" '+(isSelf?'disabled style="opacity:.4;cursor:not-allowed;"':'')+'>降级</button>';
    }
    html += '<button class="btn btn-ghost btn-sm user-rename" data-id="'+u.id+'">重命名</button>';
    html += '<button class="btn btn-danger btn-sm user-del" data-id="'+u.id+'" '+(isSelf?'disabled style="opacity:.4;cursor:not-allowed;"':'')+'>删除</button>';
    html += '</td></tr>';
  });
  html += '</tbody></table>';
  el.innerHTML = html;
  el.querySelectorAll('.user-promote').forEach(function(b){ b.onclick = function(){ doRole(+b.dataset.id, 'admin'); }; });
  el.querySelectorAll('.user-demote').forEach(function(b){ b.onclick = function(){ if(b.disabled) return; if(confirm('确定降级此管理员为普通用户？')) doRole(+b.dataset.id, 'user'); }; });
  el.querySelectorAll('.user-rename').forEach(function(b){ b.onclick = function(){ doRename(+b.dataset.id); }; });
  el.querySelectorAll('.user-del').forEach(function(b){ b.onclick = function(){ if(b.disabled) return; if(confirm('确定删除该用户？（其任务和匹配也会受影响）')) doDel(+b.dataset.id); }; });
}

function doRole(id, role){
  req('/users/'+id, {method:'PATCH', body:{role:role}}).then(function(){ toast('角色已更新', 'success'); loadUsers(); }).catch(function(){});
}
function doRename(id){
  var u = state.users.find(function(x){return x.id===id});
  if(!u) return;
  var nn = prompt('输入新用户名', u.username);
  if(nn == null) return;
  nn = nn.trim();
  if(!nn){ toast('用户名不能为空', 'error'); return; }
  req('/users/'+id, {method:'PATCH', body:{username:nn}}).then(function(){ toast('已重命名', 'success'); loadUsers(); }).catch(function(){});
}
function doDel(id){
  req('/users/'+id, {method:'DELETE'}).then(function(){ toast('已删除用户', 'success'); loadUsers(); }).catch(function(){});
}

$('btn-refresh-users').addEventListener('click', function(){ loadUsers().catch(function(){}); });
$('btn-add-user').addEventListener('click', function(){
  var un = $('u-username').value.trim();
  if(!un){ toast('请输入用户名', 'error'); return; }
  var role = $('u-role').value;
  req('/users', {method:'POST', body:{username:un, role:role}}).then(function(){
    toast('✅ 用户已创建', 'success');
    $('u-username').value = ''; $('u-role').value = 'user';
    loadUsers();
  }).catch(function(){});
});

// ---- WS ----
function connectWS(){
  var proto = location.protocol === 'https:' ? 'wss://' : 'ws://';
  var tok = localStorage.getItem('xy_token') || '';
  var url = proto + location.host + '/ws?token=' + encodeURIComponent(tok);
  var ws = new WebSocket(url);
  state.ws = ws;
  ws.onopen = function(){ state.wsRetry = 1000; };
  ws.onclose = function(){
    state.ws = null;
    var delay = Math.min(state.wsRetry, 15000);
    setTimeout(connectWS, delay);
    state.wsRetry *= 2;
  };
  ws.onerror = function(){ try{ ws.close(); }catch(e){} };
  ws.onmessage = function(e){
    var msg; try{ msg = JSON.parse(e.data); }catch(err){ return; }
    if(!msg) return;
    if(msg.type === 'hello'){
      // no-op; hello also carries user but we already have /me
    }else if(msg.type === 'scan_complete'){
      _cdSec = msg.next_interval || 60;
    }else if(msg.type === undefined && msg.event_id){
      pushMatch(msg);
    }else if(msg.event_id){
      pushMatch(msg);
    }
  };
}

// ---- Helpers ----
function escapeHtml(s){
  if(s == null) return '';
  return String(s).replace(/[&<>"']/g, function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});
}
function escapeAttr(s){ return escapeHtml(s); }

// ---- 我的闲鱼号绑定（事2）----
var bindSessionId = null;
var bindPollTimer = null;
var bindModalEl = null;

var BIND_STATUS_TEXT = {
  pending: '正在获取二维码...',
  waiting_scan: '请用闲鱼 App 扫描二维码',
  scanned: '已扫码，请在闲鱼 App 中确认登录',
  confirmed: '已确认，正在保存登录态...',
  saved: '✅ 绑定成功',
  canceled: '已取消',
  failed: '绑定失败'
};

function renderBindCard(){
  var bound = !!(state.me && state.me.xianyu_bound);
  var el = $('bind-state');
  if(el){
    el.innerHTML = bound
      ? '<span style="color:#065f46;font-weight:700">✅ 已绑定自己的闲鱼号</span><br><span style="color:#047857">你的任务将用你自己的号扫描（风险隔离）</span>'
      : '<span style="color:#475569">当前使用系统账号扫描。</span><span style="color:#059669">绑定自己的闲鱼号可隔离风控风险</span>';
  }
  var unbindBtn = $('btn-unbind');
  if(unbindBtn) unbindBtn.style.display = bound ? '' : 'none';
}

function closeBindModal(){
  if(bindPollTimer){ clearTimeout(bindPollTimer); bindPollTimer = null; }
  bindSessionId = null;
  if(bindModalEl){ bindModalEl.remove(); bindModalEl = null; }
}

function openBindModal(){
  closeBindModal();
  bindModalEl = document.createElement('div');
  bindModalEl.className = 'edit-modal-bg';
  bindModalEl.innerHTML = '<div class="edit-modal" style="text-align:center">'
    + '<h3>🦑 绑定我的闲鱼号</h3>'
    + '<div style="margin:10px auto;padding:8px;background:#fff;border:1px solid #e2e8f0;border-radius:12px;display:inline-block">'
    + '<img id="bind-qr-img" alt="二维码加载中" style="width:220px;height:220px;display:block">'
    + '</div>'
    + '<div id="bind-status-text" style="font-size:.9rem;color:#334155;margin-bottom:14px">正在获取二维码...</div>'
    + '<div class="modal-actions" style="justify-content:center">'
    + '<button class="btn btn-ghost" id="btn-bind-cancel">取消</button>'
    + '</div></div>';
  bindModalEl.addEventListener('click', function(ev){ if(ev.target === bindModalEl) closeBindModal(); });
  document.body.appendChild(bindModalEl);
  $('btn-bind-cancel').addEventListener('click', function(){
    if(bindSessionId){ req('/bind/cancel', {method:'POST', body:{session_id: bindSessionId}}).catch(function(){}); }
    closeBindModal();
  });
}

function pollBindStatus(){
  if(!bindSessionId) return;
  req('/bind/status?session_id=' + encodeURIComponent(bindSessionId)).then(function(r){
    if(!bindModalEl) return;
    var img = $('bind-qr-img');
    var txt = $('bind-status-text');
    if(r.qr_data_url && img) img.src = r.qr_data_url;
    if(txt) txt.textContent = BIND_STATUS_TEXT[r.status] || r.status;
    if(r.status === 'saved'){
      state.me.xianyu_bound = true;
      toast('✅ 闲鱼号绑定成功，下一轮扫描生效', 'success');
      closeBindModal();
      renderBindCard();
      return;
    }
    if(r.status === 'failed' || r.status === 'canceled'){
      toast('绑定未完成：' + (r.error || BIND_STATUS_TEXT[r.status] || r.status), 'error');
      closeBindModal();
      return;
    }
    bindPollTimer = setTimeout(pollBindStatus, 1500);
  }).catch(function(){ closeBindModal(); });
}

$('btn-bind').addEventListener('click', async function(){
  try{
    var r = await req('/bind/start', {method:'POST'});
    openBindModal();               // 先开弹窗（内部 closeBindModal 会清旧 session）
    bindSessionId = r.session_id;  // 再赋值，避免被 openBindModal→closeBindModal 清掉
    pollBindStatus();
  }catch(e){}
});

$('btn-unbind').addEventListener('click', async function(){
  if(!confirm('确定解绑自己的闲鱼号？解绑后任务恢复用系统账号扫描。')) return;
  try{
    await req('/bind', {method:'DELETE'});
    state.me.xianyu_bound = false;
    renderBindCard();
    toast('已解绑，下一轮扫描生效', 'success');
  }catch(e){}
});

// ---- 扫描速度三档（事3）----
function loadTier(){
  var t = (state.me && state.me.scan_tier) || 'normal';
  var radio = document.querySelector('input[name=scan-tier][value="' + t + '"]');
  if(radio) radio.checked = true;
}
document.querySelectorAll('input[name=scan-tier]').forEach(function(r){
  r.addEventListener('change', async function(){
    var tier = this.value;
    if(tier === 'fast'){
      var ok = confirm('⚠️ 极速档（约5分钟/次）会显著增加触发闲鱼风控(RGV587)的概率，\\n一旦风控你的任务将被暂停扫描、只能等待冷却。\\n\\n确定切换到极速档？');
      if(!ok){ loadTier(); return; }
    }
    try{
      var resp = await req('/me/scan-tier', {method:'POST', body:{tier: tier}});
      state.me.scan_tier = resp.scan_tier || tier;
      toast('扫描速度已更新（下一轮生效）', 'success');
    }catch(e){ loadTier(); }
  });
});

// ---- 全局设置：微信推送 + 外网地址（admin only，普通用户不显示两张卡片即可）----
state.pushCfg = null;

function formatTimeAgo(ts){
  if(!ts) return '暂无';
  var d = new Date(ts * 1000);
  var now = new Date();
  var diff = Math.floor((now - d) / 1000);
  if(diff < 60) return diff + ' 秒前';
  if(diff < 3600) return Math.floor(diff/60) + ' 分钟前';
  if(diff < 86400) return Math.floor(diff/3600) + ' 小时前';
  var mm = String(d.getMonth()+1).padStart(2,'0');
  var dd = String(d.getDate()).padStart(2,'0');
  var hh = String(d.getHours()).padStart(2,'0');
  var mi = String(d.getMinutes()).padStart(2,'0');
  return mm+'-'+dd+' '+hh+':'+mi;
}

function renderPushCard(){
  var pushStateEl = $('push-state');
  var cpolarStateEl = $('cpolar-state');
  if(!state.pushCfg){
    if(pushStateEl) pushStateEl.textContent = '加载中...';
    if(cpolarStateEl) cpolarStateEl.textContent = '加载中...';
    return;
  }
  var cfg = state.pushCfg;
  if(pushStateEl){
    if(cfg.configured){
      pushStateEl.innerHTML = '✅ 已配置 <span style="opacity:.7">（尾号 ' + escapeHtml(cfg.sendkey_tail||'') + '）</span><br>'
        + '<span style="opacity:.7;font-size:.75rem">最近推送：' + formatTimeAgo(cfg.last_push_at) + '</span>';
    }else{
      pushStateEl.innerHTML = '❌ 未配置 — 外网地址变化时无法推送微信通知<br>'
        + '<span style="opacity:.7;font-size:.75rem">粘贴上方输入框的 SCTxxxxx SendKey → 点保存</span>';
    }
  }
  if(cpolarStateEl){
    if(cfg.cpolar_url){
      cpolarStateEl.innerHTML = '<span style="word-break:break-all">📌 ' + escapeHtml(cfg.cpolar_url) + '</span><br>'
        + '<span style="opacity:.7;font-size:.75rem">更新时间：' + formatTimeAgo(cfg.cpolar_updated_at) + '</span>';
    }else{
      cpolarStateEl.innerHTML = '⚠️ 暂未检测到外网地址（确认 cpolar 是否已启动并映射本地 8000 端口）<br>'
        + '<span style="opacity:.7;font-size:.75rem">可以点右侧「立即检测」手动刷新</span>';
    }
  }
}

async function loadPushCfg(){
  try{
    state.pushCfg = await req('/settings/push');
  }catch(e){
    // 非 admin 或接口未就绪：隐藏两张卡片（避免普通用户看到 admin 的输入框但点不动）
    var pc = $('push-card'); var cc = $('cpolar-card');
    if(pc) pc.style.display = 'none';
    if(cc) cc.style.display = 'none';
    return;
  }
  renderPushCard();
}

$('btn-save-sendkey').addEventListener('click', async function(){
  var k = ($('input-sendkey')||{}).value || '';
  if(!k){ toast('请先粘贴 SendKey','error'); return; }
  try{
    var r = await req('/settings/push', {method:'POST', body:{serverchan_sendkey: k}});
    if(r && r.ok){
      toast('✅ SendKey 已保存', 'success');
      await loadPushCfg();
      ($('input-sendkey')||{}).value = '';
    }else{
      toast('保存失败：' + ((r&&r.error)||'未知'), 'error');
    }
  }catch(e){ toast('保存失败：'+(e.message||e), 'error'); }
});

$('btn-test-push').addEventListener('click', async function(){
  var btn = this; btn.disabled = true;
  try{
    var r = await req('/settings/push/test');
    if(r && r.ok){
      toast('✅ 测试推送已发送，去微信查收（Server酱可能延迟 1-10 秒）', 'success');
      await loadPushCfg();
    }else{
      toast('推送失败：' + ((r&&r.error)||'未知'), 'error');
    }
  }catch(e){ toast('推送失败：'+(e.message||e), 'error'); }
  finally{ btn.disabled = false; }
});

$('btn-copy-url').addEventListener('click', async function(){
  var url = ((state.pushCfg||{}).cpolar_url || '').trim();
  if(!url){ toast('当前还没有检测到外网地址，先点「立即检测」试试', 'error'); return; }
  var target = url + '/app';
  try{
    if(navigator.clipboard && navigator.clipboard.writeText){
      await navigator.clipboard.writeText(target);
    }else{
      var ta = document.createElement('textarea'); ta.value = target;
      ta.style.position='fixed'; ta.style.opacity='0'; document.body.appendChild(ta);
      ta.select(); document.execCommand('copy'); document.body.removeChild(ta);
    }
    toast('已复制：' + target, 'success');
  }catch(e){ toast('复制失败: '+(e.message||e), 'error'); }
});

$('btn-check-push').addEventListener('click', async function(){
  var btn = this; btn.disabled = true;
  try{
    var r = await req('/settings/cpolar/check', {method:'POST', body:{force_push: true}});
    await loadPushCfg();
    if(r && r.error){
      toast('检测/推送异常：' + r.error, 'error');
    }else if(r && r.pushed){
      toast('✅ 已检测并推送最新 URL：' + (r.new_url||'') + '，去微信查收', 'success');
    }else{
      toast('URL 未变化：' + (r && r.new_url ? r.new_url : '空'), 'info');
    }
  }catch(e){ toast('检测失败：'+(e.message||e), 'error'); }
  finally{ btn.disabled = false; }
});

// ---- Init ----
document.addEventListener('DOMContentLoaded', async function(){
  try{
    var me = await req('/me');
    state.me = me;
    $('username-span').textContent = me.username || '-';
    $('role-span').textContent = me.role === 'admin' ? '管理员' : '普通用户';
    if(me.role !== 'admin'){
      var tu = $('tab-users'); if(tu) tu.style.display = 'none';
      var pc = $('push-card'); if(pc) pc.style.display = 'none';
      var cc = $('cpolar-card'); if(cc) cc.style.display = 'none';
    }
    renderBindCard();
    loadTier();
  }catch(e){
    return;
  }
  try{
    // admin 用户：拉全局推送 / cpolar 设置
    if(state.me && state.me.role === 'admin'){
      loadPushCfg();
    }
  }catch(e){}
  try{
    var lr = await req('/login', {method:'POST', body:{username: state.me.username}});
    if(lr && lr.token){ localStorage.setItem('xy_token', lr.token); }
  }catch(e){}
  connectWS();
  loadTasks().catch(function(){});
  pollMatches();
  state.pollTimer = setInterval(pollMatches, 15000);
  $('match-filter-user').addEventListener('change', function(){
    state.matchFilterUser = this.value;
    updateMatchFilterTask();
    renderMatches();
  });
  $('match-filter-task').addEventListener('change', function(){
    state.matchFilterTask = this.value;
    renderMatches();
  });
  $('task-filter-user').addEventListener('change', function(){
    state.taskFilterUser = this.value;
    renderTasks();
  });
  if(state.me && state.me.role === 'admin'){ loadUsers().catch(function(){}); }
});

})();
</script>
</div></div>
</body></html>"""


class LoginRequest(BaseModel):
    username: str
    next: str | None = None


def _user_to_dict(u: User, task_count: bool = False) -> dict:
    d = {
        "id": u.id,
        "username": u.username,
        "role": u.role,
        "created_at": u.created_at,
        "last_login_at": u.last_login_at,
        "xianyu_bound": bool(u.xianyu_storage_state),
        "scan_tier": u.scan_tier or "normal",
    }
    if task_count:
        d["task_count"] = u.task_count
    return d


def _task_to_dict(t: Task) -> dict:
    return {
        "id": t.id,
        "keyword": t.keyword,
        "owner_id": t.owner_id,
        "owner_username": t.owner_username,
        "price_min": t.price_min,
        "price_max": t.price_max,
        "exclude_words": t.exclude_words,
        "enabled": t.enabled,
        "max_age_days": t.max_age_days,
        "created_at": t.created_at,
        "updated_at": t.updated_at,
    }


def create_app(*, task_repo, match_repo, health_repo, push_hub: PushHub,
               users_repo: UsersRepo, sessions_repo: SessionsRepo,
               scanner=None, source_name: str = "default",
               settings=None, conn=None) -> FastAPI:
    from xianyu_monitor.config import Settings as _Settings
    if settings is None:
        settings = _Settings()
    app = FastAPI(title="xianyu-monitor")
    require_current_user, require_admin_user, require_ws_user = _build_deps(users_repo, sessions_repo)

    # ── 根路径 ──────────────────────────────────────────────────────────────

    @app.get("/")
    def root():
        return RedirectResponse(url="/login", status_code=302)

    # ── 登录 / 登出 ──────────────────────────────────────────────────────────

    def _error_page(msg: str) -> str:
        box = f'<div class="err">{msg}</div>'
        return _LOGIN_PAGE.format(err_html=box)

    @app.get("/login", response_class=HTMLResponse)
    def login_page(next: str | None = None):
        resp = HTMLResponse(_LOGIN_PAGE.format(err_html=""))
        resp.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
        return resp

    @app.post("/login")
    async def do_login(
        request: Request,
        next_q: str | None = Query(default=None, alias="next"),
    ):
        ctype = (request.headers.get("content-type") or "").lower()
        username: str | None = None
        next_val: str | None = next_q
        accept_html = "text/html" in (request.headers.get("accept") or "")
        is_json = False
        if "application/json" in ctype:
            is_json = True
            try:
                data = await request.json()
                username = (data or {}).get("username")
                if next_val is None:
                    next_val = (data or {}).get("next")
            except Exception:
                username = None
            accept_html = False
        else:
            form = await request.form()
            username = form.get("username")
            if next_val is None:
                next_val = form.get("next")
        if not username or not isinstance(username, str):
            if accept_html:
                return HTMLResponse(_error_page("请填写用户名"), status_code=400)
            raise HTTPException(status_code=400, detail="username required")
        token, user = create_session(username, users=users_repo, sessions=sessions_repo)
        if token is None or user is None:
            if accept_html:
                return HTMLResponse(
                    _error_page("该用户名未在白名单中，无法登录"),
                    status_code=401,
                )
            raise HTTPException(status_code=401, detail="username not in whitelist")

        redirect_url = None
        if next_val and isinstance(next_val, str) and next_val.startswith("/"):
            redirect_url = next_val
        else:
            redirect_url = "/app"

        if accept_html:
            resp = RedirectResponse(
                url=redirect_url, status_code=status.HTTP_303_SEE_OTHER,
            )
        else:
            body = {
                "token": token,
                "username": user.username,
                "role": user.role,
                "expires_in": DEFAULT_SESSION_TTL,
                "redirect": redirect_url,
            }
            resp = JSONResponse(body)
        resp.set_cookie(
            SESSION_COOKIE, token,
            max_age=DEFAULT_SESSION_TTL,
            httponly=True, samesite="lax",
        )
        return resp

    @app.post("/logout", status_code=204)
    async def do_logout(request: Request,
                        _: User = Depends(require_current_user)):
        from xianyu_monitor.auth import extract_token
        auth = request.headers.get("authorization")
        cookie = request.cookies.get(SESSION_COOKIE)
        token = extract_token(cookie, auth)
        if token:
            sessions_repo.revoke(token)
        resp = Response(status_code=204)
        resp.delete_cookie(SESSION_COOKIE)
        return resp

    # ── 公共端点 ────────────────────────────────────────────────────────────

    @app.get("/health")
    def get_health():
        state, detail, _ = health_repo.aggregate()
        return {"source": "aggregate", "state": state, "detail": detail}

    @app.get("/health/all")
    def get_health_all():
        state, detail, sources = health_repo.aggregate()
        return {"state": state, "detail": detail, "sources": sources}

    # ── /me ────────────────────────────────────────────────────────────────

    @app.get("/me")
    def get_me(user: User = Depends(require_current_user)):
        u_with_tc = users_repo.get(user.id, task_count=True) if user.id else user
        return _user_to_dict(u_with_tc, task_count=True)

    # ── 我的闲鱼号绑定（事2）/ 扫描档位（事3）───────────────────────────────

    bind_owners: dict[str, int] = {}  # bind session_id → user_id

    def _bind_confirmed(user: User, sess: webbind.QrLoginSession) -> None:
        """扫码确认成功：把登录态路径写入用户绑定。"""
        path = str(Path(sess.storage_state_path).resolve())
        users_repo.set_xianyu_storage_state(user.id, path)

    @app.post("/bind/start")
    async def bind_start(user: User = Depends(require_current_user)):
        # 一个用户同时只保留一个进行中的绑定会话
        for sid, uid in list(bind_owners.items()):
            if uid == user.id:
                webbind.cancel_bind_session(sid)
                bind_owners.pop(sid, None)
        webbind.cleanup_bind_sessions()
        storage_path = Path(f"accounts/user_{user.id}/storage-state.json")
        try:
            session_id = webbind.start_bind_session(str(storage_path))
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"启动扫码会话失败: {e}")
        bind_owners[session_id] = user.id
        return {"session_id": session_id, "status": "pending", "qr_data_url": ""}

    @app.get("/bind/status")
    async def bind_status(session_id: str, user: User = Depends(require_current_user)):
        if bind_owners.get(session_id) != user.id:
            raise HTTPException(status_code=404, detail="bind session not found")
        sess = webbind.get_bind_session(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="bind session not found")
        if sess.status == webbind.SAVED:
            _bind_confirmed(user, sess)
        return {
            "status": sess.status,
            "qr_data_url": sess.qr_data_url,
            "error": sess.error,
            "xianyu_bound": bool(users_repo.get(user.id).xianyu_storage_state)
            if users_repo.get(user.id) else False,
        }

    @app.post("/bind/cancel")
    async def bind_cancel(session_id: str = "", user: User = Depends(require_current_user)):
        target = session_id
        if not target:
            for sid, uid in bind_owners.items():
                if uid == user.id:
                    target = sid
                    break
        if target and bind_owners.get(target) == user.id:
            webbind.cancel_bind_session(target)
            bind_owners.pop(target, None)
        return {"status": "canceled"}

    @app.delete("/bind")
    async def bind_unbind(user: User = Depends(require_current_user)):
        # 取消进行中的会话 + 解绑（scanner 下一轮自动清理专属槽）
        for sid, uid in list(bind_owners.items()):
            if uid == user.id:
                webbind.cancel_bind_session(sid)
                bind_owners.pop(sid, None)
        users_repo.set_xianyu_storage_state(user.id, None)
        return {"xianyu_bound": False}

    class ScanTierBody(BaseModel):
        tier: str

    @app.post("/me/scan-tier")
    def set_scan_tier(body: ScanTierBody, user: User = Depends(require_current_user)):
        try:
            updated = users_repo.set_scan_tier(user.id, body.tier)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except KeyError:
            raise HTTPException(status_code=404, detail="user not found")
        return {"scan_tier": updated.scan_tier}

    # ── /settings/*：全局设置（admin only）─────────────────────────────────
    from xianyu_monitor.store import (
        SettingsKVRepo, KEY_PUSH_SERVERCHAN_SENDKEY,
        KEY_CPOLAR_LAST_URL, KEY_CPOLAR_LAST_PUSH_AT,
    )
    settings_kv = SettingsKVRepo(conn)

    from xianyu_monitor.notifiers import (
        ServerChanNotifier, md_url_change, md_test_push,
    )
    from xianyu_monitor.cpolar import CpolarMonitor

    notifier = ServerChanNotifier(
        get_send_key=lambda: settings_kv.get_str(KEY_PUSH_SERVERCHAN_SENDKEY),
    )

    async def _on_cpolar_changed(old_url: str, new_url: str) -> None:
        title, desp = md_url_change(new_url)
        try:
            await notifier.send(title, desp)
            _log.info("[cpolar] URL 变化推送成功: %s -> %s", old_url or "(空)", new_url)
        except Exception as e:  # noqa: BLE001
            _log.error("[cpolar] URL 变化推送失败: %s", e)
            raise

    cpolar_monitor = CpolarMonitor(
        get_last_url=lambda: settings_kv.get_str(KEY_CPOLAR_LAST_URL),
        set_last_url=lambda u: settings_kv.set_str(KEY_CPOLAR_LAST_URL, u),
        get_last_push_at=lambda: settings_kv.get_float(KEY_CPOLAR_LAST_PUSH_AT),
        set_last_push_at=lambda t: settings_kv.set_float(KEY_CPOLAR_LAST_PUSH_AT, t),
        on_change=_on_cpolar_changed,
        interval_sec=60,
        min_push_gap_sec=30,
    )

    # startup/shutdown lifecycle 注册（FastAPI 旧版 @app.on_event）
    @app.on_event("startup")
    async def _startup_push_and_cpolar():
        import asyncio as _aio
        _aio.create_task(cpolar_monitor.run_forever())

    @app.on_event("shutdown")
    async def _shutdown_cpolar():
        cpolar_monitor.stop()

    class PushSaveBody(BaseModel):
        serverchan_sendkey: str

    @app.get("/settings/push")
    def get_settings_push(_: User = Depends(require_admin_user)):
        key = settings_kv.get_str(KEY_PUSH_SERVERCHAN_SENDKEY)
        cpolar_url = settings_kv.get_str(KEY_CPOLAR_LAST_URL)
        cpolar_at = settings_kv.get_float(KEY_CPOLAR_LAST_PUSH_AT)
        if key:
            tail = key[-3:] if len(key) >= 3 else key
            sendkey_tail = "**" + tail
        else:
            sendkey_tail = ""
        # cpolar URL 变化时也会记一次 last_push_at；另一种推送（测试推送）不改它
        return {
            "configured": bool(key),
            "sendkey_tail": sendkey_tail,
            "last_push_at": cpolar_at,
            "cpolar_url": cpolar_url,
            "cpolar_updated_at": cpolar_at,
        }

    @app.post("/settings/push")
    def post_settings_push(body: PushSaveBody, _: User = Depends(require_admin_user)):
        k = (body.serverchan_sendkey or "").strip()
        if not k:
            return {"ok": False, "error": "SendKey 不能为空"}
        if len(k) < 10:
            return {"ok": False, "error": "SendKey 看起来不合法（过短），请重新复制"}
        try:
            settings_kv.set_str(KEY_PUSH_SERVERCHAN_SENDKEY, k)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"保存失败: {e}"}
        return {"ok": True}

    @app.post("/settings/push/test")
    async def post_settings_push_test(_: User = Depends(require_admin_user)):
        cpolar_url = settings_kv.get_str(KEY_CPOLAR_LAST_URL)
        title, desp = md_test_push(cpolar_url)
        try:
            resp = await notifier.send(title, desp)
            # 测试推送也记一个上次推送时间，方便前端卡片显示"最近推送 xx"
            settings_kv.set_float(KEY_CPOLAR_LAST_PUSH_AT, time.time())
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e), "response": None}
        return {"ok": True, "response": resp}

    class CpolarCheckBody(BaseModel):
        force_push: bool = False

    @app.post("/settings/cpolar/check")
    async def post_cpolar_check(body: CpolarCheckBody,
                                _: User = Depends(require_admin_user)):
        res = await cpolar_monitor.run_once(force_push=bool(body.force_push))
        return {
            "prev_url": res.get("prev_url"),
            "new_url": res.get("new_url"),
            "pushed": bool(res.get("pushed")),
            "error": res.get("error"),
        }

    # ── /app ───────────────────────────────────────────────────────────────

    @app.get("/app", response_class=HTMLResponse)
    def admin_app(request: Request):
        # 页面级路由：未登录/token 过期时跳登录页，而不是报 401 JSON
        cookie = request.cookies.get(SESSION_COOKIE)
        token = extract_token(cookie, request.headers.get("authorization"))
        user = verify_token(token, sessions_repo, users_repo) if token else None
        if user is None:
            return RedirectResponse(url="/login", status_code=302)
        resp = HTMLResponse(APP_HTML)
        resp.headers["Cache-Control"] = "public, max-age=120, stale-while-revalidate=600"
        return resp

    # ── /users CRUD (admin only) ────────────────────────────────────────────

    @app.get("/users")
    def list_users(_: User = Depends(require_admin_user)):
        return [_user_to_dict(u, task_count=True) for u in users_repo.list(task_count=True)]

    @app.post("/users", status_code=201)
    def create_user(body: UserCreate, _: User = Depends(require_admin_user)):
        u = users_repo.add(body.username, role=body.role)
        return _user_to_dict(u, task_count=True)

    @app.get("/users/{user_id}")
    def get_user(user_id: int, _: User = Depends(require_admin_user)):
        try:
            u = users_repo.get(user_id, task_count=True)
        except KeyError:
            raise HTTPException(status_code=404, detail="user not found")
        if u is None:
            raise HTTPException(status_code=404, detail="user not found")
        return _user_to_dict(u, task_count=True)

    @app.patch("/users/{user_id}")
    def patch_user(user_id: int, body: UserUpdate, _: User = Depends(require_admin_user)):
        try:
            existing = users_repo.get(user_id)
            if existing is None:
                raise KeyError(f"user id={user_id} not found")
            if body.username is not None:
                users_repo.update_username(user_id, body.username)
            if body.role is not None:
                users_repo.set_role(user_id, body.role)
        except KeyError:
            raise HTTPException(status_code=404, detail="user not found")
        except LastAdminError as e:
            raise HTTPException(
                status_code=409,
                detail={"detail": "last_admin_protected", "message": str(e)},
            )
        u = users_repo.get(user_id, task_count=True)
        if u is None:
            raise HTTPException(status_code=404, detail="user not found")
        return _user_to_dict(u, task_count=True)

    @app.delete("/users/{user_id}", status_code=204)
    def delete_user(user_id: int, _: User = Depends(require_admin_user)):
        try:
            ok = users_repo.delete(user_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="user not found")
        except LastAdminError as e:
            raise HTTPException(
                status_code=409,
                detail={"detail": "last_admin_protected", "message": str(e)},
            )
        if not ok:
            raise HTTPException(status_code=404, detail="user not found")
        return Response(status_code=204)

    # ── /tasks routes ────────────────────────────────────────────────────────

    @app.get("/tasks")
    def list_tasks(user: User = Depends(require_current_user)):
        if user.role == "admin":
            tasks = task_repo.list_all()
        else:
            tasks = task_repo.list_all(owner_id=user.id)
        return [_task_to_dict(t) for t in tasks]

    @app.post("/tasks", status_code=201)
    def create_task(body: TaskCreate, user: User = Depends(require_current_user)):
        if user.role == "admin":
            owner_id = body.owner_id if body.owner_id is not None else user.id
        else:
            owner_id = user.id
        # 任务数上限：控制单账号总请求量（0=不限）
        if settings.max_tasks_per_user > 0:
            current = users_repo.count_tasks(owner_id)
            if current >= settings.max_tasks_per_user:
                raise HTTPException(
                    status_code=409,
                    detail=f"每个用户最多 {settings.max_tasks_per_user} 个任务，请先删除不需要的任务",
                )
        task = task_repo.add(
            owner_id=owner_id,
            keyword=body.keyword,
            price_min=body.price_min,
            price_max=body.price_max,
            exclude_words=body.exclude_words,
            enabled=body.enabled,
            max_age_days=body.max_age_days,
        )
        fetched = task_repo.get(task.id) if task.id is not None else task
        return _task_to_dict(fetched or task)

    @app.get("/tasks/{task_id}")
    def get_task(task_id: int, user: User = Depends(require_current_user)):
        task = task_repo.get(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="task not found")
        if user.role != "admin" and task.owner_id != user.id:
            raise HTTPException(status_code=404, detail="task not found")
        return _task_to_dict(task)

    @app.patch("/tasks/{task_id}")
    def patch_task(task_id: int, body: TaskUpdate, user: User = Depends(require_current_user)):
        existing = task_repo.get(task_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="task not found")
        if user.role != "admin" and existing.owner_id != user.id:
            raise HTTPException(status_code=404, detail="task not found")
        updates = body.model_dump(exclude_unset=True)
        if user.role != "admin":
            updates.pop("owner_id", None)
        try:
            updated = task_repo.update(task_id, **updates)
        except KeyError:
            raise HTTPException(status_code=404, detail="task not found")
        return _task_to_dict(updated)

    @app.delete("/tasks/{task_id}", status_code=204)
    def delete_task(task_id: int, user: User = Depends(require_current_user)):
        existing = task_repo.get(task_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="task not found")
        if user.role != "admin" and existing.owner_id != user.id:
            raise HTTPException(status_code=404, detail="task not found")
        ok = task_repo.delete(task_id)
        if not ok:
            raise HTTPException(status_code=404, detail="task not found")
        return Response(status_code=204)

    # ── /matches ────────────────────────────────────────────────────────────

    @app.get("/matches")
    def list_matches(
        since: int = 0,
        limit: int = 100,
        owner_id: int | None = None,
        user: User = Depends(require_current_user),
    ):
        if since < 0:
            since = 0
        if limit < 1:
            limit = 1
        if limit > 200:
            limit = 200
        if user.role == "admin":
            owner_param = owner_id
        else:
            owner_param = user.id
        return [_match_to_event(m) for m in match_repo.list(since=since, limit=limit, owner_id=owner_param)]

    @app.delete("/matches")
    def clear_matches(
        owner_id: int | None = None,
        user: User = Depends(require_current_user),
    ):
        if user.role == "admin":
            target = owner_id
        else:
            target = user.id
        count = match_repo.clear(owner_id=target)
        return {"deleted": count}

    # ── WebSocket ────────────────────────────────────────────────────────────

    @app.websocket("/ws")
    async def ws_endpoint(
        ws: WebSocket,
        user: User | None = Depends(require_ws_user),
    ):
        if user is None:
            await ws.accept()
            await ws.close(code=4001, reason="unauthorized")
            return

        last_event_id = 0
        raw = ws.query_params.get("last_event_id")
        if raw:
            try:
                last_event_id = int(raw)
            except ValueError:
                last_event_id = 0

        await ws.accept()
        hello = {
            "type": "hello",
            "user": {"id": user.id, "username": user.username, "role": user.role},
            "ts": int(time.time()),
        }
        await ws.send_json(hello)

        if last_event_id > 0 and match_repo is not None:
            owner_param = user.id if user.role == "user" else None
            for m in match_repo.list(since=last_event_id, owner_id=owner_param):
                await ws.send_json(_match_to_event(m))

        filter_owner = user.id if user.role == "user" else None
        push_hub._clients[ws] = {"user": user, "filter_owner": filter_owner}
        try:
            while True:
                await ws.receive_text()
        except Exception:
            push_hub.disconnect(ws)

    return app
