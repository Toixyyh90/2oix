#!/usr/bin/env python3
"""Binance opportunity scanner -> Telegram alerts. ALERTS ONLY. No trading, no Binance keys.
Env: TELEGRAM_BOT_TOKEN (required unless --dry-run), TELEGRAM_CHAT_ID (optional; if empty, first /start locks the bot to that chat).
"""
import os, sys, time, json, threading, argparse, traceback, collections
from collections import deque
import requests

BASE = "https://data-api.binance.vision"   # public market data, no key, works from most hosts
STATE_FILE = os.environ.get("STATE_FILE", "state.json")
DEFAULTS = {
    "move1m": 2.0, "move5m": 4.0, "move1h": 8.0,   # % price move thresholds
    "volx": 4.0,            # volume spike multiple vs 20-candle average (15m candles)
    "rsi_low": 25.0, "rsi_high": 75.0,
    "min_qvol": 2_000_000.0,  # ignore coins with 24h volume (USDT) below this (liquidity floor)
    "pump_pct": 3.0, "pump_wins": "1,3,5,10",   # price: +pump_pct% from the low within the last 1/3/5/10 minutes
    "vol_surge_pct": 100.0,       # volume per minute vs the previous 20 minutes' average, in percent (+100% = 2x)
    "min_1m_usd": 50_000.0,       # minimum dollar volume per minute
    "pump_step": 3.0,             # after the first alert: another alert only on a NEW HIGH at least this % above the last alert
    "pump_reset_min": 120,        # minutes without alerts before the coin can start a fresh "first" alert
    "pump_max_per_min": 2, "pump_down": False, "legacy_signals": False,
    "cooldown_min": 60,     # same coin no more than once per this many minutes
    "min_score": 2,         # 1 weak, 2 medium, 3 strong. mode "strong" = 3
    "btc_drop": 3.0,        # BTC 1h drop % that triggers a market warning
    "scan_every": 10, "deep_every": 300, "deep_top": 150,
    "paused": False, "new_listings": True,
}
LOCK = threading.Lock()
S = {"cfg": dict(DEFAULTS), "chat_id": os.environ.get("TELEGRAM_CHAT_ID", ""), "alerts": [], "stats": {}, "offset": 0}
DRY = False
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
hist = {}            # symbol -> deque[(ts, price)]
last_alert = {}      # symbol -> ts
symbols_known = set()
health = {"delivered": 0, "failed": 0, "last_error": "", "fails": 0, "alerted": False, "last_ok": 0, "last_btc_warn": 0, "started": time.time()}

def load():
    try:
        d = json.load(open(STATE_FILE))
        S["cfg"].update(d.get("cfg", {})); S["alerts"] = d.get("alerts", [])
        S["stats"] = d.get("stats", {}); S["offset"] = d.get("offset", 0)
        S["chat_id"] = S["chat_id"] or d.get("chat_id", "")
    except Exception: pass
def save():
    with LOCK:
        json.dump({"cfg": S["cfg"], "alerts": S["alerts"][-300:], "stats": S["stats"], "offset": S["offset"], "chat_id": S["chat_id"]},
                  open(STATE_FILE + ".tmp", "w"), ensure_ascii=False)
        os.replace(STATE_FILE + ".tmp", STATE_FILE)

# ---------- telegram ----------
def tg(method, **p):
    r = requests.post(f"https://api.telegram.org/bot{TOKEN}/{method}", json=p, timeout=40)
    return r.json()
def send(text, buttons=None):
    """Returns True only if Telegram accepted the message. Errors are logged and kept in health['last_error']."""
    if DRY or not TOKEN:
        print("\n[ALERT]", text, "\n", buttons or ""); return True
    if not S["chat_id"]:
        health["last_error"] = "no owner chat yet: send /start to the bot"; print(health["last_error"]); return False
    p = {"chat_id": S["chat_id"], "text": text, "disable_web_page_preview": True}
    if buttons: p["reply_markup"] = {"inline_keyboard": [buttons]}
    for attempt in range(2):
        try:
            r = tg("sendMessage", **p)
            if r.get("ok"): health["delivered"] += 1; return True
            health["last_error"] = f"{r.get('error_code')}: {r.get('description')}"; print("tg send rejected", r)
            if r.get("error_code") == 429 and attempt == 0:
                time.sleep(min(30, r.get("parameters", {}).get("retry_after", 3))); continue
            break
        except Exception as e:
            health["last_error"] = repr(e); print("tg send fail", e); time.sleep(2)
    health["failed"] += 1; return False

