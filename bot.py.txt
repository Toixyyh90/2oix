#!/usr/bin/env python3
"""Binance opportunity scanner -> Telegram alerts. ALERTS ONLY. No trading, no Binance keys.
Env: TELEGRAM_BOT_TOKEN (required unless --dry-run), TELEGRAM_CHAT_ID (optional; if empty, first /start locks the bot to that chat).
"""
import os, sys, time, json, threading, argparse, traceback
from collections import deque
import requests

BASE = "https://data-api.binance.vision"   # public market data, no key, works from most hosts
STATE_FILE = os.environ.get("STATE_FILE", "state.json")
DEFAULTS = {
    "move1m": 2.0, "move5m": 4.0, "move1h": 8.0,   # % price move thresholds
    "volx": 4.0,            # volume spike multiple vs 20-candle average (15m candles)
    "rsi_low": 25.0, "rsi_high": 75.0,
    "min_qvol": 2_000_000.0,  # ignore coins with 24h volume (USDT) below this
    "cooldown_min": 60,     # same coin no more than once per this many minutes
    "min_score": 2,         # 1 weak, 2 medium, 3 strong. mode "strong" = 3
    "btc_drop": 3.0,        # BTC 1h drop % that triggers a market warning
    "scan_every": 30, "deep_every": 300, "deep_top": 150,
    "paused": False, "new_listings": True,
}
LOCK = threading.Lock()
S = {"cfg": dict(DEFAULTS), "chat_id": os.environ.get("TELEGRAM_CHAT_ID", ""), "alerts": [], "stats": {}, "offset": 0}
DRY = False
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
hist = {}            # symbol -> deque[(ts, price)]
last_alert = {}      # symbol -> ts
symbols_known = set()
health = {"fails": 0, "alerted": False, "last_ok": 0, "last_btc_warn": 0, "started": time.time()}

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
    if DRY or not TOKEN:
        print("\n[ALERT]", text, "\n", buttons or ""); return
    if not S["chat_id"]: return
    p = {"chat_id": S["chat_id"], "text": text, "disable_web_page_preview": True}
    if buttons: p["reply_markup"] = {"inline_keyboard": [buttons]}
    try: tg("sendMessage", **p)
    except Exception as e: print("tg send fail", e)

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
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)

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
    last_alert[sym] = now
    aid = f"{int(now)}{sym}"
    arrow = "📈" if direction == "up" else "📉"
    txt = f"{arrow} {sym[:-4]}/USDT  {fmt_price(price)}\n{label(score)}: " + "، ".join(reasons) + (f"\n{btc_note}" if btc_note else "") + f"\n{link(sym)}"
    kinds = [r.split(":")[0] for r in reasons]
    S["alerts"].append({"id": aid, "sym": sym, "dir": direction, "price": price, "ts": now, "score": score,
                        "kinds": kinds, "fb": None, "r1h": None, "r24h": None})
    send(txt, [{"text": "👍 مفيد", "callback_data": f"fb:{aid}:up"}, {"text": "👎 مش مفيد", "callback_data": f"fb:{aid}:down"}])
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
        h = hist.setdefault(s, deque(maxlen=200)); h.append((now, p))
        while h and now - h[0][0] > 3900: h.popleft()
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
                if key == "r1h" or abs(m) >= 3:
                    send(f"{'✅' if ok else '❌'} متابعة {a['sym'][:-4]} بعد {'ساعة' if key=='r1h' else 'يوم'}: {m:+.1f}% ({'كان صح' if ok else 'كان غلط'})")
    if changed: save()

# ---------- commands ----------
HELP = ("الأوامر:\n/status حالة البوت\n/settings الإعدادات\n/set <اسم> <قيمة> مثال: /set move1m 3\n"
        "/mode strong (قوية بس) أو /mode all\n/pause و /resume\n/stats أداء التنبيهات (والضبط التلقائي من تقييمك)\n/reset رجوع للإعدادات الأصلية")
def handle(msg):
    txt = (msg.get("text") or "").strip(); cid = str(msg["chat"]["id"])
    if not S["chat_id"] and txt.startswith("/start"):
        S["chat_id"] = cid; save()
    if cid != str(S["chat_id"]): return          # owner only
    c = S["cfg"]; parts = txt.split(); cmd = parts[0].split("@")[0].lower() if parts else ""
    if cmd in ("/start", "/help"): send("أهلاً. البوت شغال ويراقب Binance، تنبيهات بس بدون تداول.\n" + HELP)
    elif cmd == "/status":
        up = int((time.time() - health["started"]) / 60)
        send(f"{'⏸ موقوف' if c['paused'] else '▶️ شغال'} | عملات تحت المراقبة: {len(symbols_known)} | مدة التشغيل: {up} دقيقة\nآخر اتصال ناجح: {int(time.time()-health['last_ok']) if health['last_ok'] else '-'} ثانية\nتنبيهات مرسلة: {len(S['alerts'])} | أقل درجة: {c['min_score']}")
    elif cmd == "/settings": send("\n".join(f"{k} = {v}" for k, v in c.items()))
    elif cmd == "/pause": c["paused"] = True; save(); send("تم الإيقاف المؤقت.")
    elif cmd == "/resume": c["paused"] = False; save(); send("رجع يشتغل.")
    elif cmd == "/mode" and len(parts) > 1 and parts[1] in ("strong", "all"):
        c["min_score"] = 3 if parts[1] == "strong" else 1; save(); send("تمام: " + ("القوية بس" if parts[1] == "strong" else "كل التنبيهات"))
    elif cmd == "/reset": S["cfg"] = dict(DEFAULTS); save(); send("رجعت الإعدادات الأصلية.")
    elif cmd == "/set" and len(parts) == 3 and parts[1] in DEFAULTS:
        try:
            v = type(DEFAULTS[parts[1]])(parts[2] if not isinstance(DEFAULTS[parts[1]], bool) else parts[2].lower() in ("1", "true", "yes"))
            c[parts[1]] = v; save(); send(f"{parts[1]} = {v}")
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
        tickers = get("/api/v3/ticker/24hr")
        health["last_ok"] = time.time()
        if health["alerted"]: send("✅ رجع الاتصال بـBinance."); health["alerted"] = False
        health["fails"] = 0
        quick = quick_scan(tickers)
        if time.time() - health.get("last_deep", 0) >= c["deep_every"]:
            health["last_deep"] = time.time(); deep_scan(tickers, quick)
        else:
            for s, (rs, d, p) in quick.items():
                if len(rs) >= 2 or c["min_score"] <= 1: emit(s, d, rs, len(rs), p, btc_note())
        btc_guard(); follow_up()
        if time.time() - health.setdefault("last_list", time.time()) > 3600: check_listings(); health["last_list"] = time.time()
    except Exception as e:
        health["fails"] += 1; print("loop err", repr(e))
        if health["fails"] >= 5 and not health["alerted"]:
            health["alerted"] = True; send("🚨 البوت ما قادر يتصل بـBinance (5 محاولات فاشلة). بحاول تاني.")

# ---------- main ----------
def main():
    global DRY
    ap = argparse.ArgumentParser(); ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--seconds", type=int, default=0)
    ap.add_argument("--test-thresholds", action="store_true", help="very low thresholds, to prove alerts fire")
    a = ap.parse_args(); DRY = a.dry_run
    load()
    if a.test_thresholds: S["cfg"].update(move1m=0.15, move5m=0.3, move1h=0.5, volx=1.5, min_score=1, cooldown_min=1, scan_every=10, deep_every=60, deep_top=40)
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
