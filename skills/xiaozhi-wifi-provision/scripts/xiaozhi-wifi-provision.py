#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
小智 AI 风格 WiFi 配网（Xiaozhi WiFi provisioning）

设备开机后若连不上已保存的 WiFi，或手动触发时：
  1. wlan0 切换为 AP 模式，发出开放热点  Xiaozhi-<MAC后4位>（如 Xiaozhi-91EC）
  2. dnsmasq 提供 DHCP（192.168.4.10-100）+ 万能 DNS（所有域名 → 192.168.4.1）
  3. 80 端口 HTTP 配网页：列出周围 WiFi，选择并输入密码后切回 STA 连接
  4. 连上后自动关闭热点与门户；运行中掉线超过 LOST_AFTER 秒会再次进入配网模式

命令行：
  xiaozhi-wifi-provision daemon             常驻守护（systemd 调用）
  xiaozhi-wifi-provision status             查看当前状态
  xiaozhi-wifi-provision portal [秒数]       手动进入配网热点（默认 600 秒后自动恢复；0=不自动恢复）
  xiaozhi-wifi-provision restore            立即退出配网热点并恢复原 WiFi
  xiaozhi-wifi-provision list               扫描并列出周围 WiFi
"""
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NM = "/usr/bin/nmcli"
DNSMASQ = "/usr/sbin/dnsmasq"
IFACE = "wlan0"
AP_CON = "xiaozhi-setup-ap"
PORTAL_IP = "192.168.4.1"
RUN_DIR = "/run/xiaozhi-wifi"
DNSMASQ_CONF = RUN_DIR + "/dnsmasq.conf"
STATUS_FILE = RUN_DIR + "/status.json"
CONTROL_FILE = RUN_DIR + "/control"
PID_FILE = RUN_DIR + "/daemon.pid"

BOOT_WAIT = 40      # 开机后等待 NetworkManager 连上已知 WiFi 的秒数
LOST_AFTER = 30     # 运行中 wlan0 掉线持续多久进入配网模式
PORTAL_HTTP_PORT = 80
SCAN_REFRESH_SECS = 25


def get_ap_ssid():
    # 优先读 NetworkManager 配网 AP 配置里写死的 SSID（稳定，不随 wlan0 MAC 变化）
    try:
        with open("/etc/NetworkManager/system-connections/%s.nmconnection" % AP_CON,
                  "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("ssid="):
                    s = line.split("=", 1)[1].strip()
                    if s:
                        return s
    except Exception:
        pass
    try:
        with open("/sys/class/net/%s/address" % IFACE, "r") as f:
            mac = f.read().strip()
        suffix = re.sub(r"[^0-9A-Fa-f]", "", mac)[-4:].upper() or "0000"
    except Exception:
        suffix = "0000"
    return "Xiaozhi-" + suffix


AP_SSID = get_ap_ssid()


def log(msg):
    sys.stdout.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    sys.stdout.flush()


def run(cmd, timeout=30):
    """执行命令，返回 (rc, 合并输出)。超时 rc=124。"""
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except Exception as e:
        return 125, "%s: %s" % (type(e).__name__, e)


def split_nm(line):
    """拆分 nmcli -t 的转义行（':' 分隔，'\\:' 转义）。"""
    parts, cur = [], []
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            cur.append(line[i + 1])
            i += 2
            continue
        if ch == ":":
            parts.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    parts.append("".join(cur))
    return parts


def atomic_write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def wlan_state():
    """返回 (state, connection)，例如 ('connected', 'yy')。"""
    rc, out = run([NM, "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"], timeout=10)
    for line in out.splitlines():
        p = split_nm(line)
        if len(p) >= 4 and p[0] == IFACE:
            return p[2], p[3]
    return "unknown", ""


def wlan_ip():
    rc, out = run([NM, "-g", "IP4.ADDRESS", "device", "show", IFACE], timeout=10)
    if rc == 0:
        for line in out.splitlines():
            line = line.strip()
            if line and line != "--":
                return line
    return ""


def con_get(uuid, field, secret=False):
    cmd = [NM]
    if secret:
        cmd.append("-s")
    cmd += ["-g", field, "con", "show", "uuid", uuid]
    rc, out = run(cmd, timeout=10)
    if rc == 0 and out.strip():
        return out.strip().splitlines()[0].strip()
    return ""


def active_ssid():
    st, con = wlan_state()
    if st != "connected" or not con:
        return ""
    rc, out = run([NM, "-g", "802-11-wireless.ssid", "con", "show", "id", con], timeout=10)
    return out.strip()


def wifi_profiles():
    """所有 WiFi 类型的连接配置（含 AP 配置，调用方按需过滤）。"""
    rc, out = run([NM, "-t", "-f", "NAME,UUID,TYPE", "con", "show"], timeout=10)
    res = []
    for line in out.splitlines():
        p = split_nm(line)
        if len(p) < 3:
            continue
        name, uuid, typ = p[0], p[1], p[2]
        if typ not in ("802-11-wireless", "wifi"):
            continue
        res.append({
            "id": name,
            "uuid": uuid,
            "ssid": con_get(uuid, "802-11-wireless.ssid"),
            "mode": con_get(uuid, "802-11-wireless.mode"),
        })
    return res


def saved_ssids():
    out = set()
    for p in wifi_profiles():
        if p["id"] in (AP_CON, "Hotspot") or p["mode"] == "ap":
            continue
        if p["ssid"]:
            out.add(p["ssid"])
    return out


def nm_scan(rescan=True):
    """扫描周围 WiFi，按 SSID 去重取最强信号。"""
    cmd = [NM, "-t", "-f", "SSID,SIGNAL,SECURITY,FREQ", "dev", "wifi", "list"]
    if rescan:
        cmd += ["--rescan", "yes"]
    rc, out = run(cmd, timeout=25)
    best = {}
    for line in out.splitlines():
        p = split_nm(line)
        if len(p) < 3:
            continue
        ssid = p[0].strip("\x00").strip()
        if not ssid:
            continue
        try:
            sig = int(p[1])
        except Exception:
            sig = 0
        sec = p[2].strip()
        if sec in ("--", ):
            sec = ""
        if ssid not in best or sig > best[ssid]["signal"]:
            best[ssid] = {
                "ssid": ssid,
                "signal": sig,
                "security": sec,
                "secured": bool(sec),
            }
    return sorted(best.values(), key=lambda x: -x["signal"])


def ap_active():
    rc, out = run([NM, "-t", "-f", "NAME", "con", "show", "--active"], timeout=10)
    lines = [split_nm(l)[0] for l in out.splitlines() if l.strip()]
    return AP_CON in lines


# 本机热点类连接（配网 AP，以及老固件自带的 4G-WIFI-green 回退热点）
AP_NAMES = (AP_CON, "Hotspot")


def station_online():
    """wlan0 是否以 STA 身份连上了外部 WiFi（AP 热点模式不算联网）。"""
    st, con = wlan_state()
    return bool(st == "connected" and con and con not in AP_NAMES)


def flush_stale_ap_ip():
    """退出 AP 后若 wlan0 上仍残留 192.168.4.x 地址（NM/驱动偶发不清理），手动删掉。"""
    try:
        if ap_active():
            return
        rc, out = run(["ip", "-o", "-4", "addr", "show", "dev", IFACE], timeout=10)
        for line in out.splitlines():
            m = re.search(r"inet (192\.168\.4\.\d+/\d+)", line)
            if m:
                run(["ip", "addr", "del", m.group(1), "dev", IFACE], timeout=10)
                log("清理残留的配网地址: %s" % m.group(1))
    except Exception:
        pass


def set_device_autoconnect(enabled):
    run([NM, "device", "set", IFACE, "autoconnect", "yes" if enabled else "no"], timeout=10)


PAGE_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>小智 AI 配网</title>
<style>
:root{--card:#fff;--primary:#3b7cff;--text:#1c2434;--sub:#7a869a;--line:#e8edf5;}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;background:linear-gradient(180deg,#eaf1ff 0,#f4f6fb 220px,#f4f6fb 100%);color:var(--text);min-height:100vh}
.wrap{max-width:460px;margin:0 auto;padding:22px 16px 48px}
.head{display:flex;align-items:center;gap:12px;margin-bottom:14px}
.logo{width:44px;height:44px;border-radius:14px;background:linear-gradient(135deg,#3b7cff,#7b5cff);display:flex;align-items:center;justify-content:center;color:#fff;font-weight:700;font-size:20px;box-shadow:0 6px 16px rgba(59,124,255,.35)}
h1{font-size:19px;margin:0}
.sub{font-size:12.5px;color:var(--sub);margin-top:2px}
.card{background:var(--card);border-radius:16px;box-shadow:0 8px 24px rgba(28,36,52,.06);padding:8px 0 4px;margin-bottom:14px;overflow:hidden}
.hint{font-size:12.5px;color:var(--sub);padding:10px 16px 8px;line-height:1.6}
.hint b{color:#3b7cff;font-weight:600}
.err{margin:0 12px 10px;background:#fff1f0;color:#cf3a3a;border:1px solid #ffd6d3;border-radius:10px;padding:9px 12px;font-size:13px;display:none;line-height:1.5}
.row{display:flex;align-items:center;gap:10px;padding:12px 16px;cursor:pointer;border-top:1px solid var(--line)}
.row:active{background:#f3f7ff}
.row .nm{flex:1;font-size:15px;word-break:break-all}
.badge{font-size:11px;background:#eaf2ff;color:#3b7cff;border-radius:6px;padding:2px 6px;margin-left:6px;white-space:nowrap}
.sig{display:flex;align-items:flex-end;gap:2px;height:16px;width:22px;flex:none}
.sig i{display:block;width:4px;background:#d5dbe6;border-radius:1px}
.sig i:nth-child(1){height:5px}.sig i:nth-child(2){height:8px}.sig i:nth-child(3){height:12px}.sig i:nth-child(4){height:16px}
.sig.s1 i:nth-child(1),.sig.s2 i:nth-child(-n+2),.sig.s3 i:nth-child(-n+3),.sig.s4 i{background:#3b7cff}
.lock{font-size:13px;color:#9aa5b6;width:16px;text-align:center;flex:none}
.pane{border-top:1px solid var(--line);padding:12px 16px 14px;display:none;background:#fafbff}
.pane.show{display:block}
.pane input{width:100%;padding:11px 12px;border:1px solid #dbe3ef;border-radius:10px;font-size:15px;outline:none;background:#fff}
.pane input:focus{border-color:var(--primary);box-shadow:0 0 0 3px rgba(59,124,255,.15)}
.note{font-size:12px;color:var(--sub);margin:0 0 8px;line-height:1.5}
.btns{display:flex;gap:10px;margin-top:10px}
button{border:none;border-radius:10px;padding:11px 14px;font-size:14.5px;cursor:pointer;font-family:inherit}
.bp{flex:1;background:linear-gradient(135deg,#3b7cff,#5d7bff);color:#fff;font-weight:600}
.bg2{background:#eef2f9;color:#4a5568}
.tools{display:flex;gap:10px;margin:4px 0 14px}
.tools button{flex:1;background:#fff;border:1px solid var(--line);color:#4a5568;font-size:13.5px;box-shadow:0 4px 10px rgba(28,36,52,.04)}
details{background:#fff;border-radius:14px;box-shadow:0 8px 24px rgba(28,36,52,.06);padding:0 0 2px;margin-bottom:14px}
summary{padding:14px 16px;font-size:14px;color:#4a5568;cursor:pointer;outline:none}
.mform{padding:0 16px 14px;display:flex;flex-direction:column;gap:9px}
.mform input[type=text],.mform input[type=password]{width:100%;padding:11px 12px;border:1px solid #dbe3ef;border-radius:10px;font-size:15px;outline:none}
.chk{font-size:12.5px;color:var(--sub);display:flex;align-items:center;gap:6px}
.foot{text-align:center;font-size:11.5px;color:#9aa5b6;margin-top:16px;line-height:1.7}
.mask{position:fixed;inset:0;background:rgba(18,26,44,.55);display:none;align-items:center;justify-content:center;padding:24px;z-index:9}
.mask.show{display:flex}
.mask .box{background:#fff;border-radius:16px;padding:22px 20px;max-width:340px;width:100%;text-align:center}
.spin{width:34px;height:34px;border-radius:50%;border:3px solid #e3ebff;border-top-color:#3b7cff;margin:0 auto 14px;animation:sp .9s linear infinite}
@keyframes sp{to{transform:rotate(360deg)}}
.mask h2{font-size:16px;margin:0 0 8px}
.mask p{font-size:13px;color:var(--sub);line-height:1.65;margin:0}
</style>
</head>
<body>
<div class="wrap">
  <div class="head"><div class="logo">智</div><div><h1>小智 AI 配网</h1><div class="sub">选择要让音箱连接的 WiFi 网络</div></div></div>
  <div class="card">
    <div class="hint">在下面选择 WiFi 并输入密码，设备会自动关闭热点并连上该网络。当前热点：<b>__AP_SSID__</b>，配置地址：<b>192.168.4.1</b></div>
    <div class="err" id="err"></div>
    <div id="list"><div class="hint" id="loading">正在搜索周围的 WiFi…</div></div>
    <div class="pane" id="pane">
      <div class="note" id="paneNote"></div>
      <input type="password" id="pwd" placeholder="请输入 WiFi 密码" autocomplete="off">
      <div class="btns"><button class="bg2" onclick="closePane()">取消</button><button class="bp" onclick="submitSel()">连接</button></div>
    </div>
  </div>
  <div class="tools"><button onclick="load(false)">刷新列表</button><button onclick="scanAgain()">重新搜索</button></div>
  <details>
    <summary>其他网络 / 手动输入名称</summary>
    <div class="mform">
      <input type="text" id="mSsid" placeholder="WiFi 名称 (SSID)" autocomplete="off">
      <input type="password" id="mPwd" placeholder="WiFi 密码（开放网络留空）" autocomplete="off">
      <label class="chk"><input type="checkbox" id="mHidden"> 隐藏网络</label>
      <button class="bp" onclick="submitManual()">连接</button>
    </div>
  </details>
  <div class="foot">小智 AI 音箱 · WiFi 配网门户<br>手机/电脑连上热点后访问 http://192.168.4.1</div>
</div>
<div class="mask" id="mask"><div class="box"><div class="spin"></div><h2 id="mTitle">正在连接…</h2><p id="mDesc"></p></div></div>
<script>
var sel=null, selSaved=false, nets=[], busy=false;
function el(id){return document.getElementById(id)}
function esc(s){return String(s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
function sigClass(v){return v>=75?'s4':v>=50?'s3':v>=25?'s2':v>0?'s1':''}
function load(rescan){
  fetch('/scan?refresh='+(rescan?1:0),{cache:'no-store'}).then(function(r){return r.json()}).then(function(d){
    if(d.last_error){el('err').style.display='block';el('err').textContent=d.last_error}else{el('err').style.display='none'}
    nets=d.networks||[]; render();
  }).catch(function(){el('list').innerHTML='<div class="hint">读取列表失败，请点击“刷新列表”重试</div>'});
}
function render(){
  if(!nets.length){el('list').innerHTML='<div class="hint">没有搜到网络，可点击“重新搜索”，或在下方手动输入 WiFi 名称。</div>';return}
  var h='';
  nets.forEach(function(n,i){
    h+='<div class="row" onclick="pick('+i+')">'
      +'<div class="sig '+sigClass(n.signal)+'"><i></i><i></i><i></i><i></i></div>'
      +'<div class="nm">'+esc(n.ssid)+(n.saved?'<span class="badge">已保存</span>':'')+'</div>'
      +'<div class="lock">'+(n.secured?'&#128274;':'')+'</div></div>';
  });
  el('list').innerHTML=h;
}
function pick(i){
  sel=nets[i]; selSaved=!!sel.saved;
  el('paneNote').textContent=selSaved?'该网络已保存过密码：可直接留空点击连接，输入新密码则更新密码。':'请输入「'+sel.ssid+'」的 WiFi 密码';
  el('pwd').placeholder=selSaved?'留空使用已保存密码':'请输入 WiFi 密码';
  el('pwd').value='';
  el('pane').classList.add('show');
  try{el('pwd').focus()}catch(e){}
}
function closePane(){el('pane').classList.remove('show');sel=null}
function showBusy(name){
  el('mTitle').textContent='正在连接「'+name+'」';
  el('mDesc').innerHTML='设备正在切换到该 WiFi，热点会短暂关闭。<br>若连接失败，热点 <b>__AP_SSID__</b> 会重新出现，请重新连接热点查看原因。';
  el('mask').classList.add('show');
}
function submitSel(){
  if(!sel||busy)return;
  var pwd=el('pwd').value;
  if(!selSaved&&!pwd){alert('请输入 WiFi 密码');return}
  doConnect(sel.ssid,pwd,false);
}
function submitManual(){
  var s=el('mSsid').value.trim(); var p=el('mPwd').value;
  if(!s){alert('请输入 WiFi 名称');return}
  doConnect(s,p,el('mHidden').checked);
}
function doConnect(ssid,pwd,hidden){
  if(busy)return; busy=true;
  fetch('/connect',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ssid:ssid,password:pwd,hidden:hidden})})
   .then(function(r){return r.json()}).then(function(d){
     if(d.ok){showBusy(ssid)}else{busy=false;alert(d.error||'提交失败')}
   }).catch(function(){busy=false;alert('提交失败，请重试')});
}
function scanAgain(){
  load(false);
  setTimeout(function(){
    if(!nets.length){el('list').innerHTML='<div class="hint">热点模式下无法重新扫描；请刷新查看已有列表，或在下方手动输入 WiFi 名称。</div>'}
  },600);
}
load(false);
setTimeout(function(){ if(!nets.length) scanAgain(); }, 1500);
</script>
</body>
</html>
"""