# ---------- binance ----------
def get(path, **params):
    r = requests.get(BASE + path, params=params, timeout=15); r.raise_for_status(); return r.json()
def usdt_symbols():
    info = get("/api/v3/exchangeInfo", permissions="SPOT")["symbols"]
    bad = ("UP", "DOWN", "BULL", "BEAR")
    return {s["symbol"] for s in info if s["status"] == "TRADING" and s["quoteAsset"] == "USDT"
            and not any(s["baseAsset"].endswith(b) for b in bad)}

def rsi(closes, n=14):
    if len(closes) < n + 1: return None
    g = l = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]; g += max(d, 0); l += max(-d, 0)
    g /= n; l /= n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n; l = (l * (n - 1) + max(-d, 0)) / n
    if l == 0: return 50.0 if g == 0 else 100.0
    return 100 - 100 / (1 + g / l)

def pct(a, b): return (a - b) / b * 100 if b else 0.0
def price_ago(sym, secs, now):
    h = hist.get(sym)
    if not h: return None
    target = now - secs
    if h[0][0] > target + 20: return None   # not enough history yet
    best = None
    for ts, p in h:
        if ts <= target: best = p
        else: break
    return best

def fmt_price(p): return f"{p:.8g}"
def link(sym): return f"https://www.binance.com/en/trade/{sym[:-4]}_USDT"

# ---------- scoring ----------
def label(score): return "🔥 قوية" if score >= 3 else ("🟡 متوسطة" if score == 2 else "⚪ ضعيفة")
def emit(sym, direction, reasons, score, price, btc_note=""):
    c = S["cfg"]; now = time.time()
    if c["paused"] or score < c["min_score"]: return
    if now - last_alert.get(sym, 0) < c["cooldown_min"] * 60: return
    if not DRY and TOKEN and not S["chat_id"]: return   # nobody to send to yet; don't burn the cooldown
    aid = f"{int(now)}{sym}"
    arrow = "📈" if direction == "up" else "📉"
    txt = f"{arrow} {sym[:-4]}/USDT  {fmt_price(price)}\n{label(score)}: " + "، ".join(reasons) + (f"\n{btc_note}" if btc_note else "") + f"\n{link(sym)}"
    kinds = [r.split(":")[0] for r in reasons]
    if send(txt, [{"text": "👍 مفيد", "callback_data": f"fb:{aid}:up"}, {"text": "👎 مش مفيد", "callback_data": f"fb:{aid}:down"}]):
        last_alert[sym] = now
        S["alerts"].append({"id": aid, "sym": sym, "dir": direction, "price": price, "ts": now, "score": score,
                            "kinds": kinds, "fb": None, "r1h": None, "r24h": None})
        save()

def btc_note():
    n = time.time(); p = hist.get("BTCUSDT")
    if not p: return ""
    a = price_ago("BTCUSDT", 3600, n)
    if a and pct(p[-1][1], a) <= -S["cfg"]["btc_drop"]: return "⚠️ البيتكوين نازل بقوة، أغلب العملات ممكن تتبعو"
    return ""

# ---------- scans ----------
def quick_scan(tickers):
    """Every ~30s over ALL USDT coins: price moves."""
    now = time.time(); c = S["cfg"]; cand = {}
    for t in tickers:
        s = t["symbol"]
        if s not in symbols_known: continue
        p = float(t["lastPrice"]); qv = float(t["quoteVolume"])
        if qv < c["min_qvol"]: continue
        reasons = []; d = 0
        for key, secs, nm in (("move1m", 60, "1د"), ("move5m", 300, "5د"), ("move1h", 3600, "ساعة")):
            a = price_ago(s, secs, now)
            if a:
                m = pct(p, a)
                if abs(m) >= c[key]: reasons.append(f"حركة {nm}: {m:+.1f}%"); d += 1 if m > 0 else -1
        if reasons: cand[s] = (reasons, "up" if d >= 0 else "down", p)
    return cand

