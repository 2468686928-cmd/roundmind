#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Deploy AI 本地客户端（deploy.com）

用法：双击 启动.bat，或在终端执行
    python deploy_app.py
然后浏览器打开 http://127.0.0.1:8765

特点：
  * 只需要填 API 密钥（Secret Key），模型固定为 deepseek-ai/deepseek-v4.1-flash-1017
  * 推理强度可选：none / low / high / max，还能限制思考 token 上限
  * 启动时自动探测 6 条线路，挑一条能用的，失败时直接告诉你错在哪
  * 纯标准库，不用 pip install 任何东西
  * 浏览器 -> 本机 127.0.0.1 -> api.deploy.com，不存在跨域问题，密钥也不出本机
"""

import json
import os
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

APP_NAME = "Deploy AI 本地客户端"
DEFAULT_MODEL = "deepseek-ai/deepseek-v4.1-flash-1017"
DEFAULT_PORT = 8765

# (显示名, Base URL)
ROUTES = [
    ("直连（就近）", "https://api.deploy.com/api/v1"),
    ("CDN（境外推荐）", "https://api-cdn.deploy.com/api/v1"),
    ("旧金山 SF1", "https://api-sf1.deploy.com/api/v1"),
    ("弗吉尼亚 VA1", "https://api-va1.deploy.com/api/v1"),
    ("旧金山 SF1-CDN", "https://api-sf1-cdn.deploy.com/api/v1"),
    ("弗吉尼亚 VA1-CDN", "https://api-va1-cdn.deploy.com/api/v1"),
]

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")

# 只允许往这几台主机发请求（前端传来的 baseUrl 必须先过这一关）
ALLOWED_HOSTS = {urlsplit(url).hostname for _name, url in ROUTES}

INSECURE = "--insecure" in sys.argv


# --------------------------------------------------------------------------
# 配置读写
# --------------------------------------------------------------------------
def load_config():
    cfg = {
        "apiKey": "",
        "baseUrl": ROUTES[1][1],
        "routeName": ROUTES[1][0],
        "remember": True,
        "reasoningEffort": "high",
        "maxThinkingTokens": "",
        "maxCompletionTokens": "",
        "temperature": 1.0,
        "systemPrompt": "",
        "permission": "read-only",
        "workdir": "",
    }
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            saved = json.load(f)
        if isinstance(saved, dict):
            cfg.update({k: v for k, v in saved.items() if k in cfg})
    except Exception:
        pass
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def ssl_context():
    if INSECURE:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    return ssl.create_default_context()


# --------------------------------------------------------------------------
# 错误码翻译：这是"帮你处理"的核心
# --------------------------------------------------------------------------
def advice_for(status, body):
    text = (body or "")[:600]
    low = text.lower()
    if status == 0:
        return ("网络层就失败了，没拿到任何 HTTP 响应（%s）。换 CDN 线路，"
                "或先关掉系统代理/VPN 再试。" % (text[:160] or "未知错误"))
    if status == 401 or "invalid or expired token" in low:
        return (
            "401 密钥无效。最常见的原因：你用的是控制台里的 Access Key ID，"
            "而接口要的是 Secret Key（只在点 Create API Key 的那一刻显示一次）。"
            "请回 portal.deploy.com 重新创建一次密钥，把弹出框里那串立即复制下来。"
        )
    if status == 405:
        return (
            "405 组织被暂停。Deploy 用 405 表示「余额不足 / 组织未开通计费」，"
            "不是接口写错。去 portal.deploy.com 充值，或发邮件 support@deploy.com 查组织状态。"
        )
    if status == 403:
        return "403 密钥有效但这个组织/模型没有权限。检查 portal.deploy.com 的 API Keys 与模型授权。"
    if status == 404:
        return (
            "404 路径不对。Base URL 必须是 https://api.deploy.com/api/v1 这种形式，"
            "不要写成 https://deploy.com 或 https://portal.deploy.com，也不要重复 /v1。"
        )
    if status == 400:
        return (
            "400 请求体不合法。模型名必须是带命名空间的完整 ID："
            "deepseek-ai/deepseek-v4.1-flash-1017。"
        )
    if status == 429:
        return "429 触发限流。Deploy 默认 5 请求/秒，等一两秒再发。"
    if status >= 500:
        return "上游服务端错误（%d），稍后重试或换 CDN 线路。" % status
    return "上游返回 %d：%s" % (status, text[:200] or "（空响应）")


# --------------------------------------------------------------------------
# HTTP 小工具
# --------------------------------------------------------------------------
def build_request(url, api_key=None, payload=None, timeout=60, accept_sse=False):
    data = None
    headers = {"User-Agent": "DeployLocalClient/1.0"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    if accept_sse:
        headers["Accept"] = "text/event-stream"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    return req, timeout


def raw_call(url, api_key=None, payload=None, timeout=60, accept_sse=False):
    """返回 (status, body_bytes, elapsed_ms)。不抛异常。"""
    req, timeout = build_request(url, api_key, payload, timeout, accept_sse)
    t0 = time.time()
    try:
        resp = urllib.request.urlopen(req, timeout=timeout, context=ssl_context())
        body = resp.read()
        return resp.status, body, int((time.time() - t0) * 1000)
    except urllib.error.HTTPError as e:
        try:
            body = e.read()
        except Exception:
            body = b""
        return e.code, body, int((time.time() - t0) * 1000)
    except Exception as e:
        return 0, str(e).encode("utf-8", "replace"), int((time.time() - t0) * 1000)


def probe_route(base_url, api_key):
    """返回 dict：可达性 + 鉴权 + 余额 的分步结果。"""
    result = {"name": "", "url": base_url, "reach": False, "authOk": False,
              "status": 0, "ms": 0, "advice": "", "models": []}

    st, body, ms = raw_call(base_url + "/models", None, None, timeout=12)
    result["ms"] = ms
    result["status"] = st
    if st == 0:
        result["advice"] = ("连不上（%s）。可能是网络不通，或把这台机器的代理关掉再试。"
                            % (body.decode("utf-8", "replace")[:120] or "无响应"))
        return result
    # 只要拿到了 HTTP 响应就算这条线路通。/models 是不是 200 不重要——
    # 它挂不挂，交给下面带密钥的那次真实调用给出权威结论。
    result["reach"] = True
    try:
        result["models"] = [m.get("id") for m in json.loads(body.decode("utf-8")).get("data", [])]
    except Exception:
        pass

    if not api_key:
        result["advice"] = "线路可达，但还没填密钥。"
        return result

    payload = {
        "model": DEFAULT_MODEL,
        "messages": [{"role": "user", "content": "hi"}],
        "max_completion_tokens": 16,
        "reasoning_effort": "none",
        "stream": False,
    }
    st2, body2, ms2 = raw_call(base_url + "/chat/completions", api_key, payload, timeout=60)
    result["ms"] = ms2
    result["status"] = st2
    if st2 == 200:
        result["authOk"] = True
        result["advice"] = "可用（密钥有效、余额正常，%d ms）" % ms2
    else:
        result["advice"] = advice_for(st2, body2.decode("utf-8", "replace"))
    return result


# --------------------------------------------------------------------------
# 干活模式：工具定义 + 执行 + 权限
# --------------------------------------------------------------------------
MAX_TOOL_CHARS = 8000

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "列出某个目录下的文件和子目录（含大小、修改时间）。",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "目录的绝对路径"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "读取一个文本文件的内容。大文件会被截断。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件绝对路径"},
                    "max_chars": {"type": "integer", "description": "最多读多少字符，默认 6000"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "把内容写进文件（覆盖或新建）。父目录会自动创建。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件绝对路径"},
                    "content": {"type": "string", "description": "要写入的完整内容"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "在 PowerShell 里执行一条命令，返回退出码和输出。用于查系统信息、跑脚本、编译、分析文件等。",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "要执行的 PowerShell 命令"},
                    "timeout_sec": {"type": "integer", "description": "超时秒数，默认 60，最大 300"},
                },
                "required": ["command"],
            },
        },
    },
]

READ_TOOLS = ("list_dir", "read_file")


def _inside(root, path):
    """path 是否位于 root 目录之内。"""
    try:
        root_abs = os.path.abspath(root).lower()
        path_abs = os.path.abspath(path).lower()
        return os.path.commonpath([root_abs, path_abs]) == root_abs
    except Exception:
        return False


def exec_tool(name, args, workdir, permission):
    """执行一次工具调用，返回 dict(ok, output)。权限不够就直接拒绝，不执行。"""
    if not isinstance(args, dict):
        return {"ok": False, "output": "参数不是合法的 JSON 对象"}

    # ---- 权限闸门 ----
    if permission == "read-only" and name not in READ_TOOLS:
        return {"ok": False,
                "output": "现在是「仅可查看」权限，不能用 %s。需要的话让用户在左侧切到更高权限。" % name}

    try:
        if name == "list_dir":
            path = str(args.get("path") or workdir)
            if not os.path.isdir(path):
                return {"ok": False, "output": "不是目录或不存在：%s" % path}
            rows = []
            for e in sorted(os.listdir(path))[:200]:
                full = os.path.join(path, e)
                try:
                    if os.path.isdir(full):
                        rows.append("DIR  %s" % e)
                    else:
                        rows.append("FILE %s  %d bytes  %s" % (
                            e, os.path.getsize(full),
                            time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(full)))))
                except Exception:
                    rows.append("?    %s" % e)
            return {"ok": True, "output": "\n".join(rows) if rows else "（空目录）"}

        if name == "read_file":
            path = str(args.get("path") or "")
            try:
                n = int(args.get("max_chars") or 6000)
            except Exception:
                n = 6000
            n = max(200, min(n, 20000))
            if not os.path.isfile(path):
                return {"ok": False, "output": "文件不存在：%s" % path}
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                data = f.read(n + 1)
            cut = len(data) > n
            return {"ok": True, "output": data[:n] + ("\n…（已截断）" if cut else "")}

        if name == "write_file":
            path = str(args.get("path") or "")
            content = args.get("content")
            if content is None:
                return {"ok": False, "output": "缺少 content 参数"}
            if permission == "workspace" and not _inside(workdir, path):
                return {"ok": False,
                        "output": "「工作区内修改」只能写进 %s。%s 在范围外，已拒绝。" % (workdir, path)}
            d = os.path.dirname(os.path.abspath(path))
            if d and not os.path.isdir(d):
                os.makedirs(d, exist_ok=True)
            text = str(content)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
            return {"ok": True, "output": "已写入 %s（%d 字符）" % (path, len(text))}

        if name == "run_command":
            cmd = str(args.get("command") or "").strip()
            if not cmd:
                return {"ok": False, "output": "命令为空"}
            try:
                t = int(args.get("timeout_sec") or 60)
            except Exception:
                t = 60
            t = max(5, min(t, 300))
            prefix = ("[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false);"
                      "$OutputEncoding=[System.Text.UTF8Encoding]::new($false);")
            cp = subprocess.run(
                ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", prefix + cmd],
                cwd=workdir if os.path.isdir(workdir) else None,
                capture_output=True, timeout=t,
                encoding="utf-8", errors="replace",
            )
            out = (cp.stdout or "")
            if (cp.stderr or "").strip():
                out += "\n[stderr]\n" + cp.stderr
            out = out.strip() or "（无输出）"
            if len(out) > MAX_TOOL_CHARS:
                out = out[:MAX_TOOL_CHARS] + "\n…（输出过长，已截断）"
            return {"ok": cp.returncode == 0, "output": "exit=%d\n%s" % (cp.returncode, out)}

        return {"ok": False, "output": "未知工具：%s" % name}
    except subprocess.TimeoutExpired:
        return {"ok": False, "output": "命令超时（超过 %s 秒）" % args.get("timeout_sec", 60)}
    except Exception as e:
        return {"ok": False, "output": "执行失败：%s" % e}


def call_model(base_url, api_key, payload):
    """调用一次 Chat Completions，返回 (json_dict, 错误说明)。"""
    st, body, _ms = raw_call(base_url + "/chat/completions", api_key, payload, timeout=300)
    txt = body.decode("utf-8", "replace")
    if st != 200:
        return None, advice_for(st, txt)
    try:
        return json.loads(txt), None
    except Exception as e:
        return None, "解析响应失败：%s（原文前 300 字：%s）" % (e, txt[:300])


# --------------------------------------------------------------------------
# 页面
# --------------------------------------------------------------------------
HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Deploy AI 本地客户端</title>
<style>
  * { box-sizing: border-box; }
  body { margin:0; font:15px/1.65 -apple-system,"Segoe UI","Microsoft YaHei",system-ui,sans-serif;
         background:#0f1115; color:#e6e8ee; height:100vh; display:flex; flex-direction:column; }
  header { padding:14px 22px; border-bottom:1px solid #232733; display:flex; align-items:center; gap:14px; flex-wrap:wrap; }
  header h1 { font-size:16px; margin:0; font-weight:600; letter-spacing:.3px; }
  .badge { font-size:12px; padding:3px 9px; border-radius:20px; background:#1b2333; color:#8ab4ff; border:1px solid #24304a; }
  .badge.ok { background:#12301f; color:#5ee19a; border-color:#1c4a30; }
  .badge.bad { background:#33161a; color:#ff8a8a; border-color:#5a2530; }
  main { flex:1; display:flex; min-height:0; }
  aside { width:340px; flex:none; border-right:1px solid #232733; overflow-y:auto; padding:18px; }
  section.chat { flex:1; display:flex; flex-direction:column; min-width:0; }
  label { display:block; font-size:12.5px; color:#9aa3b5; margin:14px 0 6px; font-weight:600; }
  input[type=text], input[type=password], textarea, select {
    width:100%; background:#151922; border:1px solid #2a3040; color:#e6e8ee;
    border-radius:8px; padding:9px 11px; font-size:13.5px; font-family:inherit; outline:none; }
  input:focus, textarea:focus, select:focus { border-color:#3d6fd8; }
  textarea { resize:vertical; min-height:64px; }
  button { cursor:pointer; border-radius:8px; border:1px solid #2a3040; background:#1a1f2b;
           color:#dbe1ee; padding:9px 14px; font-size:13.5px; font-family:inherit; }
  button:hover { background:#222939; }
  button.primary { background:#2f6feb; border-color:#2f6feb; color:#fff; font-weight:600; }
  button.primary:hover { background:#3d7bf5; }
  button.primary:disabled { background:#26303f; border-color:#26303f; color:#66708a; cursor:not-allowed; }
  .row { display:flex; gap:8px; }
  .row > * { flex:1; }
  .efforts { display:grid; grid-template-columns:1fr 1fr; gap:8px; }
  .efforts button.on { background:#1d3557; border-color:#3d6fd8; color:#cfe0ff; font-weight:600; }
  .hint { font-size:12px; color:#6d7689; margin-top:6px; line-height:1.5; }
  .probe { margin-top:12px; font-size:12.5px; }
  .probe div { padding:6px 8px; border-radius:6px; margin-bottom:5px; background:#151922; }
  .probe .ok { color:#5ee19a; }
  .probe .bad { color:#ff8a8a; }
  .probe .warn { color:#f0c268; }
  #log { flex:1; overflow-y:auto; padding:22px 26px; }
  .tabs { display:flex; gap:6px; margin-bottom:16px; }
  .tabs button { flex:1; padding:7px 0; font-size:13px; }
  .tabs button.on { background:#1d3557; border-color:#3d6fd8; color:#cfe0ff; font-weight:600; }
  .steps { margin-bottom:9px; }
  .step { background:#12161e; border:1px solid #2b3344; border-radius:9px; padding:8px 11px; margin-bottom:6px; }
  .step-t { font-size:12.5px; color:#8ab4ff; word-break:break-all; }
  .step-o { margin:6px 0 0; font-size:12px; color:#8d97ab; white-space:pre-wrap; word-break:break-word;
            max-height:170px; overflow:auto; font-family:ui-monospace,Consolas,monospace; }
  .step.bad .step-t { color:#ff8a8a; }
  .warnbox { font-size:11.5px; color:#f0c268; background:#2a2313; border:1px solid #4a3c1c;
             border-radius:7px; padding:7px 9px; margin-top:8px; line-height:1.5; }
  .msg { max-width:820px; margin:0 auto 18px; }
  .msg .who { font-size:12px; color:#6d7689; margin-bottom:5px; }
  .bubble { padding:12px 15px; border-radius:12px; white-space:pre-wrap; word-break:break-word; }
  .user .bubble { background:#1c2b45; }
  .ai .bubble { background:#161b24; border:1px solid #232a38; }
  details.think { margin-bottom:9px; background:#12161e; border:1px dashed #2b3344; border-radius:10px; padding:8px 12px; }
  details.think summary { cursor:pointer; color:#8b96ab; font-size:12.5px; outline:none; }
  details.think pre { margin:8px 0 0; white-space:pre-wrap; word-break:break-word;
                      color:#8d97ab; font-size:12.5px; font-family:inherit; }
  footer { border-top:1px solid #232733; padding:12px 22px 16px; }
  .composer { max-width:820px; margin:0 auto; display:flex; gap:10px; align-items:flex-end; }
  .composer textarea { min-height:52px; max-height:180px; }
  .meta { max-width:820px; margin:8px auto 0; font-size:11.5px; color:#5d6678; display:flex; gap:14px; }
  .err { color:#ff8a8a; }
</style>
</head>
<body>
<header>
  <h1>Deploy AI 本地客户端</h1>
  <span class="badge">DeepSeek-V4.1-Flash-1017</span>
  <span id="state" class="badge bad">未连接</span>
</header>

<main>
  <aside>
    <div class="tabs">
      <button id="modeChat" class="on">聊天</button>
      <button id="modeAgent">干活</button>
    </div>

    <label>API 密钥（Secret Key）</label>
    <input id="key" type="password" placeholder="粘贴 portal.deploy.com 里的 Secret Key" autocomplete="off">
    <div class="hint">只保存在这台机器上，直接发给 api.deploy.com，不经过任何第三方。</div>

    <label>线路</label>
    <select id="route"></select>
    <div class="hint">国内直连美国节点不稳时，用 CDN 那条。</div>

    <label>推理强度</label>
    <div class="efforts" id="efforts">
      <button data-v="none">无（最快）</button>
      <button data-v="low">低</button>
      <button data-v="high">高（默认）</button>
      <button data-v="max">最大</button>
    </div>
    <div class="hint">DeepSeek 这档只支持 none / low / high / max，默认 high。思考过程也按输出计费。</div>

    <label>思考 token 上限（可选）</label>
    <input id="maxThink" type="text" placeholder="留空 = 不限制，例如 2000">

    <label>温度（0–2）</label>
    <input id="temp" type="text" value="1.0">

    <label>系统提示（可选）</label>
    <textarea id="sys" placeholder="比如：你是一名 CS2 教练，只根据我给的数据给建议。"></textarea>

    <div id="agentBox" style="display:none">
      <label>权限模式</label>
      <select id="perm">
        <option value="read-only">仅可查看 — 只能读文件和列目录</option>
        <option value="workspace">工作区内修改 — 能写文件、能跑命令</option>
        <option value="full">完全权限 — 任意目录、任意命令</option>
      </select>
      <div class="hint" id="permHint"></div>

      <label>工作目录</label>
      <input id="workdir" type="text" placeholder="C:\csdemo分析">
      <div class="hint">命令在这个目录下执行；「工作区内修改」也只允许往这里写文件。</div>

      <div class="warnbox">干活模式下它会真的动你的文件、真的执行命令。<br>它会先做、后汇报，不会逐条问你。<br>不确定时先用「仅可查看」，看清楚它想干什么再放宽。</div>
    </div>

    <label>输出 token 上限（可选）</label>
    <input id="maxComp" type="text" placeholder="留空 = 不限制">

    <div class="row" style="margin-top:18px">
      <button class="primary" id="probeBtn" style="flex:2">检测并开始</button>
      <button id="clearBtn">清空</button>
    </div>

    <div class="probe" id="probe"></div>
  </aside>

  <section class="chat">
    <div id="log"></div>
    <footer>
      <div class="composer">
        <textarea id="input" placeholder="输入内容，Enter 发送，Shift+Enter 换行"></textarea>
        <button id="stopBtn" style="display:none">停止</button>
        <button class="primary" id="sendBtn" disabled>发送</button>
      </div>
      <div class="meta"><span id="usage"></span></div>
    </footer>
  </section>
</main>

<script>
const $ = (id) => document.getElementById(id);
let cfg = {};
let busy = false;
let effort = "high";
let history = [];
let mode = "chat";
let ctrl = null;

function setBusy(on) {
  busy = on;
  $("sendBtn").disabled = on;
  $("stopBtn").style.display = on ? "" : "none";
  if (!on) $("input").focus();
}

function stopRun() {
  if (ctrl) { try { ctrl.abort(); } catch (e) {} }
}

const ROUTES = [
  ["直连（就近）", "https://api.deploy.com/api/v1"],
  ["CDN（境外推荐）", "https://api-cdn.deploy.com/api/v1"],
  ["旧金山 SF1", "https://api-sf1.deploy.com/api/v1"],
  ["弗吉尼亚 VA1", "https://api-va1.deploy.com/api/v1"],
  ["旧金山 SF1-CDN", "https://api-sf1-cdn.deploy.com/api/v1"],
  ["弗吉尼亚 VA1-CDN", "https://api-va1-cdn.deploy.com/api/v1"]
];

function setState(ok, text) {
  const el = $("state");
  el.className = "badge " + (ok ? "ok" : "bad");
  el.textContent = text;
}

function renderEfforts() {
  for (const b of $("efforts").children) {
    b.classList.toggle("on", b.dataset.v === effort);
  }
}

async function boot() {
  cfg = await (await fetch("/api/config")).json();
  $("key").value = cfg.apiKey || "";
  effort = cfg.reasoningEffort || "high";
  $("maxThink").value = cfg.maxThinkingTokens || "";
  $("maxComp").value = cfg.maxCompletionTokens || "";
  $("temp").value = (cfg.temperature ?? 1.0);
  $("sys").value = cfg.systemPrompt || "";
  $("perm").value = cfg.permission || "read-only";
  $("workdir").value = cfg.workdir || "C:\\csdemo分析";
  updatePermHint();

  const sel = $("route");
  sel.innerHTML = "";
  for (const [name, url] of ROUTES) {
    const o = document.createElement("option");
    o.value = url; o.textContent = name + "  " + url.replace("https://", "");
    sel.appendChild(o);
  }
  sel.value = cfg.baseUrl || ROUTES[1][1];
  renderEfforts();
  if (cfg.apiKey) { setState(false, "未检测"); }
}

function collect() {
  return {
    apiKey: $("key").value.trim(),
    baseUrl: $("route").value,
    model: "deepseek-ai/deepseek-v4.1-flash-1017",
    reasoningEffort: effort,
    maxThinkingTokens: $("maxThink").value.trim(),
    temperature: $("temp").value.trim(),
    maxCompletionTokens: $("maxComp").value.trim(),
    systemPrompt: $("sys").value.trim(),
    permission: $("perm").value,
    workdir: $("workdir").value.trim(),
    remember: true
  };
}

async function saveCfg() {
  await fetch("/api/config", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(collect()) });
}

async function probe() {
  const c = collect();
  if (!c.apiKey) { alert("先填 API 密钥"); return; }
  saveCfg();
  $("probeBtn").disabled = true;
  $("probeBtn").textContent = "检测中…";
  $("probe").innerHTML = "";
  setState(false, "检测中…");
  try {
    const res = await fetch("/api/probe", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(c) });
    const j = await res.json();
    const box = $("probe");
    let best = null;
    for (const r of j.results) {
      const d = document.createElement("div");
      if (r.authOk) { d.className = "ok"; }
      else if (r.reach) { d.className = "warn"; }
      else { d.className = "bad"; }
      const mark = r.authOk ? "✅" : (r.reach ? "⚠️" : "❌");
      d.textContent = mark + " " + r.name + " — " + r.advice;
      box.appendChild(d);
      if (r.authOk && !best) best = r;
    }
    if (best) {
      $("route").value = best.url;
      saveCfg();
      setState(true, "已连接");
      $("sendBtn").disabled = false;
      $("input").focus();
    } else {
      setState(false, "不可用");
      $("sendBtn").disabled = true;
    }
  } catch (e) {
    setState(false, "检测失败");
    $("probe").innerHTML = '<div class="bad">' + e + "</div>";
  } finally {
    $("probeBtn").disabled = false;
    $("probeBtn").textContent = "检测并开始";
  }
}

function addMsg(role, text) {
  const wrap = document.createElement("div");
  wrap.className = "msg " + (role === "user" ? "user" : "ai");
  const who = document.createElement("div");
  who.className = "who";
  who.textContent = role === "user" ? "你" : "Deploy";
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.textContent = text || "";
  wrap.appendChild(who);
  wrap.appendChild(bubble);
  $("log").appendChild(wrap);
  $("log").scrollTop = $("log").scrollHeight;
  return { wrap, bubble };
}

async function send() {
  if (busy) return;
  if (mode === "agent") return sendAgent();
  const text = $("input").value.trim();
  if (!text) return;
  const c = collect();
  if (!c.apiKey) { alert("先填 API 密钥并点「检测并开始」"); return; }

  setBusy(true);
  ctrl = new AbortController();
  $("input").value = "";
  addMsg("user", text);
  history.push({ role: "user", content: text });

  const { wrap, bubble } = addMsg("assistant", "");
  let thinkBox = null, thinkPre = null;
  let answer = "", reasoning = "";
  const usage = document.createElement("div");
  usage.className = "meta";

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...c, stream: true, messages: history }),
      signal: ctrl ? ctrl.signal : undefined
    });

    const ct = res.headers.get("Content-Type") || "";
    if (ct.indexOf("application/json") >= 0) {
      const j = await res.json();
      bubble.className = "bubble err";
      bubble.textContent = (j.error || "调用失败") + (j.advice ? "\n\n" + j.advice : "");
      setBusy(false); ctrl = null;
      return;    }

    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, idx).trim();
        buf = buf.slice(idx + 1);
        if (!line.startsWith("data:")) continue;
        const data = line.slice(5).trim();
        if (data === "[DONE]") continue;
        let j;
        try { j = JSON.parse(data); } catch (e) { continue; }

        if (j.usage) {
          $("usage").textContent = "输入 " + j.usage.prompt_tokens + " · 输出 " + j.usage.completion_tokens +
            " · 思考 " + ((j.usage.completion_tokens_details || {}).reasoning_tokens || 0) + " tokens";
        }
        const ch = (j.choices && j.choices[0]) || null;
        if (!ch) continue;
        const d = ch.delta || {};
        if (d.reasoning_content) {
          if (!thinkBox) {
            thinkBox = document.createElement("details");
            thinkBox.className = "think";
            thinkBox.open = true;
            const sm = document.createElement("summary");
            sm.textContent = "思考过程";
            thinkPre = document.createElement("pre");
            thinkBox.appendChild(sm);
            thinkBox.appendChild(thinkPre);
            wrap.insertBefore(thinkBox, bubble);
          }
          reasoning += d.reasoning_content;
          thinkPre.textContent = reasoning;
        }
        if (d.content) {
          if (thinkBox && thinkBox.open) { thinkBox.open = false; thinkBox.querySelector("summary").textContent = "思考过程（点击展开）"; }
          answer += d.content;
          bubble.textContent = answer;
        }
        $("log").scrollTop = $("log").scrollHeight;
      }
    }
    if (answer) history.push({ role: "assistant", content: answer });
    else if (!reasoning) bubble.textContent = "（空响应，检查推理强度或输出上限）";
  } catch (e) {
    if (e && e.name === "AbortError") {
      bubble.textContent = answer ? (answer + "\n\n（已停止）") : "（已停止）";
    } else {
      bubble.className = "bubble err";
      bubble.textContent = "请求异常：" + e;
    }
  } finally {
    setBusy(false);
    ctrl = null;
  }
}

function updatePermHint() {
  const m = {
    "read-only": "只能读文件、列目录，不会修改任何东西。",
    "workspace": "能写文件（仅限工作目录内）和运行命令。注意：命令只固定了起始目录，不是真正的沙箱。",
    "full": "不设限——任何目录读写、任何命令。只在信任它接下来要做的事时用。"
  };
  $("permHint").textContent = m[$("perm").value] || "";
}

function switchMode(m) {
  mode = m;
  $("modeChat").classList.toggle("on", m === "chat");
  $("modeAgent").classList.toggle("on", m === "agent");
  $("agentBox").style.display = (m === "agent") ? "" : "none";
  $("input").placeholder = (m === "agent")
    ? "交给它一件事，比如：把工作目录里的 .md 全看一遍并汇总"
    : "输入内容，Enter 发送，Shift+Enter 换行";
  saveCfg();
}

function agentStep(steps, name, argsText) {
  const d = document.createElement("div");
  d.className = "step";
  const t = document.createElement("div");
  t.className = "step-t";
  t.textContent = "🔧 " + name + "  " + argsText;
  const pre = document.createElement("pre");
  pre.className = "step-o";
  pre.textContent = "执行中…";
  d.appendChild(t);
  d.appendChild(pre);
  steps.appendChild(d);
  $("log").scrollTop = $("log").scrollHeight;
  return d;
}

async function sendAgent() {
  if (busy) return;
  const text = $("input").value.trim();
  if (!text) return;
  const c = collect();
  if (!c.apiKey) { alert("先填 API 密钥并点「检测并开始」"); return; }

  setBusy(true);
  ctrl = new AbortController();
  $("input").value = "";
  addMsg("user", text);
  history.push({ role: "user", content: text });

  const { wrap, bubble } = addMsg("assistant", "");
  const steps = document.createElement("div");
  steps.className = "steps";
  wrap.insertBefore(steps, bubble);

  let answer = "", reasoning = "", thinkBox = null, thinkPre = null;

  try {
    const res = await fetch("/api/agent", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...c,
        permission: $("perm").value,
        workdir: $("workdir").value.trim(),
        messages: history
      }),
      signal: ctrl ? ctrl.signal : undefined
    });

    const ct = res.headers.get("Content-Type") || "";
    if (ct.indexOf("application/json") >= 0) {
      const j = await res.json();
      bubble.className = "bubble err";
      bubble.textContent = (j.error || "调用失败") + (j.advice ? "\n\n" + j.advice : "");
      return;
    }

    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        for (const line of chunk.split("\n")) {
          if (!line.startsWith("data:")) continue;
          let j;
          try { j = JSON.parse(line.slice(5).trim()); } catch (e) { continue; }

          if (j.type === "tool") {
            agentStep(steps, j.name, JSON.stringify(j.args || {}).slice(0, 300));
          } else if (j.type === "tool_result") {
            const d = steps.lastElementChild;
            if (d) {
              d.classList.toggle("bad", !j.ok);
              const o = d.querySelector(".step-o");
              if (o) o.textContent = j.text || "（无输出）";
            }
          } else if (j.type === "reason") {
            if (!thinkBox) {
              thinkBox = document.createElement("details");
              thinkBox.className = "think";
              const sm = document.createElement("summary");
              sm.textContent = "思考过程";
              thinkPre = document.createElement("pre");
              thinkBox.appendChild(sm);
              thinkBox.appendChild(thinkPre);
              wrap.insertBefore(thinkBox, steps);
            }
            reasoning += j.text;
            thinkPre.textContent = reasoning;
          } else if (j.type === "text") {
            answer += j.text;
            bubble.textContent = answer;
          } else if (j.type === "final") {
            if (j.text) answer = j.text;
            bubble.textContent = answer;
            if (j.usage) {
              $("usage").textContent = "输入 " + j.usage.prompt_tokens + " · 输出 " +
                j.usage.completion_tokens + " · 思考 " + (j.usage.reasoning_tokens || 0) + " tokens";
            }
            if (thinkBox) {
              thinkBox.open = false;
              thinkBox.querySelector("summary").textContent = "思考过程（点击展开）";
            }
          } else if (j.type === "error") {
            bubble.className = "bubble err";
            bubble.textContent = j.text || "出错了";
          }
          $("log").scrollTop = $("log").scrollHeight;
        }
      }
    }
    if (answer) history.push({ role: "assistant", content: answer });
  } catch (e) {
    if (e && e.name === "AbortError") {
      bubble.textContent = answer ? (answer + "\n\n（已停止）") : "（已停止）";
    } else {
      bubble.className = "bubble err";
      bubble.textContent = "请求异常：" + e;
    }
  } finally {
    setBusy(false);
    ctrl = null;
  }
}

$("probeBtn").addEventListener("click", probe);
$("sendBtn").addEventListener("click", send);
$("clearBtn").addEventListener("click", () => {
  history = [];
  $("log").innerHTML = "";
  $("usage").textContent = "";
});
$("efforts").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  effort = b.dataset.v;
  renderEfforts();
  saveCfg();
});
$("input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
});
$("stopBtn").addEventListener("click", stopRun);
$("modeChat").addEventListener("click", () => switchMode("chat"));
$("modeAgent").addEventListener("click", () => switchMode("agent"));
$("perm").addEventListener("change", () => { updatePermHint(); saveCfg(); });
boot();
</script>
</body>
</html>
"""