class PortalHandler(BaseHTTPRequestHandler):
    daemon = None
    server_version = "XiaozhiWiFiPortal/1.0"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="text/html; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False),
                   "application/json; charset=utf-8")

    def _redirect_portal(self):
        self._send(302, "Redirecting...", "text/plain; charset=utf-8",
                   {"Location": "http://%s/" % PORTAL_IP})

    def do_GET(self):
        d = self.daemon
        url = urllib.parse.urlparse(self.path)
        path = url.path
        if path in ("/", "/index.html"):
            self._send(200, PAGE_HTML.replace("__AP_SSID__", AP_SSID))
        elif path == "/scan":
            qs = urllib.parse.parse_qs(url.query)
            #  热点(AP)模式下不能扫描，会干扰 AP，直接返回进入配网前缓存的列表
            if qs.get("refresh") == ["1"] and not d.busy and d.phase != "portal":
                try:
                    d.refresh_networks(rescan=True)
                except Exception:
                    pass
            self._json({"ok": True, "networks": d.networks,
                        "last_error": d.last_error, "busy": d.busy,
                        "ap_ssid": AP_SSID})
        elif path == "/state":
            self._json({"ok": True, "busy": d.busy, "phase": d.phase,
                        "last_error": d.last_error})
        elif path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
        else:
            #  captive portal 探测（/generate_204、/connecttest.txt 等）与任意地址都跳到配网页
            self._redirect_portal()

    def do_POST(self):
        d = self.daemon
        path = urllib.parse.urlparse(self.path).path
        if path == "/rescan":
            #  注意：wcn36xx 在 AP 模式下不能扫描（会干扰热点甚至踢掉客户端），
            #  这里只返回进入配网前缓存好的扫描结果，由页面提示用户刷新查看。
            self._json({"ok": False, "count": len(d.networks),
                        "error": "AP 模式下不能重新扫描，请使用已有列表或手动输入名称"})
            return
        if path == "/connect":
            try:
                ln = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(min(ln, 8192)).decode("utf-8", "replace")
                if raw.strip().startswith("{"):
                    data = json.loads(raw)
                else:
                    data = {k: v[0] for k, v in urllib.parse.parse_qs(raw).items()}
            except Exception:
                self._json({"ok": False, "error": "请求格式错误"}, 400)
                return
            ssid = (data.get("ssid") or "").strip()
            pwd = data.get("password") or ""
            hidden = bool(data.get("hidden"))
            if not ssid:
                self._json({"ok": False, "error": "请选择或输入 WiFi 名称"}, 400)
                return
            if len(ssid.encode("utf-8")) > 32:
                self._json({"ok": False, "error": "WiFi 名称过长"}, 400)
                return
            if len(pwd) > 64:
                self._json({"ok": False, "error": "密码过长"}, 400)
                return
            if d.busy:
                self._json({"ok": False, "error": "正在连接中，请稍候"}, 409)
                return
            d.busy = True
            d.last_error = ""
            threading.Thread(target=d.do_connect,
                             args=(ssid, pwd, hidden), daemon=True).start()
            self._json({"ok": True})
            return
        self._json({"ok": False, "error": "not found"}, 404)