def deep_scan(tickers, quick):
    """Every ~5min on top-liquidity coins + any quick candidate: volume, breakout, RSI, reversal, hourly trend."""
    c = S["cfg"]; now = time.time()
    liquid = [t for t in tickers if t["symbol"] in symbols_known and float(t["quoteVolume"]) >= c["min_qvol"]]
    liquid.sort(key=lambda t: -float(t["quoteVolume"]))
    names = [t["symbol"] for t in liquid[:c["deep_top"]]]
    for s in quick:
        if s not in names: names.append(s)
    out = {}
    def work(sym):
        try:
            k = get("/api/v3/klines", symbol=sym, interval="15m", limit=100)
        except Exception: return
        if len(k) < 40: return
        closed = k[:-1]; cur = k[-1]
        closes = [float(x[4]) for x in closed] + [float(cur[4])]
        hi = max(float(x[2]) for x in closed[-96:]); lo = min(float(x[3]) for x in closed[-96:])
        vols = [float(x[7]) for x in closed]   # quote volume
        avg = sum(vols[-21:-1]) / 20 if len(vols) >= 21 else 0
        price = closes[-1]; reasons = []; d = 0
        if avg > 0 and vols[-1] / avg >= c["volx"]:
            move = pct(closes[-2], float(closed[-1][1])); reasons.append(f"حجم: {vols[-1]/avg:.1f}x المعتاد"); d += 1 if move >= 0 else -1
        if price > hi: reasons.append("اختراق: أعلى سعر في 24 ساعة"); d += 1
        if price < lo: reasons.append("اختراق: أقل سعر في 24 ساعة"); d -= 1
        r = rsi(closes)
        if r is not None:
            if r <= c["rsi_low"]: reasons.append(f"RSI: {r:.0f} تشبع بيع"); d += 1
            if r >= c["rsi_high"]: reasons.append(f"RSI: {r:.0f} تشبع شراء"); d -= 1
        # reversal: fell >=10% from 24h high, last 2 candles up, RSI still low
        if hi > 0 and pct(min(closes[-8:]), hi) <= -10 and closes[-1] > closes[-2] > closes[-3] and (r or 100) < 45:
            reasons.append("رجوع: نزلت كتير وبدأت ترجع"); d += 1
        out[sym] = (reasons, d, price)
    ths = [threading.Thread(target=work, args=(s,)) for s in names]
    for i in range(0, len(ths), 12):
        for t in ths[i:i + 12]: t.start()
        for t in ths[i:i + 12]: t.join()
    for sym, (reasons, d, price) in out.items():
        q = quick.get(sym)
        allr = (q[0] if q else []) + reasons
        if not allr: continue
        direction = "up" if (d + (1 if q and q[1] == "up" else -1 if q else 0)) >= 0 else "down"
        # score = number of distinct confirmation types: price move, volume, breakout, rsi/reversal, hourly trend
        kinds = {r.split(":")[0] for r in allr}
        score = len(kinds)
        h1 = price_ago(sym, 3600, now)
        if h1 and abs(pct(price, h1)) >= 2 and (pct(price, h1) > 0) == (direction == "up") and "حركة ساعة" not in kinds:
            allr.append(f"اتجاه الساعة: {pct(price,h1):+.1f}%"); score += 1
        if score >= 1: emit(sym, direction, allr, score, price, btc_note())

def update_hist(prices):
    now = time.time()
    for t in prices:
        s = t["symbol"]
        if s not in symbols_known: continue
        h = hist.setdefault(s, deque(maxlen=450)); h.append((now, float(t["price"])))
        while h and now - h[0][0] > 3900: h.popleft()

pump_anchor = {}   # sym -> {"price": last alerted price (high-water mark), "first", "ts", "dir"}
pump_times = {}
glob_times = deque(maxlen=60)
qvol = {}          # sym -> 24h quote volume (USDT), refreshed every ~60s
def fmt_usd(x): return f"${x/1e6:.1f}M" if x >= 1e6 else f"${x/1e3:.0f}K"
def wins(c): return sorted({int(x) for x in str(c["pump_wins"]).replace(" ", "").split(",") if x.isdigit() and int(x) > 0})

def price_windows(h, now, c):
    """Pure. Move from the window low (or high, for down) for each window. Returns list of (win, move, ref)."""
    price = h[-1][1]; out = []
    for w in wins(c):
        pts = [p for ts, p in h if now - ts <= w * 60 + 1]
        if len(pts) < 2: continue
        lo, hi = min(pts), max(pts)
        if pct(price, lo) >= c["pump_pct"]: out.append((w, pct(price, lo), lo))
        elif c["pump_down"] and -pct(price, hi) >= c["pump_pct"]: out.append((w, pct(price, hi), hi))
    return out

