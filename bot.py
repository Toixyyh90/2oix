#!/usr/bin/env python3
"""Binance opportunity scanner -> Telegram alerts. ALERTS ONLY. No trading, no Binance keys.
Env: TELEGRAM_BOT_TOKEN (required unless --dry-run), TELEGRAM_CHAT_ID (optional; if empty, first /start locks the bot to that chat).

v7.6 (Dec 7, all measured Nov 23 - Dec 5 on real Binance data, 140 symbols, trained + held-out test):
- Detection trigger retuned: +2.0% from the window low AND +200% volume surge (was +3.0%/+100%).
  Out-of-sample: early runner catch 19 vs 10, train PF 2.00 / test 1.67, 7.1 alerts/day. A persisted
  cfg with the old defaults is migrated on load; custom /set values are respected.
- Crash mode: BTC 24h change <= -3% silences pump alerts (crash-day flood is dead-cat traps, PF 0.46),
  lifting early only on a REAL recovery: BTC +2.5% off its 24h low AND a +1% hour (measured PF 7.3;
  weaker lift rules lost at PF 0.23). One-line Telegram notice per transition. Same rule as MV2 v2.5.2.
- Earliness line on every first up alert: gain off the 6h base, age of the move, room to the 24h high.
- Type label on every first up alert: ⚡ انفجار من سكون (huge inflow into a calm coin) or 🔄 ارتداد بعد
  هبوط (still >=4% below the 1h high). Replaces the old 🔥 marker: it needed h1>=7 AND RSI>=75, so it
  fired at ~+9.9% into the move (late by construction) and was not predictive (PF 1.13 vs 1.27 base).
  The ⚡ label fires at ~+5% and separates much better (train PF 6.1 / test PF 1.74 vs 0.85 rest).
  The bounce type is a LABEL, not a block: on normal days it is profitable (PF 1.89, n=14).

v7.7 (Dec 7, direct user instruction): liquidity floor min_qvol lowered $2M -> $600k. Scan universe
grows 106 -> 206 USDT pairs. Measured on the last 24h (v7.6 trigger, minute-close replay): the band
adds ~6 sent alerts/day on top of ~3 from the $2M+ set, and the band alerts were the stronger ones
(THE +9% str8, AI +6.9% str7, OSMO +6.3% str7). No steady-state rate-limit effect (klines are fetched
only for coins whose price window already triggered, capped 40/cycle); restart seeding is a one-time
burst of ~206 requests instead of ~106. Persisted cfg with the old floor migrates on load.
- Score relabeled استمرارية (continuation): it measures P(+3% in 1h), not opportunity size, and it is
  not monotonic (str 8 = crash-day dead cats, bucket PF 0.02). The >=5 cutoff stays validated.

v8.3 (Dec 10, user instruction: "التنبيهات الحالية كويسة، انا عايز الى جانبها تنبيهات وقوائم مراقبة ابكر"):
- NEW ⏱ EARLY LINE (ignition): a second alert channel that fires on the first minute a coin ignites -
  not on the quiet before it (that is 🎯) and not on the continuation (that is 🚀). Rule, fixed before
  any test: a CLOSED 1m candle up >= 3.0% on >= 3x the median volume of the previous 60 minutes, with
  >= $50k traded in that minute; one alert per coin per 60 min; silenced when BTC is down more than 3%
  on the day. Pre-filtered from the existing 10-second tick history (>= 2.5% up in 60s), so it costs a
  handful of klines calls per minute, not one per coin.
  Exam, one pass, Mar 1 - May 31 (92 days, 32 liquid pairs): 53 alerts = 0.6/day per 32 pairs, 81% of
  them landed in the top 10% of coins by next-2h move (null = 10%), 66% in the top 5%, median next-2h
  max move +4.6%. Same metric in the Nov 25 - Dec 9 window: 65% top-10% on 220 pairs. It did not decay.
  Limits of that evidence: 32 pairs in the exam, n=53, and the percentile is measured inside a 32-coin
  cross-section there versus 220 in November.
  Labelled ⏱ بدري and sent as its own message, so it is never confused with 🚀 or 🎯.
  Volume ceiling: 3/hour, 15/day, own counters, persisted. /set ign_on 0 or /ign turns it off.
  Alerts only: no entry, no execution, no order, no position anywhere in this file.
- Everything in v8.2 is included unchanged (watchlist gate, state persistence, dead-bounce window).

v8.2 (Dec 10, user approval: "how do we catch a coin from the start of its rise"):
- FIX: the dead-bounce guard now measures the window it was designed for. It used the last 61
  entries of the 10-second price history, which is ~10 minutes at steady state (and ~60 minutes
  only just after a restart, when the history is seeded from 1m closes), so the -4%/40% thresholds
  were applied to a window they were never measured on. dd60/rec/upm/c1h now come from the real
  1-minute klines already fetched for the volume check (limit raised 32 -> 62, no extra HTTP call).
  Re-checked on the 15-day alert set: on the corrected window the guard fires on 8 of the 148 alerts
  that reach it (5%) instead of ~15%, and its evidence is thin (train: 5 blocked, 0 reached +3%;
  test: 3 blocked, 2 reached +3%). Thresholds left unchanged, nothing tightened.
- FIX: the 🎯 watchlist scanner has its own gate again (cfg pre_min_strength, default 1). It was
  sharing the 🚀 gate of min_strength=5, but its strength is round(band +3%/1h rate / 10) which is
  1 or 2 in every band, so no 🎯 alert could ever be sent. Its message now also prints the raw
  probability. Set pre_min_strength 2 to receive only the strongest band.
- 🎯 gate and volume retuned with the same data, because fixing the gate alone would have flooded:
  pre_min_p 0.14 -> 0.30, pre_max_per_hour 4 -> 1, new pre_max_per_day 10 (UTC day, persisted).
  Replay of the real pre_scan + emit_pre on 235 pairs x 14.6 days (Nov 25 - Dec 9, 5m klines):
  old settings 45.9 alerts/day; new settings 9.9/day, 27.1% reach +3% within 1h (n=144) vs 1.6% for
  any quiet coin, median 19 min to +3%, median dip before the hit -0.9%. Out of sample (Oct 1-11,
  the 60 most liquid pairs): any flat coin 0.8% reaches +3%/1h, the model at p>=0.30 16.2% (n=74),
  but only ~1-2 alerts/day because the probability scale itself is miscalibrated out of sample -
  treat 27% as optimistic (the fit window is the window the model was fitted on) and +5%/2h ~25% as
  the number that held in both windows.
- State survives restarts: STATE_FILE now defaults to $RAILWAY_VOLUME_MOUNT_PATH/state.json when a
  volume is mounted, and the per-coin anchors, knife blocks and legacy cooldowns are written to the
  state file instead of living only in memory. A boot counter is logged and reported in Telegram on
  every start, together with whether the state file is on persistent storage.
- Nothing else changes: same trigger, same guards, same strength model, same rank, same message
  format for 🚀 alerts.

v8.1 (Dec 9, user approval): NEW RANK for 🚀 first alerts, ordered by how far the coin already moved in the last 15
minutes ("move-so-far", % above the lowest 1m close of the last 15 minutes). TRIGGER, GUARDS, LIQUIDITY, STEP ALERTS AND
THE OLD STRENGTH GATE ARE UNCHANGED: the same alerts are sent as in v8.0. What changes: the message shows a new
⭐ rank 1-10 with its own historical hit rates (the old continuation stars are kept as a small second number).
Measured on 7+ months of Binance 1m data (replay of this bot's alerts, strength>=5, 7,411 alerts, hit = max high in the
next 60 min vs the alert price). Hit +10% by rank 2..10 (pooled): 6, 9, 13, 17, 19, 28, 29, 36, 45 %. Ranking power for
+10% (AUC, 0.5 = nothing): new rank 0.67 / 0.70 / 0.64 vs old strength 0.57 / 0.62 / 0.57 on Jun-Aug (fit) / Sep-Dec (test)
/ Mar-May (exam, one pass). At about the same alert volume (~13 per day) a rank>=6 cutoff hit +10% 24.8 / 24.9 / 26.3 %
vs old strength>=6 22.0 / 22.0 / 24.7 %. Gain is about +2 to +3 points, not a big jump. Caveats: a big move-so-far also means
a worse entry price (the 60-min hit rate is measured from the alert price, no spread or fill costs), and the data has no real
order-book spread. cfg rank_min (default 0 = off) optionally hides alerts below that rank; /set rank_min 6 to try it.
The webhook payload to MV2/MV3 keeps the OLD strength and adds "rank" and "move15" keys; nothing there changes.

v8.0 (Dec 9, user approval): falling-now guard. Up first-alerts are skipped (logged as pump-blocked, 15-min
per-coin cooldown like the knife guard) when price is down more than cfg fall1h (-2.0%) vs 1 hour ago.
Pump-then-pullback alerts (e.g. +30% in 24h then a pullback that re-ignites) are NOT touched: that bucket was
the best in the data (31 alerts, 71% winners, avg +1.45%). Study (507 alerts, Nov 25-Dec 7): rule cuts 88
alerts (17%), cut set averages -2.6% per trade, loses only 1 winner >+5%, same sign in train and test.
Caveat: value is concentrated in the falling-market week; selection check, not independent validation.
/set-style change: cfg fall1h, 0 turns it off.

v7.9 (Dec 8): webhook fan-out. MV2_WEBHOOK now takes comma-separated URLs so the same alert reaches
MV2 and MV3 at once (e.g. https://mv2.../alert/aaa,https://mv3.../alert/bbb). No behavior change with a
single URL.

v7.8 (Dec 7, user instruction after the TSLAB wick): falling-knife guard on up first-alerts, plus
price-action feature logging on every pump decision for offline learning. Two independent tripwires,
either one blocks (never blocks 'down' or 'step' alerts; 15-min per-coin cooldown, no anchor set, so a
genuine recovery can still alert later):
- RSI(14, 1m) <= knife_rsi at trigger: 7 historical cases, 0 reached +3% within 1h (mean -15%).
- Still <= knife_dd% under the 60m close high AND recovered <= knife_rec of the dump range (dead
  bounce, no upside structure): 8 historical cases, 1/8 reached +3% vs 70% base; exit-sim PF 0.52;
  removing them lifts normal-day PF 1.19 -> 1.28. TSLAB Dec 7: dd -7.8%, rec 0.28 -> blocked.
Every first-alert decision (sent or blocked) now logs its features (move, surge, usd, rsi, brk, h1,
dd60, rec, upm) into the alert ledger; blocked alerts are recorded as kinds ["pump-blocked"] with the
reason and get r1h outcomes from the existing updater -> the learning dataset builds itself.
"""
import os, sys, time, json, math, threading, argparse, traceback, collections
from collections import deque
import requests