class Daemon:
    def __init__(self):
        self.phase = "boot"
        self.busy = False
        self.last_error = ""
        self.networks = []
        self.httpd = None
        self.http_thread = None
        self.dns_proc = None
        self.portal_deadline = 0
        self.connect_back = ""
        self.lost_since = None
        self._ip_flushed = None
        self.last_scan_ts = 0
        self.scanning = False
        self.stop_flag = False

    # ---------- 状态 ----------
    def write_status(self):
        st, con = wlan_state()
        data = {
            "ts": int(time.time()),
            "phase": self.phase,
            "wlan_state": st,
            "connection": con,
            "ip": wlan_ip(),
            "ap_ssid": AP_SSID,
            "portal_ip": PORTAL_IP,
            "busy": self.busy,
            "last_error": self.last_error,
            "portal_deadline": self.portal_deadline or 0,
            "networks": len(self.networks),
            "pid": os.getpid(),
        }
        try:
            atomic_write(STATUS_FILE, json.dumps(data, ensure_ascii=False))
        except Exception as e:
            log("写状态失败: %s" % e)

    # ---------- 扫描 ----------
    def refresh_networks(self, rescan=True):
        sv = saved_ssids()
        nets = nm_scan(rescan)
        if nets:
            for n in nets:
                n["saved"] = n["ssid"] in sv
            self.networks = nets
        self.last_scan_ts = time.time()
        return self.networks

    def _bg_refresh(self):
        try:
            sv = saved_ssids()
            nets = nm_scan(True)
            if nets:
                for n in nets:
                    n["saved"] = n["ssid"] in sv
                self.networks = nets
        except Exception:
            pass
        finally:
            self.last_scan_ts = time.time()
            self.scanning = False

    # ---------- dnsmasq / http ----------
    def start_dnsmasq(self):
        conf = "\n".join([
            "interface=%s" % IFACE,
            # 只监听配网地址 192.168.4.1 的 53 端口（不再尝试绑 127.0.0.1:53，
            # 否则在开启 NetworkManager dns=dnsmasq 插件的设备上会因 127.0.0.1:53 被占而启动失败 rc=2）
            "listen-address=%s" % PORTAL_IP,
            "bind-interfaces",
            "except-interface=lo",
            "no-resolv",
            "no-hosts",
            "dhcp-authoritative",
            "dhcp-range=192.168.4.10,192.168.4.100,255.255.255.0,12h",
            "dhcp-option=option:router,%s" % PORTAL_IP,
            "dhcp-option=option:dns-server,%s" % PORTAL_IP,
            "address=/#/%s" % PORTAL_IP,
            "cache-size=0",
            "log-facility=/var/log/xiaozhi-wifi-dnsmasq.log",
            "",
        ])
        try:
            atomic_write(DNSMASQ_CONF, conf)
        except Exception as e:
            log("写 dnsmasq 配置失败: %s" % e)
        try:
            errf = open("/var/log/xiaozhi-wifi-dnsmasq.err", "ab")
            self.dns_proc = subprocess.Popen(
                [DNSMASQ, "-d", "--conf-file=" + DNSMASQ_CONF],
                stdout=subprocess.DEVNULL, stderr=errf)
            time.sleep(0.5)
            if self.dns_proc.poll() is not None:
                log("dnsmasq 启动失败 rc=%s（详情见 /var/log/xiaozhi-wifi-dnsmasq.err）" % self.dns_proc.returncode)
                self.dns_proc = None
        except Exception as e:
            log("dnsmasq 启动异常: %s" % e)
            self.dns_proc = None

    def stop_dnsmasq(self):
        p = self.dns_proc
        self.dns_proc = None
        if not p:
            return
        try:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=2)
                except Exception:
                    p.kill()
        except Exception:
            pass

    def start_http(self):
        if self.httpd:
            return
        try:
            PortalHandler.daemon = self
            srv = ThreadingHTTPServer(("0.0.0.0", PORTAL_HTTP_PORT), PortalHandler)
            srv.daemon_threads = True
            self.httpd = srv
            self.http_thread = threading.Thread(
                target=srv.serve_forever, kwargs={"poll_interval": 0.3}, daemon=True)
            self.http_thread.start()
            log("配网门户已启动: http://%s/" % PORTAL_IP)
        except Exception as e:
            log("配网门户启动失败: %s" % e)
            self.last_error = "配网页面启动失败（80 端口可能被占用）"
            self.httpd = None

    def stop_portal_services(self):
        srv = self.httpd
        self.httpd = None
        if srv:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass
        self.stop_dnsmasq()

    # ---------- 进入/退出配网模式 ----------
    def enter_portal(self, reason, timeout=0):
        log("进入配网模式: %s" % reason)
        self.stop_portal_services()
        self.busy = False
        if station_online():
            st, con = wlan_state()
            self.connect_back = con
        try:
            self.refresh_networks(rescan=True)
        except Exception as e:
            log("预扫描失败: %s" % e)
        set_device_autoconnect(False)
        rc, out = run([NM, "con", "up", AP_CON], timeout=30)
        if rc != 0:
            log("激活 AP 连接失败 rc=%s: %s" % (rc, out.strip().replace("\n", " ")[:300]))
            run([NM, "con", "down", AP_CON], timeout=10)
            time.sleep(1)
            rc, out = run([NM, "con", "up", AP_CON], timeout=30)
            if rc != 0:
                log("再次激活 AP 仍失败: %s" % out.strip().replace("\n", " ")[:300])
                self.last_error = "热点启动失败，请稍后重试或重启设备"
                self.phase = "monitor"
                set_device_autoconnect(True)
                self.write_status()
                return False
        for _ in range(20):
            if wlan_ip():
                break
            time.sleep(0.5)
        self.start_dnsmasq()
        self.start_http()
        self.phase = "portal"
        self.portal_deadline = (time.time() + timeout) if timeout and timeout > 0 else 0
        log("配网热点已开启: SSID=%s 地址=http://%s/ IP=%s 超时=%s" % (
            AP_SSID, PORTAL_IP, wlan_ip() or "-",
            ("%d 秒" % timeout) if (timeout and timeout > 0) else "无"))
        self.write_status()
        return True

    def exit_portal(self, restore=True):
        log("退出配网模式")
        self.stop_portal_services()
        run([NM, "con", "down", AP_CON], timeout=15)
        self.portal_deadline = 0
        self.phase = "monitor"
        self.lost_since = None
        if restore:
            set_device_autoconnect(True)
            target = self.connect_back
            if target and target != AP_CON:
                rc, out = run([NM, "con", "up", "id", target], timeout=45)
                log("恢复 WiFi「%s」rc=%s %s" % (
                    target, rc, out.strip().replace("\n", " ")[:160]))
        flush_stale_ap_ip()
        self.write_status()

    def _portal_timeout_left(self):
        if self.portal_deadline:
            return max(0, int(self.portal_deadline - time.time()))
        return 0

    # ---------- 连接用户选择的 WiFi ----------
    def do_connect(self, ssid, password, hidden):
        try:
            time.sleep(0.8)  # 让 /connect 的 HTTP 响应先发出去
            log("用户选择连接 WiFi「%s」%s" % (ssid, "（隐藏网络）" if hidden else ""))
            self.stop_portal_services()
            run([NM, "con", "down", AP_CON], timeout=15)
            time.sleep(0.6)

            before = wifi_profiles()
            before_uuids = set(p["uuid"] for p in before)
            saved = None
            for p in before:
                if p["ssid"] == ssid and p["id"] not in (AP_CON, "Hotspot") \
                        and p["mode"] != "ap":
                    saved = p
                    break

            rc, out = 1, ""
            if saved and not password:
                log("使用已保存配置「%s」连接" % saved["id"])
                rc, out = run([NM, "con", "up", "uuid", saved["uuid"]], timeout=55)
            elif saved and password:
                old_psk = con_get(saved["uuid"], "802-11-wireless-security.psk", secret=True)
                run([NM, "con", "modify", "uuid", saved["uuid"],
                     "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", password], timeout=15)
                rc, out = run([NM, "con", "up", "uuid", saved["uuid"]], timeout=55)
                if rc != 0 and old_psk:
                    run([NM, "con", "modify", "uuid", saved["uuid"],
                         "wifi-sec.psk", old_psk], timeout=15)
            else:
                cmd = [NM, "device", "wifi", "connect", ssid]
                if password:
                    cmd += ["password", password]
                if hidden:
                    cmd += ["hidden", "yes"]
                cmd += ["ifname", IFACE]
                rc, out = run(cmd, timeout=60)
                # wcn36xx 刚退出 AP 时首轮扫描结果可能尚未返回（NM 1.52 会直接报
                # No network with SSID 'xx' found），重扫后重试。重试前先删掉首轮
                # 失败可能残留的新建配置，避免与重试时自动生成的配置重名冲突。
                if rc != 0 and not station_online():
                    for p in wifi_profiles():
                        if p["uuid"] not in before_uuids and p["id"] not in (AP_CON, "Hotspot"):
                            run([NM, "con", "delete", "uuid", p["uuid"]], timeout=10)
                    for attempt in range(2):
                        if hidden:
                            break
                        run([NM, "device", "wifi", "rescan", "ifname", IFACE], timeout=10)
                        time.sleep(4)
                        rc, out = run(cmd, timeout=60)
                        if rc == 0 or station_online():
                            break

            ok = False
            for _ in range(24):
                if station_online():
                    if active_ssid() == ssid:
                        ok = True
                    break
                time.sleep(0.5)

            if ok:
                log("WiFi 连接成功: %s (%s)" % (ssid, wlan_ip()))
                self.last_error = ""
                self.phase = "monitor"
                self.lost_since = None
                self.portal_deadline = 0
                self.busy = False
                set_device_autoconnect(True)
                flush_stale_ap_ip()
                self.write_status()
                return

            log("WiFi 连接失败 rc=%s out=%s" % (rc, (out or "").strip().replace("\n", " ")[:300]))
            # 清理失败时新建的连接配置
            for p in wifi_profiles():
                if p["uuid"] not in before_uuids and p["id"] not in (AP_CON, "Hotspot"):
                    run([NM, "con", "delete", "uuid", p["uuid"]], timeout=10)
            self.last_error = "连接「%s」失败：密码可能不正确，或信号太弱，请重试" % ssid
            self.busy = False
            self.enter_portal("上一次连接失败，回到配网热点",
                              timeout=self._portal_timeout_left())
        except Exception as e:
            log("do_connect 异常: %r" % e)
            self.last_error = "连接出错：%s" % e
            self.busy = False
            try:
                self.enter_portal("连接异常，回到配网热点",
                                  timeout=self._portal_timeout_left())
            except Exception as e2:
                log("回到配网热点失败: %r" % e2)

    # ---------- 主循环 ----------
    def handle_control(self):
        if not os.path.exists(CONTROL_FILE):
            return
        try:
            with open(CONTROL_FILE, "r", encoding="utf-8") as f:
                raw = f.read()
            os.unlink(CONTROL_FILE)
            data = json.loads(raw)
        except Exception as e:
            log("控制文件解析失败: %r" % e)
            return
        cmd = data.get("cmd")
        log("收到控制命令: %r" % data)
        if cmd == "portal":
            try:
                t = int(data.get("timeout", 600))
            except Exception:
                t = 600
            if self.phase == "portal":
                self.portal_deadline = (time.time() + t) if t > 0 else 0
                log("已在配网模式，更新超时=%s" % ("%d 秒" % t if t > 0 else "无"))
            else:
                self.enter_portal("手动触发", timeout=t)
        elif cmd == "restore":
            if self.phase == "portal":
                self.exit_portal(restore=True)
            else:
                log("当前不在配网模式，忽略 restore")

    def _on_sig(self, signum, frame):
        self.stop_flag = True

    def cleanup_on_exit(self):
        log("守护进程退出，清理状态")
        try:
            self.stop_portal_services()
        except Exception:
            pass
        try:
            if ap_active():
                run([NM, "con", "down", AP_CON], timeout=10)
        except Exception:
            pass
        try:
            set_device_autoconnect(True)
            target = self.connect_back
            if target and target != AP_CON and not station_online():
                run([NM, "con", "up", "id", target], timeout=25)
        except Exception:
            pass
        try:
            os.unlink(PID_FILE)
        except Exception:
            pass

    def run_daemon(self):
        os.makedirs(RUN_DIR, exist_ok=True)
        atomic_write(PID_FILE, str(os.getpid()))
        try:
            os.unlink(CONTROL_FILE)
        except Exception:
            pass
        # 启动清理：残留的 AP / 旧 dnsmasq
        if ap_active():
            log("启动清理: 关闭残留的配网热点")
            run([NM, "con", "down", AP_CON], timeout=15)
            time.sleep(1)
        set_device_autoconnect(True)
        signal.signal(signal.SIGTERM, self._on_sig)
        signal.signal(signal.SIGINT, self._on_sig)
        log("==== xiaozhi-wifi-provision 启动 pid=%d AP=%s ====" % (os.getpid(), AP_SSID))
        self.phase = "boot"
        t0 = time.time()
        last_status = 0
        self.write_status()
        while not self.stop_flag:
            try:
                self.handle_control()
                now = time.time()
                if self.phase == "boot":
                    if station_online():
                        st, con = wlan_state()
                        log("开机 WiFi 已连接: %s (%s)" % (con, wlan_ip()))
                        self.phase = "monitor"
                        self.lost_since = None
                        self.write_status()
                    elif now - t0 > BOOT_WAIT:
                        self.enter_portal("开机 %d 秒内未连上已知 WiFi" % BOOT_WAIT)
                elif self.phase == "monitor":
                    st, con = wlan_state()
                    if station_online():
                        self.lost_since = None
                        if self._ip_flushed != con:
                            flush_stale_ap_ip()
                            self._ip_flushed = con
                    else:
                        if self.lost_since is None:
                            self.lost_since = now
                            log("检测到 wlan0 未连接 (%s)，持续 %d 秒将进入配网模式" % (st, LOST_AFTER))
                        elif now - self.lost_since > LOST_AFTER and not self.busy:
                            self.enter_portal("WiFi 掉线超过 %d 秒" % LOST_AFTER)
                elif self.phase == "portal":
                    if self.portal_deadline and now > self.portal_deadline:
                        log("配网模式超时，自动恢复原 WiFi")
                        self.exit_portal(restore=True)
                if now - last_status > 5:
                    self.write_status()
                    last_status = now
            except Exception as e:
                log("主循环异常: %r" % e)
            time.sleep(1)
        self.cleanup_on_exit()