def vol_for_window(vols, w):
    """Pure. vols = per-minute quote volume, oldest..newest (last = current minute, already projected). Returns (surge_pct, usd_per_min) or None."""
    recent = vols[-w:]; base = vols[-(w + 20):-w]
    if len(recent) < w or len(base) < 5: return None
    r = sum(recent) / len(recent); b = max(sum(base) / len(base), 1.0)
    return (r / b - 1) * 100, r

def pump_decide(h, vols, now, anchor, c):
    """Pure. Returns (kind, info): kind None | 'first' | 'step'. First = start of a move (price + volume). Step = new high past the last alert (price only)."""
    price = h[-1][1]
    if anchor:
        d = 1 if anchor["dir"] == "up" else -1
        if pct(price, anchor["price"]) * d >= c["pump_step"]:
            return "step", {"price": price, "from_first": pct(price, anchor["first"]), "dir": anchor["dir"]}
        return None, None
    best = None
    for w, move, ref in price_windows(h, now, c):
        if vols is None: return "need_vol", None
        v = vol_for_window(vols, w)
        if not v or v[0] < c["vol_surge_pct"] or v[1] < c["min_1m_usd"]: continue
        if best is None or abs(move) > abs(best["move"]):
            best = {"win": w, "move": move, "ref": ref, "price": price, "surge_pct": v[0], "usd": v[1], "dir": "up" if move > 0 else "down"}
    return ("first", best) if best else (None, None)

def emit_pump(sym, kind, info):
    now = time.time(); c = S["cfg"]
    if not DRY and TOKEN and not S["chat_id"]: return False
    q = pump_times.setdefault(sym, deque(maxlen=20))
    while q and now - q[0] > 60: q.popleft()
    while glob_times and now - glob_times[0] > 60: glob_times.popleft()
    if len(q) >= c["pump_max_per_min"] or len(glob_times) >= 15: return False
    up = info["dir"] == "up"; aid = f"{int(now)}{sym}"
    if kind == "first":
        body = f"{info['move']:+.1f}% في {info['win']}د (من {fmt_price(info['ref'])}) | حجم +{info['surge_pct']:.0f}% | {fmt_usd(info['usd'])}/د"
    else:
        body = f"قمة جديدة: {info['from_first']:+.1f}% من أول تنبيه"
    extra = ("\n✓ " + " | ".join(info["confirm"])) if info.get("confirm") else ""
    txt = f"{'🚀' if up else '🔻'} {sym[:-4]}/USDT {fmt_price(info['price'])}\n{body}{extra}\n{link(sym)}"
    if send(txt, [{"text": "👍", "callback_data": f"fb:{aid}:up"}, {"text": "👎", "callback_data": f"fb:{aid}:down"}]):
        q.append(now); glob_times.append(now)
        if kind == "first": pump_anchor[sym] = {"price": info["price"], "first": info["price"], "ts": now, "dir": info["dir"]}
        else: pump_anchor[sym]["price"] = info["price"]; pump_anchor[sym]["ts"] = now
        S["alerts"].append({"id": aid, "sym": sym, "dir": info["dir"], "price": info["price"], "ts": now, "score": 3, "kinds": ["pump"],
                            "fb": None, "r1h": None, "r24h": None, "msg": kind == "first"})
        save(); return True
    return False

def fetch_vols(sym):
    k = get("/api/v3/klines", symbol=sym, interval="1m", limit=32)
    vols = [float(x[7]) for x in k]
    frac = min(1.0, max(0.0, (time.time() * 1000 - k[-1][0]) / 60000))
    vols[-1] = vols[-1] / max(frac, 0.5)       # project the still-forming minute (at most 2x)
    return vols, [float(x[4]) for x in k], [float(x[2]) for x in k]