# --------------------------------------------------------------------------
# 服务端
# --------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "DeployLocal/1.0"

    def log_message(self, fmt, *args):
        pass  # 安静一点

    def _host_ok(self):
        """只接受本机访问。这是防 DNS rebinding 的关键：
        别人把自家域名解析到 127.0.0.1 时，浏览器发来的 Host 头是他们自己的域名，
        在这里被挡掉，对方就拿不到已保存的密钥。"""
        host = (self.headers.get("Host") or "").strip().lower()
        name = host.split(":")[0]
        return name in ("127.0.0.1", "localhost")

    # ---------- 基础输出 ----------
    def send_text(self, code, text, ctype="text/html; charset=utf-8"):
        raw = text.encode("utf-8", "replace") if isinstance(text, str) else text
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(raw)
        except Exception:
            pass

    def send_json(self, obj, code=200):
        self.send_text(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def read_json(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    # ---------- 路由 ----------
    def do_GET(self):
        if not self._host_ok():
            self.send_text(403, "forbidden", "text/plain; charset=utf-8")
            return
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            self.send_text(200, HTML)
        elif path == "/api/config":
            self.send_json(load_config())
        else:
            self.send_text(404, "not found", "text/plain; charset=utf-8")

    def do_POST(self):
        if not self._host_ok():
            self.send_text(403, "forbidden", "text/plain; charset=utf-8")
            return
        path = self.path.split("?")[0]
        if path == "/api/config":
            data = self.read_json()
            cfg = load_config()
            for k in ("apiKey", "baseUrl", "reasoningEffort", "maxThinkingTokens",
                      "temperature", "systemPrompt", "maxCompletionTokens",
                      "permission", "workdir"):
                if k in data:
                    cfg[k] = data[k]
            cfg["remember"] = True
            ok = save_config(cfg)
            self.send_json({"ok": ok})
        elif path == "/api/probe":
            self.handle_probe()
        elif path == "/api/chat":
            self.handle_chat()
        elif path == "/api/agent":
            self.handle_agent()
        else:
            self.send_text(404, "not found", "text/plain; charset=utf-8")

    # ---------- 探测 ----------
    def handle_probe(self):
        data = self.read_json()
        api_key = (data.get("apiKey") or "").strip()
        preferred = data.get("baseUrl") or ""

        ordered = list(ROUTES)
        if preferred:
            ordered.sort(key=lambda r: 0 if r[1] == preferred else 1)

        results = []
        for name, url in ordered:
            r = probe_route(url, api_key)
            r["name"] = name
            results.append(r)
            if r["authOk"]:
                break  # 找到一条能用的就停
            # 线路已经通了、而且上游给了明确答复（密钥/余额/限流问题），
            # 换线路不会有不同结果，别把同一个错误重复试 6 遍。
            if r["reach"] and r["status"] in (400, 401, 403, 405, 429):
                break

        self.send_json({"results": results})

    # ---------- 对话 ----------
    def handle_chat(self):
        data = self.read_json()
        api_key = (data.get("apiKey") or "").strip()

        # 白名单：baseUrl 来自前端，必须限定在 Deploy 自己的几个域名内，
        # 否则任何能访问本机端口的页面都能让程序带着密钥去请求任意主机。
        candidate = (data.get("baseUrl") or ROUTES[1][1]).rstrip("/")
        parts = urlsplit(candidate)
        if parts.scheme != "https" or (parts.hostname or "").lower() not in ALLOWED_HOSTS:
            self.send_json({"error": "线路不在白名单",
                            "advice": "只能使用内置的这几条 Deploy 线路，去左侧下拉框里选。"})
            return
        base_url = candidate

        model = data.get("model") or DEFAULT_MODEL
        messages = data.get("messages") or []
        stream = bool(data.get("stream", True))

        if not api_key:
            self.send_json({"error": "没有 API 密钥", "advice": "先填 Secret Key 再点「检测并开始」。"})
            return

        system_prompt = (data.get("systemPrompt") or "").strip()
        payload_messages = []
        if system_prompt:
            payload_messages.append({"role": "system", "content": system_prompt})
        payload_messages.extend(messages)

        payload = {"model": model, "messages": payload_messages, "stream": stream}

        effort = (data.get("reasoningEffort") or "").strip()
        if effort:
            payload["reasoning_effort"] = effort

        mt = str(data.get("maxThinkingTokens") or "").strip()
        if mt.isdigit():
            payload["max_thinking_tokens"] = int(mt)

        mc = str(data.get("maxCompletionTokens") or "").strip()
        if mc.isdigit():
            payload["max_completion_tokens"] = int(mc)

        try:
            payload["temperature"] = float(data.get("temperature") or 1.0)
        except Exception:
            payload["temperature"] = 1.0

        url = base_url + "/chat/completions"

        if not stream:
            st, body, _ms = raw_call(url, api_key, payload, timeout=300)
            if st != 200:
                txt = body.decode("utf-8", "replace")
                self.send_json({"error": "上游返回 %s" % st, "advice": advice_for(st, txt), "raw": txt[:1200]})
                return
            try:
                j = json.loads(body.decode("utf-8"))
                msg = j["choices"][0]["message"]
                self.send_json({"ok": True, "content": msg.get("content") or "",
                                "reasoning": msg.get("reasoning_content") or "",
                                "usage": j.get("usage") or {}})
            except Exception as e:
                self.send_json({"error": "解析响应失败：%s" % e, "advice": body.decode("utf-8", "replace")[:800]})
            return

        # ---- 流式：先开上游，确认 200 再转发 ----
        req, timeout = build_request(url, api_key, payload, timeout=300, accept_sse=True)
        try:
            upstream = urllib.request.urlopen(req, timeout=timeout, context=ssl_context())
        except urllib.error.HTTPError as e:
            try:
                txt = e.read().decode("utf-8", "replace")
            except Exception:
                txt = ""
            self.send_json({"error": "上游返回 %s" % e.code, "advice": advice_for(e.code, txt), "raw": txt[:1200]})
            return
        except Exception as e:
            self.send_json({"error": "连接失败", "advice": "%s —— 换 CDN 线路再试。" % e})
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        try:
            for line in upstream:
                if line:
                    self.wfile.write(line)
                    self.wfile.flush()
        except Exception:
            pass
        finally:
            try:
                upstream.close()
            except Exception:
                pass


    # ---------- 干活（Agent 循环） ----------
    def handle_agent(self):
        data = self.read_json()
        api_key = (data.get("apiKey") or "").strip()

        candidate = (data.get("baseUrl") or ROUTES[1][1]).rstrip("/")
        parts = urlsplit(candidate)
        if parts.scheme != "https" or (parts.hostname or "").lower() not in ALLOWED_HOSTS:
            self.send_json({"error": "线路不在白名单", "advice": "只能使用内置的 Deploy 线路。"})
            return
        if not api_key:
            self.send_json({"error": "没有 API 密钥", "advice": "先填 Secret Key。"})
            return

        base_url = candidate
        model = data.get("model") or DEFAULT_MODEL

        permission = data.get("permission") or "read-only"
        if permission not in ("read-only", "workspace", "full"):
            permission = "read-only"

        workdir = (data.get("workdir") or "").strip()
        if not workdir:
            workdir = os.path.join(HERE)
        if not os.path.isdir(workdir):
            self.send_json({"error": "工作目录不存在", "advice": workdir})
            return

        user_system = (data.get("systemPrompt") or "").strip()
        sys_msg = (
            "你是一个能在用户的 Windows 电脑上真正干活的助手。"
            "需要查看文件、改文件、跑命令时，直接调用工具去做，不要只描述步骤。"
            "每次工具返回后判断结果是否符合预期，不符合就换方法继续尝试。"
            "可以连续做很多步，直到任务真正完成再汇报，不要做到一半就停。"
            "所有文件路径使用绝对路径。最终答复用中文，简明说明你做了什么、结果如何。"
            "绝不编造工具执行结果，只报告工具真实返回的内容。\n\n"
            "当前权限：%s\n工作目录：%s" % (permission, workdir)
        )
        if user_system:
            sys_msg += "\n\n用户补充要求：\n" + user_system

        payload_messages = [{"role": "system", "content": sys_msg}]
        payload_messages.extend(data.get("messages") or [])

        payload = {
            "model": model,
            "messages": payload_messages,
            "tools": TOOLS,
            "tool_choice": "auto",
            "stream": False,
        }
        effort = (data.get("reasoningEffort") or "").strip()
        if effort:
            payload["reasoning_effort"] = effort
        try:
            payload["temperature"] = float(data.get("temperature") or 1.0)
        except Exception:
            payload["temperature"] = 1.0
        mc = str(data.get("maxCompletionTokens") or "").strip()
        if mc.isdigit():
            payload["max_completion_tokens"] = int(mc)

        resp, err = call_model(base_url, api_key, payload)
        if err:
            self.send_json({"error": "上游调用失败", "advice": err})
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        dead = {"v": False}

        def emit(obj):
            """往浏览器推一个事件。浏览器断开时返回 False 并标记，避免继续空转。"""
            if dead["v"]:
                return False
            try:
                self.wfile.write(b"data: " + json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n\n")
                self.wfile.flush()
                return True
            except Exception:
                dead["v"] = True
                return False

        usage = {"prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0}
        # 只用来防"同一条调用反复失败还硬转"的空转，不限制步数
        same_fail = {"sig": None, "n": 0}

        while True:
            if dead["v"]:
                return
            try:
                msg = resp["choices"][0]["message"] or {}
            except Exception:
                emit({"type": "error", "text": "上游响应结构异常：%s" % str(resp)[:300]})
                return

            u = resp.get("usage") or {}
            usage["prompt_tokens"] += u.get("prompt_tokens") or 0
            usage["completion_tokens"] += u.get("completion_tokens") or 0
            usage["reasoning_tokens"] += ((u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)

            if msg.get("reasoning_content"):
                emit({"type": "reason", "text": msg["reasoning_content"]})
            if msg.get("content"):
                emit({"type": "text", "text": msg["content"]})

            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                emit({"type": "final", "text": msg.get("content") or "", "usage": usage})
                return

            # 把 assistant 的工具调用消息按 OpenAI 格式回填（丢掉 reasoning_content 等多余字段）
            assistant_msg = {"role": "assistant", "content": msg.get("content") or ""}
            assistant_msg["tool_calls"] = [
                {
                    "id": tc.get("id") or "",
                    "type": "function",
                    "function": {
                        "name": (tc.get("function") or {}).get("name") or "",
                        "arguments": (tc.get("function") or {}).get("arguments") or "{}",
                    },
                }
                for tc in tool_calls
            ]
            payload_messages.append(assistant_msg)

            for tc in tool_calls:
                fn = tc.get("function") or {}
                name = fn.get("name") or "?"
                raw_args = fn.get("arguments") or "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
                except Exception:
                    args = {}
                    emit({"type": "tool", "name": name, "args": str(raw_args)[:300], "bad": True})
                else:
                    emit({"type": "tool", "name": name, "args": args})

                res = exec_tool(name, args, workdir, permission)
                if not emit({"type": "tool_result", "name": name, "ok": bool(res.get("ok")),
                             "text": str(res.get("output") or "")[:4000]}):
                    return
                payload_messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id") or "",
                    "content": str(res.get("output") or "")[:MAX_TOOL_CHARS],
                })

                # 同一条调用连续失败 3 次才停，目的是防空转，不是限制步数
                sig = name + "|" + (json.dumps(args, ensure_ascii=False, sort_keys=True)
                                    if isinstance(args, dict) else str(args))
                if not res.get("ok"):
                    if same_fail["sig"] == sig:
                        same_fail["n"] += 1
                    else:
                        same_fail["sig"] = sig
                        same_fail["n"] = 1
                    if same_fail["n"] >= 3:
                        emit({"type": "error",
                              "text": "同一条 %s 连续失败 3 次，停下来避免空转。看看是不是权限不够或路径不对。"
                                      % name})
                        return
                else:
                    same_fail["sig"] = None
                    same_fail["n"] = 0

            if dead["v"]:
                return
            payload["messages"] = payload_messages
            resp, err = call_model(base_url, api_key, payload)
            if err:
                emit({"type": "error", "text": err})
                return


def port_in_use(port):
    """Windows 上 SO_REUSEADDR 会让多个进程绑同一端口还不报错，
    所以先用一个不带该选项的裸 socket 探一下。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        return False
    except OSError:
        return True
    finally:
        try:
            s.close()
        except Exception:
            pass


def serve_loop(port):
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    return srv


def main():
    port = DEFAULT_PORT
    for i, a in enumerate(sys.argv):
        if a == "--port" and i + 1 < len(sys.argv):
            try:
                port = int(sys.argv[i + 1])
            except Exception:
                pass

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    # Windows 上 SO_REUSEADDR 会让第二个实例也能绑上同一端口、偷偷一起监听，
    # 所以必须先自己探一次，否则会出现"两个窗口都在跑、只有一个在响应"的怪事。
    if port_in_use(port):
        already = False
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/api/config" % port, timeout=2) as r:
                already = (r.status == 200 and b'"apiKey"' in r.read(2000))
        except Exception:
            already = False

        if already:
            print("%s 已经在运行了，不用重复启动。" % APP_NAME)
            print("地址：http://127.0.0.1:%d/" % port)
            try:
                webbrowser.open("http://127.0.0.1:%d/" % port)
            except Exception:
                pass
            try:
                if sys.stdin and sys.stdin.isatty():
                    input("按回车关闭这个窗口…")
            except Exception:
                pass
            return

        print("端口 %d 被别的程序占用了。换一个端口：" % port)
        print("    python deploy_app.py --port 8899")
        try:
            if sys.stdin and sys.stdin.isatty():
                input("按回车退出…")
        except Exception:
            pass
        return

    try:
        srv = serve_loop(port)
    except OSError as e:
        print("端口 %d 绑不上（%s）。换个端口：" % (port, e))
        print("    python deploy_app.py --port 8899")
        return
    url = "http://127.0.0.1:%d/" % port
    print("=" * 58)
    print("  %s 已启动" % APP_NAME)
    print("  打开：%s" % url)
    print("  关掉这个黑窗口就退出。")
    print("=" * 58)
    if "--no-browser" not in sys.argv:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已退出。")


if __name__ == "__main__":
    main()