# ---------- 命令行 ----------
def daemon_alive():
    try:
        with open(PID_FILE, "r") as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
        return pid
    except Exception:
        return 0


def send_control(obj):
    os.makedirs(RUN_DIR, exist_ok=True)
    if not daemon_alive():
        print("守护服务未运行（systemctl status xiaozhi-wifi-provision）", file=sys.stderr)
        return 1
    atomic_write(CONTROL_FILE, json.dumps(obj))
    return 0


def main():
    args = sys.argv[1:]
    cmd = args[0] if args else "status"

    if cmd == "daemon":
        Daemon().run_daemon()
        return 0

    if cmd == "status":
        try:
            with open(STATUS_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            print("状态文件不存在（守护服务未运行？）")
            return 0
        pid = daemon_alive()
        names = {"boot": "开机等待 WiFi", "monitor": "已联网监控中",
                 "portal": "配网热点模式", "connecting": "正在连接 WiFi"}
        print("服务: %s" % (("运行中 pid=%d" % pid) if pid else "未运行"))
        print("阶段: %s" % names.get(d.get("phase"), d.get("phase")))
        print("wlan0: %s %s %s" % (d.get("wlan_state"), d.get("connection") or "-", d.get("ip") or ""))
        print("配网热点: %s  门户: http://%s/" % (d.get("ap_ssid"), d.get("portal_ip")))
        if d.get("portal_deadline"):
            left = max(0, int(d["portal_deadline"] - time.time()))
            print("配网超时: 剩余 %d 秒后自动恢复" % left)
        if d.get("last_error"):
            print("最近错误: %s" % d["last_error"])
        return 0

    if cmd == "portal":
        t = 600
        if len(args) > 1:
            try:
                t = int(args[1])
            except Exception:
                print("用法: xiaozhi-wifi-provision portal [秒数]")
                return 2
        rc = send_control({"cmd": "portal", "timeout": t})
        if rc == 0:
            print("已通知进入配网热点模式。热点: %s  配网页: http://%s/  （%s）" % (
                AP_SSID, PORTAL_IP, ("%d 秒后自动恢复" % t) if t > 0 else "不自动恢复"))
        return rc

    if cmd == "restore":
        rc = send_control({"cmd": "restore"})
        if rc == 0:
            print("已通知退出配网模式并恢复 WiFi")
        return rc

    if cmd == "list":
        sv = saved_ssids()
        nets = nm_scan(True)
        if not nets:
            print("没有扫到 WiFi")
        for n in nets:
            print("%4d%%  %s  %s%s" % (n["signal"], "[加密]" if n["secured"] else "[开放]",
                                       n["ssid"], "  (已保存)" if n["ssid"] in sv else ""))
        return 0

    if cmd in ("-h", "--help", "help"):
        print(__doc__)
        return 0

    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