def confirmations(sym, info, closes, highs):
    """Optional extra line, never a trigger. Only mentions indicators that AGREE with the alert direction."""
    out = []; up = info["dir"] == "up"; now = time.time()
    r = rsi(closes) if len(closes) >= 15 else None
    if r is not None and ((up and r >= 58) or (not up and r <= 42)): out.append(f"RSI {r:.0f}")
    prior = highs[-31:-1] if up else [float(x) for x in closes[-31:-1]]
    if len(prior) >= 10 and ((up and info["price"] > max(prior)) or (not up and info["price"] < min(prior))):
        out.append("كسر " + ("قمة" if up else "قاع") + " 30د")
    h1 = price_ago(sym, 3600, now)
    if h1:
        m = pct(info["price"], h1)
        if (up and m >= 2) or (not up and m <= -2): out.append(f"اتجاه الساعة {m:+.1f}%")
    return out

def pump_scan():
    c = S["cfg"]
    if c["paused"]: return
    now = time.time()
    for sym, an in list(pump_anchor.items()):
        if now - an["ts"] > c["pump_reset_min"] * 60: del pump_anchor[sym]
    need = []
    for sym, h in hist.items():
        if qvol.get(sym, 0) < c["min_qvol"] or len(h) < 2: continue
        an = pump_anchor.get(sym)
        kind, info = pump_decide(h, None, now, an, c)
        if kind == "step": emit_pump(sym, kind, info)
        elif kind == "need_vol": need.append(sym)
    res = {}
    def work(sym):
        try: res[sym] = fetch_vols(sym)
        except Exception as e: health["last_error"] = f"klines {sym}: {e!r}"
    need = need[:40]
    ths = [threading.Thread(target=work, args=(x,)) for x in need]
    for i in range(0, len(ths), 10):
        for t in ths[i:i + 10]: t.start()
        for t in ths[i:i + 10]: t.join()
    for sym, (vols, closes, highs) in res.items():
        kind, info = pump_decide(hist[sym], vols, now, pump_anchor.get(sym), c)
        if kind == "first":
            try: info["confirm"] = confirmations(sym, info, closes, highs)
            except Exception: info["confirm"] = []
            emit_pump(sym, kind, info)

def seed_hist():
    """After a (re)start, fill the price history with the last hour of 1m closes so the windows work immediately."""
    c = S["cfg"]; names = [s for s in symbols_known if qvol.get(s, 0) >= c["min_qvol"]]
    def work(sym):
        try:
            k = get("/api/v3/klines", symbol=sym, interval="1m", limit=61)
            h = hist.setdefault(sym, deque(maxlen=450))
            if len(h) > 2: return
            pts = [(x[6] / 1000.0, float(x[4])) for x in k[:-1]]
            live = list(h); h.clear(); h.extend(pts); h.extend(live)
        except Exception as e: health["last_error"] = f"seed {sym}: {e!r}"
    ths = [threading.Thread(target=work, args=(s,)) for s in names]
    for i in range(0, len(ths), 12):
        for t in ths[i:i + 12]: t.start()
        for t in ths[i:i + 12]: t.join()

def backtest(sym, hours=16, k=None):
    """Replay real recent 1m klines (closes + volumes) through the same decision function."""
    c = dict(S["cfg"]); k = k or get("/api/v3/klines", symbol=sym, interval="1m", limit=min(1000, hours * 60))
    h = deque(); anchor = None; out = []
    for i, x in enumerate(k):
        t = x[6] / 1000.0; p = float(x[4]); h.append((t, p))
        while h and t - h[0][0] > 3900: h.popleft()
        if anchor and t - anchor["ts"] > c["pump_reset_min"] * 60: anchor = None
        vols = [float(y[7]) for y in k[max(0, i - 31):i + 1]]
        kind, info = pump_decide(h, vols, t, anchor, c)
        if kind == "first": anchor = {"price": p, "first": p, "ts": t, "dir": info["dir"]}; out.append((t, kind, p, info))
        elif kind == "step": anchor["price"] = p; anchor["ts"] = t; out.append((t, kind, p, info))
    return out, k

def check_listings():
    global symbols_known
    try: new = usdt_symbols()
    except Exception: return
    if symbols_known and S["cfg"]["new_listings"] and not S["cfg"]["paused"]:
        for s in sorted(new - symbols_known):
            send(f"🆕 عملة جديدة على Binance: {s[:-4]}/USDT\n{link(s)}")
    symbols_known = new