BASE = "https://data-api.binance.vision"   # public market data, no key, works from most hosts
VOLUME = (os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") or "").rstrip("/")
# v8.2: default the state file onto the mounted volume when there is one, so settings, the alert
# ledger and the cooldowns survive a redeploy. An explicit STATE_FILE still wins.
STATE_FILE = os.environ.get("STATE_FILE") or ((VOLUME + "/state.json") if VOLUME else "state.json")

def state_persistent():
    """True when the state file lives on the mounted volume (so it survives redeploys)."""
    try:
        return bool(VOLUME) and os.path.abspath(STATE_FILE).startswith(os.path.abspath(VOLUME))
    except Exception:
        return False
DEFAULTS = {
    "move1m": 2.0, "move5m": 4.0, "move1h": 8.0,   # % price move thresholds
    "volx": 4.0,            # volume spike multiple vs 20-candle average (15m candles)
    "rsi_low": 25.0, "rsi_high": 75.0,
    "min_qvol": 600_000.0,    # v7.7: liquidity floor lowered from $2M (user instruction Dec 7) - first legs start in this band
                              # (measured on the last 24h: the band adds ~6 sent alerts/day vs ~3 from the $2M+ set)
    "pump_pct": 2.0, "pump_wins": "1,3,5,10",   # v7.6: first alert at +2% from the window low (was +3%) - earlier, 2x early runner catch
    "vol_surge_pct": 200.0,       # v7.6: but only on a +200% volume surge (was +100%) - the strictness that keeps the faster trigger clean
    "min_1m_usd": 50_000.0,       # minimum dollar volume per minute
    "pump_step": 3.0,             # after the first alert: another alert only on a NEW HIGH at least this % above the last alert
    "pump_reset_min": 120,        # minutes without alerts before the coin can start a fresh "first" alert
    "rsi_warn": 80.0,            # 🚀 alerts: warn when 1m RSI is at/above this (0 = off). Does not change the trigger.
    "explosive_calm": 1.5,   # ⚡ انفجار من سكون: prior-hour volume <= this x the coin's median hour (calm) ...
    "explosive_surge": 400.0,#   ... AND minute volume surge >= +this % (huge inflow) AND RSI >= 60.
                             # Measured: train PF 6.1 / test PF 1.74 vs 0.85 rest; fires ~5% into the move,
                             # twice as early as the retired 🔥 (h1>=7+RSI>=75: PF 1.13, fired at +9.9% - late by construction).
    "knife_rsi": 25.0,         # v7.8 knife guard 1: 1m RSI at/below this at trigger = falling knife. 7 cases, 0/7 reached +3% in 1h.
    "knife_dd": -4.0,          # v7.8 knife guard 2: still this % under the 60m close high ...
    "fall1h": -2.0,            # v8.0 falling-now guard: block up first-alerts when the coin is DOWN more than this % vs 1h ago (0 = off).
                               #   Dec 9 study, 507 alerts: cut set 88 alerts (17%), avg -2.6%/trade, only 1 winner >+5% lost, same sign train+test.
    "rank_min": 0,             # v8.1: hide 🚀 first alerts with move-so-far rank below this (0 = off, same alerts as v8.0). 6 = about 13 alerts/day.
    "knife_rec": 0.40,         #   ... and recovered at most this fraction of the dump range. 8 cases, 1/8 reached +3% (base 70%), exit-sim PF 0.52.
    # v8.2: 🎯 has its own minimum strength (pre_min_strength); the 🚀 min_strength gate no longer applies to it
    # v8.2: 🎯 now has its own scale and gate, and a volume ceiling that matches "few and big".
    #   Gate 0.30 = the level that still held up out of sample (Oct 1-11: 16.2% reach +3%/1h vs 0.8% for any quiet coin).
    #   Ceiling 1/hour + 10/day: with the old 4/hour the same data produced ~46 alerts/day.
    "pre_on": True, "pre_min_p": 0.30, "pre_min_strength": 1, "pre_every": 120, "pre_top": 150, "pre_cooldown_min": 180,
    "pre_max_per_hour": 1, "pre_max_per_day": 10, "pre_futures": True,
    # v8.3 ⏱ early line (ignition): the first minute of a real move. Exam numbers in the header.
    "ign_on": 1, "ign_move": 3.0, "ign_volx": 3.0, "ign_min_usd": 50_000.0, "ign_every": 60,
    "ign_prefilter": 2.5, "ign_cooldown_min": 60, "ign_max_per_hour": 3, "ign_max_per_day": 15,
    "ign_max_scan": 20, "ign_skip_pump_min": 30,
    "pump_max_per_min": 2, "pump_down": False, "legacy_signals": False,
    "min_strength": 5,      # strict: no alert of any type with ⭐ strength below this is sent (1-10, both 🚀 and 🎯)
    "cooldown_min": 60,     # same coin no more than once per this many minutes
    "min_score": 2,         # 1 weak, 2 medium, 3 strong. mode "strong" = 3
    "btc_drop": 3.0,        # BTC 1h drop % that triggers a market warning
    "scan_every": 10, "deep_every": 300, "deep_top": 150,
    "crash_mode": True,          # v7.6: silence pump alerts while BTC 24h change <= crash_btc24 ...
    "crash_btc24": -3.0,         #   ... (dead-cat trap flood: ~20 alerts/day, bucket PF 0.46) ...
    "crash_rec_bounce": 2.5,     #   ... lifting early on a REAL recovery: +this % off the 24h low ...
    "crash_rec_1h": 1.0,         #   ... AND a >= this % hour (measured: PF 7.3; weaker lifts lost, PF 0.23)
    "paused": False, "new_listings": True,
}
# ---------- calibrated rating models (fitted on real Binance data, embedded) ----------
# 🚀 model: logistic on 176 real first-alerts (10 days, ~139 liquid coins). Features:
# [move %, volume surge x100, log10($/min), RSI/100, 30min breakout 0/1, 1h change %].
# Outcome: price reached +3% above the alert within 1h. Test AUC ~0.68-0.77 (small sample, honest range).
PUMP_MU = [4.503647405961126, 84.02382603928432, 5.014917734778842, 0.7634168048167694, 0.6647727272727273, 4.924691543607159]
PUMP_SD = [5.054361880788943, 687.5796604244418, 0.3920778790095467, 0.1299513132173324, 0.4720698553679395, 7.614736292867451]
PUMP_W = [0.07387049837718812, 1.5470167661101697, 0.17096594092388412, -0.3110495085920212, -0.5559668830634436, 0.16378851106013415, 0.17882443275123933]
# Backtest bands by predicted probability: (band upper bound, n, % reached +3% within 1h, % reached +5% within 1h)
PUMP_BANDS = [(0.35, 29, 20.7, 13.8), (0.50, 70, 44.3, 27.1), (0.65, 54, 57.4, 35.2), (1.01, 23, 78.3, 52.2)]
# 🎯 model: logistic on 898k flat-price 5m samples (28 days, 139 liquid coins). Test AUC 0.78.
# Features: 6 flags [squeeze, vol_up_flat, near_high, buy_flow, vs_btc, dormant_spike] then
# 6 continuous [log squeeze, log vol ratio, price/4h-high, buy ratio, vs-BTC %, log 15m vol ratio].
# Outcome: +3% within 1h. NOTE: dominated by distance-below-4h-high (a volatility effect), not the squeeze.
PRE_MU = [0.14662263023085734, 0.15741022121741377, 0.6931920516237045, 0.36522524147128005, 0.044580768901103913, 0.0285657991845022, -0.20958327487034914, -0.3680794972518928, 0.9875481860461957, 0.4923954113475241, 0.010921258362414997, -0.483879442908783]
PRE_SD = [0.35372932482728836, 0.3641871005409488, 0.4611689843366774, 0.4814932662301856, 0.20638150197775215, 0.16658269608352785, 0.5105981007451064, 0.8657662251162987, 0.012169583060969548, 0.19188389854025897, 0.588480889548819, 0.9662427062133333]
PRE_W = [-4.44012706416339, -0.09183299646837369, -0.11206911156932096, -0.15937395401636495, -0.10607408866537868, 0.20039238378490373, -0.050272386085104794, -0.05452068587639627, 0.11430601892722374, -0.4883085668410417, 0.12289265747376703, 0.022084607269486717, 0.11992816831673377]
# Backtest bands by predicted probability: (band upper bound, n, % +3%/1h, % +5%/2h, % +10%/2h)
PRE_BANDS = [(0.15, 4918, 14.4, 9.3, 1.3), (0.20, 1726, 14.8, 9.8, 2.4), (0.30, 1771, 13.5, 11.7, 2.9), (1.01, 1110, 21.2, 17.8, 6.0)]
PRE_BASE = (1.6, 1.1, 0.16)   # any quiet coin: % +3%/1h, +5%/2h, +10%/2h
# Live outcomes replace these tables once >= 20 live alerts land in a band (see pump_hist_line/pre_hist_line).
LOCK = threading.Lock()
S = {"cfg": dict(DEFAULTS), "chat_id": os.environ.get("TELEGRAM_CHAT_ID", ""), "alerts": [], "stats": {}, "offset": 0}
DRY = False
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
MV2_WEBHOOKS = [u.strip() for u in os.environ.get("MV2_WEBHOOK", "").split(",") if u.strip()]   # optional: MV2/MV3 trader URLs (https://.../alert/<secret>); comma-separated to fan out
def mv2_notify(payload):
    """Fire-and-forget: send the alert to every configured trader (MV2, MV3). Never blocks or breaks alerting."""
    if not MV2_WEBHOOKS: return
    def _w(url):
        try: requests.post(url, json=payload, timeout=8)
        except Exception as e: health["last_error"] = f"trader webhook: {e!r}"
    for url in MV2_WEBHOOKS:
        threading.Thread(target=_w, args=(url,), daemon=True).start()
hist = {}            # symbol -> deque[(ts, price)]
last_alert = {}      # symbol -> ts
symbols_known = set()
health = {"delivered": 0, "failed": 0, "last_error": "", "fails": 0, "alerted": False, "last_ok": 0, "last_btc_warn": 0, "started": time.time()}

def _restore_runtime(d):
    """v8.2: put the cooldowns that used to be memory-only back after a restart."""
    now = time.time()
    an = globals().get("pump_anchor")
    if isinstance(an, dict):
        for sym, a in (d.get("anchors") or {}).items():
            try:
                if isinstance(a, dict) and now - float(a.get("ts", 0)) <= S["cfg"]["pump_reset_min"] * 60:
                    an[sym] = a
            except Exception: pass
    kb = globals().get("knife_block_until")
    if isinstance(kb, dict):
        for k, v in (d.get("blocks") or {}).items():
            try:
                if float(v) > now: kb[k] = float(v)
            except Exception: pass
    pd_ = d.get("pre_day")                                   # v8.2: today's 🎯 count survives a redeploy
    if isinstance(pd_, dict) and pd_.get("d") == time.strftime("%Y-%m-%d", time.gmtime(now)):
        pre_day["d"] = pd_["d"]; pre_day["n"] = int(pd_.get("n", 0) or 0)
    ig_ = d.get("ign_day")                                   # v8.3: today's ⏱ count survives a redeploy
    if isinstance(ig_, dict) and ig_.get("d") == time.strftime("%Y-%m-%d", time.gmtime(now)):
        ign_day["d"] = ig_["d"]; ign_day["n"] = int(ig_.get("n", 0) or 0)
    for name in ("last_alert", "pre_last", "ign_last"):
        dd = globals().get(name)
        if isinstance(dd, dict):
            for k, v in (d.get(name) or {}).items():
                try:
                    if now - float(v) < 86400: dd[k] = float(v)
                except Exception: pass

def load():
    try:
        d = json.load(open(STATE_FILE))
        S["cfg"].update(d.get("cfg", {})); S["alerts"] = d.get("alerts", [])
        S["stats"] = d.get("stats", {}); S["offset"] = d.get("offset", 0)
        S["chat_id"] = S["chat_id"] or d.get("chat_id", "")
        S["boots"] = int(d.get("boots", 0) or 0)
        _restore_runtime(d)
        # v7.6 migration: retuned trigger (3.0/+100% -> 2.0/+200%) unless the user /set custom values
        if S["cfg"].get("pump_pct") == 3.0 and S["cfg"].get("vol_surge_pct") == 100.0:
            S["cfg"]["pump_pct"] = 2.0; S["cfg"]["vol_surge_pct"] = 200.0
        # v7.7 migration: liquidity floor $2M -> $600k unless the user /set a custom floor
        if S["cfg"].get("min_qvol") == 2_000_000.0: S["cfg"]["min_qvol"] = 600_000.0
    except Exception: pass
def save():
    with LOCK:
        d = {"cfg": S["cfg"], "alerts": S["alerts"][-300:], "stats": S["stats"], "offset": S["offset"],
             "chat_id": S["chat_id"], "boots": S.get("boots", 0)}
        for name, key in (("pump_anchor", "anchors"), ("knife_block_until", "blocks"),   # v8.2: cooldowns persist
                          ("last_alert", "last_alert"), ("pre_last", "pre_last"), ("pre_day", "pre_day"),
                          ("ign_last", "ign_last"), ("ign_day", "ign_day")):
            v = globals().get(name)
            if isinstance(v, dict): d[key] = v
        json.dump(d, open(STATE_FILE + ".tmp", "w"), ensure_ascii=False)
        os.replace(STATE_FILE + ".tmp", STATE_FILE)

# ---------- telegram ----------
def tg(method, **p):
    r = requests.post(f"https://api.telegram.org/bot{TOKEN}/{method}", json=p, timeout=40)
    return r.json()
MENU = {"keyboard": [["📊 الحالة", "📈 الإحصائيات", "🧪 تجربة"], ["⏸ إيقاف", "▶️ تشغيل", "🎯 المراقبة"], ["🔥 الوضع", "⚙️ الإعدادات", "❓ الأوامر"]],
        "resize_keyboard": True, "is_persistent": True}
def send(text, buttons=None, menu=False):
    """Returns True only if Telegram accepted the message. Errors are logged and kept in health['last_error']."""
    if DRY or not TOKEN:
        print("\n[ALERT]", text, "\n", buttons or ""); return True
    if not S["chat_id"]:
        health["last_error"] = "no owner chat yet: send /start to the bot"; print(health["last_error"]); return False
    p = {"chat_id": S["chat_id"], "text": text, "disable_web_page_preview": True}
    if buttons: p["reply_markup"] = {"inline_keyboard": [buttons]}
    elif menu: p["reply_markup"] = MENU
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
knife_block_until = {}  # v7.8: sym -> epoch; blocked knives cool down 15 min (no per-cycle ledger spam)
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

def pa_feats(sym, info, k=None):
    """v8.2: price-action shape of an up first-alert from REAL 1-minute klines (the 60 closed minutes
    before the current one): dd60 = % under the 60m high, rec = fraction of the 60m range recovered,
    upm = up-minutes of the last 15, c1h = 1h change %. Falls back to the 10-second price history only
    when klines are missing (src="tick", which is a ~10 minute window at steady state). None if thin."""
    try:
        price = info["price"]
        if k and len(k) >= 40:
            seg = k[:-1][-60:]                       # drop the still-forming minute, keep 60 closed ones
            hi = max(float(x[2]) for x in seg); lo = min(float(x[3]) for x in seg)
            closes = [float(x[4]) for x in seg]
            upm = sum(1 for i in range(max(1, len(closes) - 15), len(closes)) if closes[i] > closes[i - 1])
            c1h = round(pct(price, closes[0]), 2) if len(seg) >= 60 else None
            return {"dd60": round((price / hi - 1) * 100, 2), "rec": round((price - lo) / max(hi - lo, 1e-12), 3),
                    "upm": upm, "c1h": c1h, "src": "1m", "bars": len(seg)}
        h = hist.get(sym)
        closes = [p for _, p in list(h)[-61:]] if h else []
        if len(closes) < 31: return None
        w = closes[-60:]; hi = max(w); lo = min(w)
        upm = sum(1 for i in range(max(1, len(closes) - 15), len(closes)) if closes[i] > closes[i - 1])
        p1h = price_ago(sym, 3600, time.time())
        c1h = round(pct(price, p1h), 2) if p1h else None
        return {"dd60": round((price / hi - 1) * 100, 2), "rec": round((price - lo) / max(hi - lo, 1e-12), 3),
                "upm": upm, "c1h": c1h, "src": "tick"}
    except Exception:
        return None

def knife_guard(info, c):
    """v7.8: falling-knife guard for up first-alerts (see header for the measured numbers).
    Returns the Arabic block reason, or None when the alert is structurally fine."""
    if info.get("dir") != "up": return None
    r = info.get("rsi")
    if r is not None and r <= c["knife_rsi"]:
        return f"سقوط حر: RSI {r:.0f} - ارتداد من RSI {c['knife_rsi']:.0f} أو أقل تاريخياً 0/7 كمل +3% خلال ساعة"
    pa = info.get("pa")
    f1 = c.get("fall1h", 0)
    if f1 and pa and pa.get("c1h") is not None and pa["c1h"] <= f1:
        return f"نازلة دلوقتي: {pa['c1h']:+.1f}% في آخر ساعة - تنبيهات العملة النازلة خسّرت تاريخياً (متوسط -2.6%)"
    if pa and pa["dd60"] <= c["knife_dd"] and pa["rec"] <= c["knife_rec"]:
        return f"ارتداد ميت: لسه {abs(pa['dd60']):.0f}% تحت قمة الساعة ومرجّع {pa['rec'] * 100:.0f}% بس من الهبوط - الشكل ده 1/8 بس كمل +3% تاريخياً"
    return None

def alert_context(sym, info):
    """v7.6: one 5m fetch per first alert -> (label, earliness line). Label shows WHAT kind of start:
    ⚡ انفجار من سكون = huge volume inflow into a calm coin (calm60<=1.5, surge>=+400%, RSI>=60:
    train PF 6.1, test PF 1.74 vs 0.85 for the rest; fires at ~+5% h1, twice as early as the old 🔥).
    🔄 ارتداد بعد هبوط = still >=4% below the prior-1h high (kept, not blocked: PF 1.89 on normal days).
    Returns (None, None) silently on any failure."""
    try:
        k = get("/api/v3/klines", symbol=sym, interval="5m", limit=290)
        if len(k) < 75: return None, None
        price = info["price"]
        qv = [float(x[7]) for x in k]
        hv = [sum(qv[i:i + 12]) for i in range(max(0, len(qv) - 288), len(qv), 12)]  # hourly sums, aligned to end at the latest bar
        med = sorted(hv)[len(hv) // 2] if hv else 1.0
        calm60 = hv[-1] / max(med, 1.0)
        hi1h = max(float(x[2]) for x in k[-13:-1])
        dd60 = (price / hi1h - 1) * 100
        label = None
        c = S["cfg"]
        if info["dir"] == "up":
            if calm60 <= c.get("explosive_calm", 1.5) and info.get("surge_pct", 0) >= c.get("explosive_surge", 400.0) and (info.get("rsi") or 0) >= 60:
                label = "⚡ انفجار من سكون: دخول سيولة ضخم على عملة كانت هادية - الشكل ده تاريخياً الأقوى (عامل ربح ~2.4 في الباكتست، بيلقط الموجة بدري)"
                info["explosive"] = True
            elif dd60 <= -4.0:
                label = f"🔄 ارتداد بعد هبوط: لسه نازلة {abs(dd60):.0f}% تحت قمة الساعة - بيكسب في الأيام العادية (PF 1.89) لكن بيرجع ينزل كتير، خدي بالك"
        lows72 = [float(x[3]) for x in k[-72:]]
        hi24 = max(float(x[2]) for x in k)
        b6 = min(lows72)
        age = (len(lows72) - lows72.index(b6)) * 5
        ext = (price / b6 - 1) * 100
        room = (hi24 / price - 1) * 100
        rs = "كاسبة قمة 24 ساعة" if price >= hi24 * 0.995 else f"فاضل {room:.1f}% لقمة 24 ساعة"
        return label, f"📏 طالعة +{ext:.1f}% من قاع 6 ساعات | الموجة بدأت من ~{age:.0f} دقيقة | {rs}"
    except Exception:
        return None, None

def emit_pump(sym, kind, info):
    now = time.time(); c = S["cfg"]
    if not DRY and TOKEN and not S["chat_id"]: return False
    q = pump_times.setdefault(sym, deque(maxlen=20))
    while q and now - q[0] > 60: q.popleft()
    while glob_times and now - glob_times[0] > 60: glob_times.popleft()
    if len(q) >= c["pump_max_per_min"] or len(glob_times) >= 15: return False
    up = info["dir"] == "up"; aid = f"{int(now)}{sym}"
    if kind == "first":
        info["strength"] = pump_strength(info)
        if info["strength"] < c["min_strength"]: return False
        info["rank"] = rank_score(info.get("move15"))
        if c.get("rank_min", 0) and info["rank"] is not None and info["rank"] < c["rank_min"]: return False
        body = f"{info['move']:+.1f}% في {info['win']}د (من {fmt_price(info['ref'])}) | حجم +{info['surge_pct']:.0f}% | {fmt_usd(info['usd'])}/د"
        extra = ("\n✓ " + " | ".join(info["confirm"])) if info.get("confirm") else ""
        if info.get("warn"): extra += "\n⚠️ " + info["warn"]
        label, el = alert_context(sym, info)
        if label: extra += "\n" + label
        if el: extra += "\n" + el
        if up and info.get("rank") is not None:
            extra += rank_line(info.get("move15"), info["strength"])
        else:
            extra += f"\n⭐ استمرارية {info['strength']}/10 (احتمال تكمل بدري، مش حجم الفرصة) | " + (pump_hist_line(info["prob"]) if up else "الإحصائية محسوبة من تنبيهات الصعود")
    else:
        st_ = pump_anchor[sym].get("strength"); pr_ = pump_anchor[sym].get("prob")
        body = f"قمة جديدة: {info['from_first']:+.1f}% من أول تنبيه"
        extra = (f"\n⭐ استمرارية أول تنبيه {st_}/10 | " + pump_hist_line(pr_)) if st_ and pr_ is not None else ""
        info["strength"] = st_; info["prob"] = pr_
    txt = f"{'🚀' if up else '🔻'} {sym[:-4]}/USDT {fmt_price(info['price'])}\n{body}{extra}\n{link(sym)}"
    if send(txt, [{"text": "👍", "callback_data": f"fb:{aid}:up"}, {"text": "👎", "callback_data": f"fb:{aid}:down"}]):
        q.append(now); glob_times.append(now)
        if kind == "first": pump_anchor[sym] = {"price": info["price"], "first": info["price"], "ts": now, "dir": info["dir"], "strength": info["strength"], "prob": info["prob"]}
        else: pump_anchor[sym]["price"] = info["price"]; pump_anchor[sym]["ts"] = now
        S["alerts"].append({"id": aid, "sym": sym, "dir": info["dir"], "price": info["price"], "ts": now, "score": 3, "kinds": ["pump"],
                            "fb": None, "r1h": None, "r24h": None, "msg": kind == "first", "strength": info["strength"], "prob": info.get("prob"),
                            "pa": info.get("pa"), "rank": info.get("rank"), "move15": info.get("move15"),
                            "feats": {"move": info.get("move"), "surge_pct": info.get("surge_pct"), "usd": info.get("usd"),
                                      "rsi": info.get("rsi"), "brk": info.get("brk"), "h1": info.get("h1")} if kind == "first" else None})
        if kind == "first":
            mv2_notify({"type": "pump_first", "sym": sym, "dir": info["dir"], "price": info["price"], "ts": now,
                        "move": info["move"], "win": info["win"], "surge_pct": info["surge_pct"], "usd": info["usd"],
                        "strength": info["strength"], "prob": info.get("prob"), "rsi": info.get("rsi"), "warn": info.get("warn"),
                        "explosive": bool(info.get("explosive")), "rank": info.get("rank"), "move15": info.get("move15")})
        save(); return True
    return False

def fetch_vols(sym):
    """v8.2: one request, two windows. The last 32 bars feed the volume check and the confirmations
    exactly as before; the full 62 bars give the 60-minute price-action window for pa_feats."""
    k = get("/api/v3/klines", symbol=sym, interval="1m", limit=62)
    k32 = k[-32:]
    vols = [float(x[7]) for x in k32]
    frac = min(1.0, max(0.0, (time.time() * 1000 - k32[-1][0]) / 60000))
    vols[-1] = vols[-1] / max(frac, 0.5)       # project the still-forming minute (at most 2x)
    return vols, [float(x[4]) for x in k32], [float(x[2]) for x in k32], k

def confirmations(sym, info, closes, highs):
    """Optional extra lines, never a trigger. Only indicators that AGREE with the alert direction are shown; overbought RSI becomes a warning."""
    out = []; up = info["dir"] == "up"; now = time.time(); warn = None; r = None
    r = rsi(closes) if len(closes) >= 15 else None
    rw = S["cfg"]["rsi_warn"]
    if r is not None:
        if up and rw and r >= rw: warn = f"RSI {r:.0f} عالي جداً، ممكن الحركة متأخرة"
        elif (up and r >= 58) or (not up and r <= 42): out.append(f"RSI {r:.0f}")
    prior = highs[-31:-1] if up else [float(x) for x in closes[-31:-1]]
    if len(prior) >= 10 and ((up and info["price"] > max(prior)) or (not up and info["price"] < min(prior))):
        out.append("كسر " + ("قمة" if up else "قاع") + " 30د")
    h1 = price_ago(sym, 3600, now)
    h1m = None
    if h1:
        m = pct(info["price"], h1); h1m = m
        if (up and m >= 2) or (not up and m <= -2): out.append(f"اتجاه الساعة {m:+.1f}%")
    brk = len(prior) >= 10 and ((up and info["price"] > max(prior)) or (not up and info["price"] < min(prior)))
    return {"lines": out, "warn": warn, "rsi": r, "brk": brk, "h1": h1m}

def pump_prob(info):
    """Calibrated continuation probability (P of reaching +3% within 1h) from the embedded logistic model.
    Falls back to a neutral 0.45 if a feature is missing."""
    try:
        up = info["dir"] == "up"
        rsi_v = info.get("rsi"); rsi_v = (rsi_v / 100.0) if rsi_v is not None else 0.5
        h1 = info.get("h1"); h1 = (h1 if up else -h1) if h1 is not None else 0.0
        x = [abs(info.get("move", 0)), info.get("surge_pct", 0) / 100.0, math.log10(max(info.get("usd", 1), 1)),
             rsi_v, 1.0 if info.get("brk") else 0.0, h1]
        z = PUMP_W[0] + sum(PUMP_W[i + 1] * (x[i] - PUMP_MU[i]) / PUMP_SD[i] for i in range(6))
        return 1 / (1 + math.exp(-max(-30, min(30, z))))
    except Exception:
        return 0.45

def pump_strength(info):
    p = info.get("prob")
    if p is None: p = pump_prob(info); info["prob"] = p
    return max(1, min(10, int(p * 10 + 0.5)))

# v8.1 move-so-far rank. Edges in % of price above the lowest 1m close of the last 15 minutes -> rank 1..10.
RANK_EDGES = [2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 13.0, 17.0]
# Pooled backtest (Mar-Dec 2026, 7,411 alerts, str>=5): (rank, n, % +5% within 1h, % +10% within 1h). Rank 1 shares rank 2's numbers.
RANK_BANDS = {1: (923, 17.7, 5.6), 2: (923, 17.7, 5.6), 3: (982, 26.3, 9.0), 4: (1095, 32.1, 12.5), 5: (969, 38.3, 17.4),
              6: (1563, 41.3, 18.9), 7: (902, 49.8, 27.5), 8: (551, 54.1, 28.9), 9: (244, 58.6, 36.1), 10: (182, 65.9, 45.1)}

def move15(closes):
    """Pure. % the latest 1m close is above the lowest 1m close of the last 15 closes. None if too short."""
    try:
        w = [float(x) for x in closes[-15:]]
        if len(w) < 10 or min(w) <= 0: return None
        return (w[-1] / min(w) - 1) * 100
    except Exception:
        return None

def rank_score(m15):
    """Pure. 1..10 from move-so-far %, None when unknown."""
    if m15 is None: return None
    r = 1
    for e in RANK_EDGES:
        if m15 >= e: r += 1
    return r

def rank_line(m15, old_strength):
    r = rank_score(m15)
    if r is None: return ""
    n, h5, h10 = RANK_BANDS[r]
    return (f"\n⭐ ترتيب {r}/10 (حجم الحركة في آخر 15 دقيقة: +{m15:.1f}%) | تاريخياً (باكتست n={n}): +5% خلال ساعة في {h5:.0f}%، +10% في {h10:.0f}%"
            f"\n(نجوم الاستمرارية القديمة: {old_strength}/10)")

def pump_band(p):
    for hi, n, p3, p5 in PUMP_BANDS:
        if p < hi: return hi, n, p3, p5
    return PUMP_BANDS[-1]

def pump_hist_line(prob):
    hi = pump_band(prob)[0]
    live = [a for a in S["alerts"] if a["kinds"] == ["pump"] and a.get("msg") and a.get("r1h") and a.get("prob") is not None and pump_band(a["prob"])[0] == hi]
    if len(live) >= 20:
        n = len(live); c = 100 * sum(a["r1h"].get("max", 0) >= 3 for a in live) / n; c5 = 100 * sum(a["r1h"].get("max", 0) >= 5 for a in live) / n
        return f"تاريخياً (مباشر، n={n}): كملت +3% خلال ساعة في {c:.0f}%، +5% في {c5:.0f}%"
    _, n, p3, p5 = pump_band(prob)
    return f"تاريخياً (باكتست، n={n}): كملت +3% خلال ساعة في {p3:.0f}%، +5% في {p5:.0f}%"

# ---------- crash mode (v7.6) ----------
crash_state = {"on": False}

def btc_market():
    """BTC 24h change + bounce off the 24h low (from the ticker snapshot) and 1h change (from hist)."""
    out = {}
    for t in health.get("t24") or []:
        if isinstance(t, dict) and t.get("symbol") == "BTCUSDT":
            try:
                last, low = float(t["lastPrice"]), float(t["lowPrice"])
                out = {"btc24": float(t["priceChangePercent"]), "bounce": (last / low - 1) * 100 if low else 0.0}
            except Exception: pass
            break
    h = hist.get("BTCUSDT")
    if h and len(h) > 60:
        now = time.time()
        base = next((p for ts, p in h if now - ts <= 3660), None)
        if base: out["h1"] = (h[-1][1] / base - 1) * 100
    return out

def crash_blocked():
    """Silence pump alerts while BTC 24h <= crash_btc24, UNLESS a real recovery: +crash_rec_bounce off
    the 24h low AND a >= crash_rec_1h hour. Measured: weak lift rules re-enter into PF 0.23 dead-cat
    bounces; this one into PF 7.3. The plain 24h guard held 29h through a rebound."""
    c = S["cfg"]
    if not c.get("crash_mode"): return False
    m = btc_market()
    if m.get("btc24") is None or m["btc24"] > c["crash_btc24"]: return False
    if m.get("bounce", 0) >= c["crash_rec_bounce"] and m.get("h1", -99) >= c["crash_rec_1h"]: return False
    return True

def pump_scan():
    c = S["cfg"]
    if c["paused"]: return
    now = time.time()
    for sym, an in list(pump_anchor.items()):
        if now - an["ts"] > c["pump_reset_min"] * 60: del pump_anchor[sym]
    cb = crash_blocked()
    if cb != crash_state["on"]:
        crash_state["on"] = cb
        m = btc_market()
        if cb: send(f"🔇 وضع الانهيار: البيتكوين {m.get('btc24', 0):+.1f}% خلال 24 ساعة — تنبيهات المضخات ساكتة لحد ما BTC يرتد +{c['crash_rec_bounce']:.1f}% من القاع بساعة قوية، أو يتحسن رقم الـ24 ساعة")
        else: send("🔊 السوق اتعافى — تنبيهات المضخات رجعت شغالة")
    if cb: return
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
    for sym, (vols, closes, highs, k1m) in res.items():
        kind, info = pump_decide(hist[sym], vols, now, pump_anchor.get(sym), c)
        if kind == "first":
            try:
                cf = confirmations(sym, info, closes, highs)
                info["confirm"] = cf["lines"]; info["warn"] = cf["warn"]; info["rsi"] = cf["rsi"]; info["brk"] = cf["brk"]; info["h1"] = cf["h1"]
            except Exception: info["confirm"] = []
            info["pa"] = pa_feats(sym, info, k1m)
            info["move15"] = move15(closes)
            kg = knife_guard(info, c)
            if kg:
                if now >= knife_block_until.get(sym, 0):
                    knife_block_until[sym] = now + 900
                    S["alerts"].append({"id": f"{int(now)}{sym}", "sym": sym, "dir": "up", "price": info["price"], "ts": now, "score": 0,
                                        "kinds": ["pump-blocked"], "fb": None, "r1h": None, "r24h": None, "msg": False, "blocked": kg,
                                        "strength": pump_strength(info), "prob": info.get("prob"), "pa": info.get("pa"),
                                        "feats": {"move": info["move"], "surge_pct": info["surge_pct"], "usd": info["usd"],
                                                  "rsi": info.get("rsi"), "brk": info.get("brk"), "h1": info.get("h1")}})
                    save()
                continue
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

# ---------- 🎯 pre-breakout WATCHLIST (separate from the 🚀 filter). Low measured hit rate: shown with its historical rate. ----------
pre_last = {}; pre_times = deque(maxlen=50)
pre_day = {"d": "", "n": 0}      # v8.2: hard daily ceiling for 🎯 (date in UTC, count so far)
ign_last = {}; ign_times = deque(maxlen=50); ign_day = {"d": "", "n": 0}   # v8.3 ⏱ early line
PRE_NAMES = {"squeeze": "ضغط سعر (نطاق ضيق)", "vol_up_flat": "حجم يرتفع والسعر ثابت", "near_high": "قرب قمة 4س", "buy_flow": "شراء مسيطر", "vs_btc": "أقوى من BTC", "dormant_spike": "حجم مفاجئ في عملة هادية",
             "book": "دفتر الأوامر: طلبات شراء أكثر", "oi": "الفيوتشرز OI يزيد", "funding": "التمويل قرب الصفر/سالب"}
def pre_features(k, bch):
    """Pure. k = 5m klines (>=172, last one still forming is dropped), bch = BTC 1h change (fraction) over the same closed candles.
    Returns (flat, p, flags, detail): flat = quiet-coin gate, p = calibrated model probability of +3% within 1h."""
    k = k[:-1]                      # drop the still-forming candle: model was fitted on closed candles only
    i = len(k) - 1
    if i < 170: return False, 0.0, {}, {}
    c = [float(x[4]) for x in k]; h = [float(x[2]) for x in k]; l = [float(x[3]) for x in k]; qv = [float(x[7]) for x in k]; tb = [float(x[10]) for x in k]
    p_ = c[i]
    def rng(e): return max(h[e - 11:e + 1]) - min(l[e - 11:e + 1])
    base = sum(rng(i - 12 * j - 12) for j in range(1, 13)) / 12
    sq = rng(i) / max(base, 1e-9)
    ch1h = p_ / c[i - 12] - 1; ch25 = p_ / c[i - 5] - 1
    flat = abs(ch1h) <= 0.015 and abs(ch25) < 0.01
    q72 = max(sum(qv[i - 77:i - 5]) / 72, 1.0)
    vr = (sum(qv[i - 5:i + 1]) / 6) / q72; vr15 = (sum(qv[i - 2:i + 1]) / 3) / q72
    buy = sum(tb[i - 5:i + 1]) / max(sum(qv[i - 5:i + 1]), 1.0)
    near = p_ / max(h[i - 47:i + 1])
    rel = ch1h - bch
    flags = {"squeeze": sq <= 0.5, "vol_up_flat": 1.5 <= vr <= 8, "near_high": near >= 0.985, "buy_flow": buy >= 0.55,
             "vs_btc": rel >= 0.01 and ch1h < 0.03, "dormant_spike": vr15 >= 4 and abs(ch25) < 0.015}
    x = [1.0 if flags[k2] else 0.0 for k2 in ("squeeze", "vol_up_flat", "near_high", "buy_flow", "vs_btc", "dormant_spike")]
    x += [math.log(min(max(sq, 0.05), 5)), math.log(min(max(vr, 0.1), 20)), min(max(near, 0.9), 1.0), buy,
          min(max(rel * 100, -5), 5), math.log(min(max(vr15, 0.1), 30))]
    z = PRE_W[0] + sum(PRE_W[j + 1] * (x[j] - PRE_MU[j]) / PRE_SD[j] for j in range(12))
    p = 1 / (1 + math.exp(-max(-30, min(30, z))))
    d = {"buy": buy, "vs_btc": rel * 100, "vr": vr}
    return flat, p, flags, d

def live_extras(sym, price):
    """Live-only signals: order-book imbalance (spot), futures open interest and funding. Futures calls may be blocked by region: skipped silently."""
    f = {}
    try:
        bk = get("/api/v3/depth", symbol=sym, limit=100)
        bids = sum(float(q) for pr, q in bk["bids"] if float(pr) >= price * 0.99); asks = sum(float(q) for pr, q in bk["asks"] if float(pr) <= price * 1.01)
        if asks > 0 and bids / asks >= 1.5: f["book"] = True
    except Exception: pass
    if S["cfg"]["pre_futures"] and health.get("fapi_ok", True):
        try:
            r = requests.get("https://fapi.binance.com/futures/data/openInterestHist", params={"symbol": sym, "period": "5m", "limit": 13}, timeout=8)
            if r.status_code in (451, 403): health["fapi_ok"] = False
            elif r.status_code == 200 and len(r.json()) >= 13:
                j = r.json(); oi0, oi1 = float(j[0]["sumOpenInterest"]), float(j[-1]["sumOpenInterest"])
                if oi0 > 0 and oi1 / oi0 >= 1.03: f["oi"] = True
            r = requests.get("https://fapi.binance.com/fapi/v1/premiumIndex", params={"symbol": sym}, timeout=8)
            if r.status_code == 200 and float(r.json()["lastFundingRate"]) <= 0.0001: f["funding"] = True
        except Exception: pass
    return f

def pre_hist_line(p):
    hi = None
    for u, n, p3, p5, p10 in PRE_BANDS:
        if p < u: hi = u; break
    hi = hi or PRE_BANDS[-1][0]
    live = [a for a in S["alerts"] if a["kinds"] == ["pre"] and a.get("r2h") and a.get("prob") is not None
            and next((u for u, *_ in PRE_BANDS if a["prob"] < u), PRE_BANDS[-1][0]) == hi]
    if len(live) >= 20:
        n = len(live)
        r5 = 100 * sum(a["r2h"]["max"] >= 5 for a in live) / n; r10 = 100 * sum(a["r2h"]["max"] >= 10 for a in live) / n
        return f"تاريخياً (مباشر، n={n}): +5% خلال ساعتين في {r5:.0f}%، +10% في {r10:.1f}%"
    n, p3, p5, p10 = next((n, p3, p5, p10) for u, n, p3, p5, p10 in PRE_BANDS if u == hi)
    return (f"تاريخياً (باكتست، n={n}): +3% خلال ساعة في {p3:.0f}%، +5% خلال ساعتين في {p5:.0f}%، +10% في {p10:.1f}%"
            f"\n(للمقارنة أي عملة هادية: {PRE_BASE[0]:.0f}% و {PRE_BASE[1]:.0f}% و {PRE_BASE[2]:.2f}%)")

def emit_pre(sym, p, flags, price, detail):
    now = time.time(); c = S["cfg"]
    while pre_times and now - pre_times[0] > 3600: pre_times.popleft()
    d = time.strftime("%Y-%m-%d", time.gmtime(now))          # v8.2: new UTC day -> counter resets
    if pre_day["d"] != d: pre_day["d"] = d; pre_day["n"] = 0
    if pre_day["n"] >= c.get("pre_max_per_day", 10): return False
    if len(pre_times) >= c["pre_max_per_hour"] or now - pre_last.get(sym, 0) < c["pre_cooldown_min"] * 60: return False
    if sym in pump_anchor: return False
    if not DRY and TOKEN and not S["chat_id"]: return False
    n, p3 = next((n, p3) for u, n, p3, *_ in PRE_BANDS if p < u) if p < PRE_BANDS[-1][0] else (PRE_BANDS[-1][1], PRE_BANDS[-1][2])
    strength = max(1, round(p3 / 10))          # same 1-10 scale as 🚀: p3 is already a P(+3% in 1h) in %
    if strength < c.get("pre_min_strength", 1): return False   # v8.2: own gate; the 🚀 min_strength no longer applies
    extras = live_extras(sym, price)
    names = [PRE_NAMES[k2] + (f" {detail['buy']*100:.0f}%" if k2 == "buy_flow" else f" {detail['vs_btc']:+.1f}%" if k2 == "vs_btc" else "") for k2, v in flags.items() if v]
    names += [PRE_NAMES[k2] for k2 in ("book", "oi", "funding") if extras.get(k2)]
    aid = f"{int(now)}{sym}"
    txt = (f"🎯 {sym[:-4]}/USDT {fmt_price(price)}  (قائمة مراقبة)\n"
           + ("✓ " + " | ".join(names) + "\n" if names else "")
           + f"⭐ قوة {strength}/10 (نفس مقياس 🚀) | احتمال +3% خلال ساعة: {p*100:.0f}%\n" + pre_hist_line(p)
           + "\nإشارة مراقبة وليست توقع.\n" + link(sym))
    if send(txt, [{"text": "👍", "callback_data": f"fb:{aid}:up"}, {"text": "👎", "callback_data": f"fb:{aid}:down"}]):
        pre_last[sym] = now; pre_times.append(now); pre_day["n"] += 1
        S["alerts"].append({"id": aid, "sym": sym, "dir": "up", "price": price, "ts": now, "score": 2, "kinds": ["pre"], "fb": None, "r1h": None, "r24h": None,
                            "msg": False, "strength": strength, "prob": p, "r2h": None})
        save(); return True
    return False

def pre_scan():
    c = S["cfg"]
    if c["paused"] or not c["pre_on"]: return
    now = time.time()
    if now - health.get("last_pre", 0) < c["pre_every"]: return
    health["last_pre"] = now
    names = sorted([s for s in symbols_known if qvol.get(s, 0) >= c["min_qvol"]], key=lambda s: -qvol[s])[:c["pre_top"]]
    try:
        bk = [float(x[4]) for x in get("/api/v3/klines", symbol="BTCUSDT", interval="5m", limit=15)][:-1]
        bch = bk[-1] / bk[-13] - 1
    except Exception: return
    res = {}
    def work(sym):
        try: res[sym] = get("/api/v3/klines", symbol=sym, interval="5m", limit=200)
        except Exception: pass
    ths = [threading.Thread(target=work, args=(x,)) for x in names]
    for i in range(0, len(ths), 12):
        for t in ths[i:i + 12]: t.start()
        for t in ths[i:i + 12]: t.join()
    cands = []
    for sym, k in res.items():
        try: flat, p, f, d = pre_features(k, bch)
        except Exception: continue
        if flat and p >= c["pre_min_p"]: cands.append((p, sym, f, d, float(k[-2][4])))
    for p, sym, f, d, price in sorted(cands, key=lambda x: -x[0])[:12]:
        emit_pre(sym, p, f, price, d)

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

def emit_ign(sym, price, move, vr):
    """v8.3 ⏱ the early line: the first minute a coin ignites. Alerts only - no entry, no execution."""
    c = S["cfg"]; now = time.time()
    d = time.strftime("%Y-%m-%d", time.gmtime(now))
    if ign_day["d"] != d: ign_day["d"] = d; ign_day["n"] = 0
    if ign_day["n"] >= c["ign_max_per_day"]: return False
    while ign_times and now - ign_times[0] > 3600: ign_times.popleft()
    if len(ign_times) >= c["ign_max_per_hour"]: return False
    if now - ign_last.get(sym, 0) < c["ign_cooldown_min"] * 60: return False
    if now - last_alert.get(sym, 0) < c["ign_skip_pump_min"] * 60: return False   # 🚀 already said it
    if not DRY and TOKEN and not S["chat_id"]: return False
    aid = f"{int(now)}{sym}i"
    txt = (f"⏱ بدري: {sym[:-4]}/USDT {fmt_price(price)}\n"
           f"دقيقة واحدة {move:+.1f}% | الحجم {vr:.1f}x متوسط الساعة\n"
           "أول دقيقة اشتغلت - تنبيه متابعة، مش توصية.\n" + link(sym))
    if send(txt, [{"text": "👍", "callback_data": f"fb:{aid}:up"}, {"text": "👎", "callback_data": f"fb:{aid}:down"}]):
        ign_last[sym] = now; ign_times.append(now); ign_day["n"] += 1
        S["alerts"].append({"id": aid, "sym": sym, "dir": "up", "price": price, "ts": now, "score": 0,
                            "kinds": ["ign"], "fb": None, "r1h": None, "r24h": None, "msg": False,
                            "strength": 0, "prob": None, "r2h": None})
        save(); return True
    return False

def btc24_now():
    for t in health.get("t24") or []:
        if t.get("symbol") == "BTCUSDT":
            try: return float(t.get("priceChangePercent", 0))
            except Exception: return 0.0
    return 0.0

def ign_scan():
    """v8.3: cheap pre-filter from the 10-second tick history, then the exact rule on the last CLOSED 1m candle."""
    c = S["cfg"]
    if c["paused"] or not c.get("ign_on", 1): return
    now = time.time()
    if now - health.get("last_ign", 0) < c.get("ign_every", 60): return
    health["last_ign"] = now
    if btc24_now() <= -3: return                               # crash guard, same as the exam
    cands = []
    for s, h in list(hist.items()):
        if not h or s == "BTCUSDT": continue
        if qvol.get(s, 0) < c["min_qvol"]: continue
        p60 = price_ago(s, 60, now)
        if not p60: continue
        if pct(h[-1][1], p60) >= c.get("ign_prefilter", 2.5): cands.append((pct(h[-1][1], p60), s))
    for m, s in sorted(cands, reverse=True)[:int(c.get("ign_max_scan", 20))]:
        try: k = get("/api/v3/klines", symbol=s, interval="1m", limit=62)
        except Exception: continue
        if not k or len(k) < 40: continue
        row = k[-2]                                            # last CLOSED minute
        try: o, cl, usd = float(row[1]), float(row[4]), float(row[7])
        except Exception: continue
        if o <= 0: continue
        move = pct(cl, o)
        prior = sorted(float(x[7]) for x in k[:-2][-60:])
        med = prior[len(prior) // 2] if prior else 0.0
        if move < c["ign_move"] or usd < c["ign_min_usd"]: continue
        if med <= 0 or usd / med < c["ign_volx"]: continue
        emit_ign(s, cl, move, usd / med)

def follow_up():
    """Silent bookkeeping (no messages): after 1h (and 2h for 🎯) record how each alert continued; feeds /stats and the live hit-rate lines."""
    now = time.time(); changed = False; n = 0
    for a in S["alerts"]:
        if n >= 6: break
        pre = a["kinds"][0] in ("pre", "ign")
        try:
            if a["r1h"] is None and now - a["ts"] >= 3600:
                p = hist.get(a["sym"])
                if not p: continue
                m = pct(p[-1][1], a["price"]); ok = (m > 0) == (a["dir"] == "up"); mx = 0.0
                try:
                    k = get("/api/v3/klines", symbol=a["sym"], interval="1m", startTime=int(a["ts"] * 1000), limit=61)
                    mx = max(pct(float(x[2]), a["price"]) for x in k) if k else 0.0
                except Exception: pass
                a["r1h"] = {"move": round(m, 2), "ok": ok, "max": round(mx, 2)}; changed = True; n += 1
                st = S["stats"].setdefault("types", {})
                for kd in set(a["kinds"]):
                    e = st.setdefault(kd, {"n": 0, "ok": 0}); e["n"] += 1; e["ok"] += ok
            if pre and a.get("r2h") is None and now - a["ts"] >= 7200:
                k = get("/api/v3/klines", symbol=a["sym"], interval="5m", startTime=int(a["ts"] * 1000), limit=25)
                a["r2h"] = {"max": round(max(pct(float(x[2]), a["price"]) for x in k), 2)} if k else {"max": 0.0}; changed = True; n += 1
        except Exception as e: health["last_error"] = f"follow_up {a['sym']}: {e!r}"
    if changed: save()

# ---------- commands ----------
HELP = ("كل حاجة بالأزرار تحت. الأوامر لو حبيتي:\n/status حالة البوت\n/settings الإعدادات\n/set <اسم> <قيمة> مثال: /set move1m 3\n"
        "/mode strong (قوية بس) أو /mode all\n/set min_strength 5 أقل قوة تنبيه توصلك (من 10)\n/pre تشغيل/إيقاف قائمة المراقبة 🎯\n/pause و /resume\n/test تنبيه تجريبي للتأكد إنو بيوصل\n/stats أداء التنبيهات (والضبط التلقائي من تقييمك)\n/reset رجوع للإعدادات الأصلية")
BTN = {"📊 الحالة": "/status", "📈 الإحصائيات": "/stats", "⚙️ الإعدادات": "/settings", "🧪 تجربة": "/test",
       "⏸ إيقاف": "/pause", "▶️ تشغيل": "/resume", "🎯 المراقبة": "/pre", "🔥 الوضع": "/mode", "❓ الأوامر": "/help"}
def reply(text): send(text, menu=True)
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
    txt = BTN.get(txt, txt)                      # keyboard buttons map to commands
    c = S["cfg"]; parts = txt.split(); cmd = parts[0].split("@")[0].lower() if parts else ""
    if cmd in ("/start", "/help"): reply("أهلاً. البوت شغال ويراقب Binance، تنبيهات بس بدون تداول.\n" + HELP)
    elif cmd == "/status":
        up = int((time.time() - health["started"]) / 60)
        reply(f"{'⏸ موقوف' if c['paused'] else '▶️ شغال'} | عملات تحت المراقبة: {len(symbols_known)} | مدة التشغيل: {up} دقيقة\nآخر اتصال ناجح: {int(time.time()-health['last_ok']) if health['last_ok'] else '-'} ثانية\nتنبيهات وصلت فعلاً: {len(S['alerts'])} | رسائل فشلت: {health['failed']} | سعر: +{c['pump_pct']}% خلال {c['pump_wins']} دقيقة | حجم +{c['vol_surge_pct']:.0f}% | ${c['min_1m_usd']:,.0f}/د | خطوة {c['pump_step']}% | حد السيولة ${c['min_qvol']:,.0f}\n🎯 قائمة المراقبة: {'شغالة' if c['pre_on'] else 'موقوفة'} (حد الاحتمال {c['pre_min_p']}) | ⚠️ تحذير RSI عند {c['rsi_warn']:.0f} | أقل قوة للتنبيه: {c['min_strength']}/10\nأكبر حركة 5د حالياً: {top_mover()}\n⏱ الخط البدري: {'شغال' if c.get('ign_on', 1) else 'موقوف'} ({ign_day['n']}/{c['ign_max_per_day']} النهارده) | 💾 الحالة: {'محفوظة' if state_persistent() else 'مش محفوظة'} ({STATE_FILE}) | تشغيل رقم {S.get('boots', 0)}" + (f"\nآخر خطأ: {health['last_error']}" if health['last_error'] else ""))
    elif cmd == "/test":
        ok = send("🧪 تنبيه تجريبي: BTC/USDT\n🔥 قوية: حجم: 5x المعتاد، اختراق\nلو وصلتك الرسالة دي والأزرار، التنبيهات بتشتغل.", [{"text": "👍 مفيد", "callback_data": "fb:test:up"}, {"text": "👎 مش مفيد", "callback_data": "fb:test:down"}])
        if not ok: print("test failed")
    elif cmd == "/settings": reply("\n".join(f"{k} = {v}" for k, v in c.items()))
    elif cmd == "/pause": c["paused"] = True; save(); reply("تم الإيقاف المؤقت.")
    elif cmd == "/resume": c["paused"] = False; save(); reply("رجع يشتغل.")
    elif cmd == "/pre": c["pre_on"] = not c["pre_on"]; save(); reply("🎯 قائمة المراقبة: " + ("شغالة" if c["pre_on"] else "موقوفة"))
    elif cmd == "/ign":
        c["ign_on"] = 0 if c.get("ign_on", 1) else 1; save()
        reply("⏱ الخط البدري: " + ("شغال" if c["ign_on"] else "موقوف"))
    elif cmd == "/mode":
        target = parts[1] if len(parts) > 1 and parts[1] in ("strong", "all") else ("all" if c["min_score"] == 3 else "strong")
        c["min_score"] = 3 if target == "strong" else 1; last_alert.clear(); pump_anchor.clear(); save(); reply("تمام: " + ("القوية بس" if target == "strong" else "كل التنبيهات"))
    elif cmd == "/reset": S["cfg"] = dict(DEFAULTS); last_alert.clear(); save(); reply("رجعت الإعدادات الأصلية.")
    elif cmd == "/set" and len(parts) == 3 and parts[1] in DEFAULTS:
        try:
            v = type(DEFAULTS[parts[1]])(parts[2] if not isinstance(DEFAULTS[parts[1]], bool) else parts[2].lower() in ("1", "true", "yes"))
            c[parts[1]] = v; last_alert.clear(); pump_anchor.clear(); save(); reply(f"{parts[1]} = {v}")
        except Exception: reply("قيمة غير صحيحة.")
    elif cmd == "/stats":
        al = S["alerts"]; ok1 = [a for a in al if a["r1h"]]; fb = [a for a in al if a["fb"]]
        lines = [f"تنبيهات: {len(al)} | اتتابعت بعد ساعة: {len(ok1)} | صح: {sum(a['r1h']['ok'] for a in ok1)}",
                 f"تقييمك: 👍 {sum(a['fb']=='up' for a in fb)}  👎 {sum(a['fb']=='down' for a in fb)}"]
        for k, e in S["stats"].get("types", {}).items(): lines.append(f"{k}: {e['ok']}/{e['n']} صح بعد ساعة")
        pr = [a for a in al if a["kinds"] == ["pre"] and a.get("r2h")]
        if pr: lines.append(f"🎯 المراقبة: {len(pr)} اتتابعت ساعتين | وصلت +5%: {sum(a['r2h']['max']>=5 for a in pr)} | +10%: {sum(a['r2h']['max']>=10 for a in pr)}")
        reply("\n".join(lines))
    else: reply(HELP)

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
        pump_scan(); pre_scan(); ign_scan()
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
    if not DRY:
        threading.Thread(target=poll_telegram, daemon=True).start()
        try:
            tg("setMyCommands", commands=[{"command": "status", "description": "حالة البوت"}, {"command": "stats", "description": "أداء التنبيهات"},
                                          {"command": "test", "description": "تنبيه تجريبي"}, {"command": "pause", "description": "إيقاف مؤقت"},
                                          {"command": "resume", "description": "تشغيل"}, {"command": "pre", "description": "تبديل قائمة المراقبة 🎯"},
                                          {"command": "mode", "description": "تبديل الوضع"}, {"command": "settings", "description": "الإعدادات"}])
        except Exception as e: print("setMyCommands fail", e)
    check_listings()
    S["boots"] = int(S.get("boots", 0)) + 1; save()
    on_vol = state_persistent()
    print(f"[boot #{S['boots']}] state={STATE_FILE} persistent={on_vol}", flush=True)
    _boot = (f"🔄 تشغيل رقم {S['boots']}.\n"
             + ("💾 الإعدادات وسجل التنبيهات محفوظين على مساحة دائمة." if on_vol else
                "⚠️ الإعدادات وسجل التنبيهات مش محفوظين: أي نشر هيمسحهم. ركبي Volume في Railway وحددي STATE_FILE."))
    if S["chat_id"] or DRY: send("✅ البوت اشتغل ويراقب Binance. اكتبي /help للأوامر.\n" + _boot)
    else: print("Waiting for /start in Telegram..."); print(_boot)
    t0 = time.time()
    while True:
        loop = time.time(); cycle()
        if a.seconds and time.time() - t0 > a.seconds: break
        time.sleep(max(1, S["cfg"]["scan_every"] - (time.time() - loop)))
    save(); print("done; alerts:", len(S["alerts"]), "symbols:", len(symbols_known))
if __name__ == "__main__": main()