def btc_guard():
    c = S["cfg"]; now = time.time()
    h = hist.get("BTCUSDT")
    if not h or c["paused"] or now - health["last_btc_warn"] < 7200: return
    a = price_ago("BTCUSDT", 3600, now)
    if a and pct(h[-1][1], a) <= -c["btc_drop"]:
        health["last_btc_warn"] = now
        send(f"⚠️ البيتكوين نزل {pct(h[-1][1], a):.1f}% في آخر ساعة. أغلب العملات غالباً بتتبعو، انتبهي.")

def follow_up():
    """After 1h and 24h tell her whether the alert direction was right."""
    now = time.time(); changed = False
    for a in S["alerts"]:
        for key, secs in (("r1h", 3600), ("r24h", 86400)):
            if a[key] is None and now - a["ts"] >= secs:
                p = hist.get(a["sym"]); 
                if not p: continue
                m = pct(p[-1][1], a["price"]); ok = (m > 0) == (a["dir"] == "up")
                a[key] = {"move": round(m, 2), "ok": ok}; changed = True
                st = S["stats"].setdefault("types", {})
                for k in set(a["kinds"]):
                    e = st.setdefault(k, {"n": 0, "ok": 0}); 
                    if key == "r1h": e["n"] += 1; e["ok"] += ok
                if a.get("msg", True) and (key == "r1h" or abs(m) >= 3):
                    send(f"{'✅' if ok else '❌'} متابعة {a['sym'][:-4]} بعد {'ساعة' if key=='r1h' else 'يوم'}: {m:+.1f}% ({'كان صح' if ok else 'كان غلط'})")
    if changed: save()

# ---------- commands ----------
HELP = ("الأوامر:\n/status حالة البوت\n/settings الإعدادات\n/set <اسم> <قيمة> مثال: /set move1m 3\n"
        "/mode strong (قوية بس) أو /mode all\n/pause و /resume\n/test تنبيه تجريبي للتأكد إنو بيوصل\n/stats أداء التنبيهات (والضبط التلقائي من تقييمك)\n/reset رجوع للإعدادات الأصلية")
def top_mover():
    now = time.time(); best = None
    for sym, h in hist.items():
        a = price_ago(sym, 300, now)
        if a and h:
            m = pct(h[-1][1], a)
            if best is None or abs(m) > abs(best[1]): best = (sym, m)
    return f"{best[0][:-4]} {best[1]:+.2f}%" if best else "لسه بجمع بيانات"

def handle(msg):
    txt = (msg.get("text") or "").strip(); cid = str(msg["chat"]["id"])
    if not S["chat_id"] and txt.startswith("/start"):
        S["chat_id"] = cid; save()
    if cid != str(S["chat_id"]): return          # owner only
    c = S["cfg"]; parts = txt.split(); cmd = parts[0].split("@")[0].lower() if parts else ""
    if cmd in ("/start", "/help"): send("أهلاً. البوت شغال ويراقب Binance، تنبيهات بس بدون تداول.\n" + HELP)
    elif cmd == "/status":
        up = int((time.time() - health["started"]) / 60)
        send(f"{'⏸ موقوف' if c['paused'] else '▶️ شغال'} | عملات تحت المراقبة: {len(symbols_known)} | مدة التشغيل: {up} دقيقة\nآخر اتصال ناجح: {int(time.time()-health['last_ok']) if health['last_ok'] else '-'} ثانية\nتنبيهات وصلت فعلاً: {len(S['alerts'])} | رسائل فشلت: {health['failed']} | سعر: +{c['pump_pct']}% خلال {c['pump_wins']} دقيقة | حجم +{c['vol_surge_pct']:.0f}% | ${c['min_1m_usd']:,.0f}/د | خطوة {c['pump_step']}% | حد السيولة ${c['min_qvol']:,.0f}\nأكبر حركة 5د حالياً: {top_mover()}" + (f"\nآخر خطأ: {health['last_error']}" if health['last_error'] else ""))
    elif cmd == "/test":
        ok = send("🧪 تنبيه تجريبي: BTC/USDT\n🔥 قوية: حجم: 5x المعتاد، اختراق\nلو وصلتك الرسالة دي والأزرار، التنبيهات بتشتغل.", [{"text": "👍 مفيد", "callback_data": "fb:test:up"}, {"text": "👎 مش مفيد", "callback_data": "fb:test:down"}])
        if not ok: print("test failed")
    elif cmd == "/settings": send("\n".join(f"{k} = {v}" for k, v in c.items()))
    elif cmd == "/pause": c["paused"] = True; save(); send("تم الإيقاف المؤقت.")
    elif cmd == "/resume": c["paused"] = False; save(); send("رجع يشتغل.")
    elif cmd == "/mode" and len(parts) > 1 and parts[1] in ("strong", "all"):
        c["min_score"] = 3 if parts[1] == "strong" else 1; last_alert.clear(); pump_anchor.clear(); save(); send("تمام: " + ("القوية بس" if parts[1] == "strong" else "كل التنبيهات"))
    elif cmd == "/reset": S["cfg"] = dict(DEFAULTS); last_alert.clear(); save(); send("رجعت الإعدادات الأصلية.")
    elif cmd == "/set" and len(parts) == 3 and parts[1] in DEFAULTS:
        try:
            v = type(DEFAULTS[parts[1]])(parts[2] if not isinstance(DEFAULTS[parts[1]], bool) else parts[2].lower() in ("1", "true", "yes"))
            c[parts[1]] = v; last_alert.clear(); pump_anchor.clear(); save(); send(f"{parts[1]} = {v}")
        except Exception: send("قيمة غير صحيحة.")
    elif cmd == "/stats":
        al = S["alerts"]; ok1 = [a for a in al if a["r1h"]]; fb = [a for a in al if a["fb"]]
        lines = [f"تنبيهات: {len(al)} | اتتابعت بعد ساعة: {len(ok1)} | صح: {sum(a['r1h']['ok'] for a in ok1)}",
                 f"تقييمك: 👍 {sum(a['fb']=='up' for a in fb)}  👎 {sum(a['fb']=='down' for a in fb)}"]
        for k, e in S["stats"].get("types", {}).items(): lines.append(f"{k}: {e['ok']}/{e['n']} صح بعد ساعة")
        send("\n".join(lines))
    else: send(HELP)

KIND2KEY = {"حركة 1د": "move1m", "حركة 5د": "move5m", "حركة ساعة": "move1h", "حجم": "volx"}
def autotune(kinds):
    """Every 5 thumbs on a signal type: mostly 👎 -> make it stricter (+15%, max 2x default); mostly 👍 -> a bit looser (-5%, min 0.6x)."""
    fb = S["stats"].setdefault("fb", {}); c = S["cfg"]
    for k in set(kinds):
        e = fb.setdefault(k, {"up": 0, "down": 0, "since_up": 0, "since_down": 0})
        if e["since_up"] + e["since_down"] < 5: continue
        up, down = e["since_up"], e["since_down"]; e["since_up"] = e["since_down"] = 0
        key = KIND2KEY.get(k); rsi_kind = k == "RSI"
        if not key and not rsi_kind: continue
        stricter = down / (up + down) >= 0.6; looser = up / (up + down) >= 0.8
        if not (stricter or looser): continue
        if rsi_kind:
            c["rsi_low"] = round(max(10.0, min(DEFAULTS["rsi_low"] + 10, c["rsi_low"] + (-2 if stricter else 1))), 1)
            c["rsi_high"] = round(min(90.0, max(DEFAULTS["rsi_high"] - 10, c["rsi_high"] + (2 if stricter else -1))), 1)
            send(f"🔧 ضبطت RSI حسب تقييمك: {c['rsi_low']} / {c['rsi_high']}")
        else:
            d = DEFAULTS[key]; new = c[key] * (1.15 if stricter else 0.95)
            c[key] = round(max(d * 0.6, min(d * 2, new)), 2)
            send(f"🔧 ضبطت حد '{k}' حسب تقييمك: {c[key]}")
    save()

def callback(cb):
    if str(cb["message"]["chat"]["id"]) != str(S["chat_id"]): return
    _, aid, val = cb["data"].split(":", 2)
    if aid == "test":
        try: tg("answerCallbackQuery", callback_query_id=cb["id"], text="الأزرار شغالة ✅")
        except Exception: pass
        return
    for a in S["alerts"]:
        if a["id"] == aid and a["fb"] is None:
            a["fb"] = val
            for k in set(a["kinds"]):
                e = S["stats"].setdefault("fb", {}).setdefault(k, {"up": 0, "down": 0, "since_up": 0, "since_down": 0})
                e[val] += 1; e["since_" + val] += 1
            autotune(a["kinds"])
    save()
    try: tg("answerCallbackQuery", callback_query_id=cb["id"], text="تم، شكراً")
    except Exception: pass

def poll_telegram():
    while True:
        try:
            r = tg("getUpdates", offset=S["offset"] + 1, timeout=30, allowed_updates=["message", "callback_query"])
            for u in r.get("result", []):
                S["offset"] = u["update_id"]
                if "message" in u: handle(u["message"])
                elif "callback_query" in u: callback(u["callback_query"])
            if r.get("result"): save()
        except Exception as e:
            print("poll err", e); time.sleep(5)

def cycle():
    c = S["cfg"]
    try:
        prices = get("/api/v3/ticker/price")
        health["last_ok"] = time.time()
        if health["alerted"]: send("✅ رجع الاتصال بـBinance."); health["alerted"] = False
        health["fails"] = 0
        update_hist(prices)
        if time.time() - health.get("last_24", 0) >= 60 or not qvol:
            health["last_24"] = time.time()
            health["t24"] = get("/api/v3/ticker/24hr")
            for t in health["t24"]: qvol[t["symbol"]] = float(t["quoteVolume"])
        if not health.get("seeded") and qvol:
            health["seeded"] = True; seed_hist()
        pump_scan()
        if c["legacy_signals"]:
            tk = [{"symbol": s, "lastPrice": h[-1][1], "quoteVolume": qvol.get(s, 0)} for s, h in hist.items() if h]
            quick = quick_scan(tk)
            if time.time() - health.get("last_deep", 0) >= c["deep_every"]:
                health["last_deep"] = time.time(); deep_scan(tk, quick)
            else:
                for s, (rs, d, p) in quick.items():
                    if len(rs) >= 2 or c["min_score"] <= 1: emit(s, d, rs, len(rs), p, btc_note())
        btc_guard(); follow_up()
        if time.time() - health.setdefault("last_list", time.time()) > 3600: check_listings(); health["last_list"] = time.time()
    except Exception as e:
        health["fails"] += 1; health["last_error"] = repr(e); print("loop err", repr(e))
        if health["fails"] >= 5 and not health["alerted"]:
            health["alerted"] = True; send("🚨 البوت ما قادر يتصل بـBinance (5 محاولات فاشلة). بحاول تاني.")

# ---------- main ----------
def main():
    global DRY
    ap = argparse.ArgumentParser(); ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--seconds", type=int, default=0)
    ap.add_argument("--backtest", help="e.g. ZECUSDT: replay last hours of real 1m data"); ap.add_argument("--test-thresholds", action="store_true", help="very low thresholds, to prove alerts fire")
    a = ap.parse_args(); DRY = a.dry_run
    load()
    if a.backtest:
        out, k = backtest(a.backtest.upper())
        lo = min(float(x[3]) for x in k); hi = max(float(x[2]) for x in k)
        print(f"{a.backtest}: {len(k)} candles, range {lo} - {hi}")
        for t, kind, p, info in out:
            print(time.strftime("%H:%M", time.localtime(t)), kind, fmt_price(p), (f"{info['move']:+.1f}% in {info['win']}m, vol +{info['surge_pct']:.0f}%, ${info['usd']:,.0f}/min" if kind == "first" else f"{info['from_first']:+.1f}% from first"))
        print("alerts:", len(out)); return
    if a.test_thresholds: S["cfg"].update(pump_pct=0.3, pump_step=0.2, vol_surge_pct=20, min_1m_usd=1000, min_qvol=1_000_000, legacy_signals=True, move1m=0.15, move5m=0.3, move1h=0.5, volx=1.5, min_score=1, cooldown_min=1, deep_every=60, deep_top=40)
    if not DRY and not TOKEN: sys.exit("Set TELEGRAM_BOT_TOKEN (or use --dry-run)")
    if not DRY: threading.Thread(target=poll_telegram, daemon=True).start()
    check_listings(); send("✅ البوت اشتغل ويراقب Binance. اكتبي /help للأوامر.") if S["chat_id"] or DRY else print("Waiting for /start in Telegram...")
    t0 = time.time()
    while True:
        loop = time.time(); cycle()
        if a.seconds and time.time() - t0 > a.seconds: break
        time.sleep(max(1, S["cfg"]["scan_every"] - (time.time() - loop)))
    save(); print("done; alerts:", len(S["alerts"]), "symbols:", len(symbols_known))
if __name__ == "__main__": main()
