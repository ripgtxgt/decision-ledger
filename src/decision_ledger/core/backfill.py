"""Backfill historical bars from OKX public REST into data/snapshots.jsonl.

Fills the calibration gap: backtest.py replays snapshots.jsonl, but that log
only contains live samples captured since the systemd timer started, so
prompt/horizon tuning had no real history to lean on. This module pulls
OKX BTC-USDT-SWAP / ETH-USDT-SWAP kline + funding-rate history + open-interest
history + long/short account ratio for the requested window, computes a
14-period RSI locally from closes, and writes one row per closed bar in the
same schema as snapshot_log.append().

Binance fapi is geo-blocked (HTTP 451) from US-located EC2 instances, so we
route through OKX public REST which is accessible from the same hosts that
already run the live snapshot pipeline.

OKX public coverage (no API key):
  - /api/v5/market/history-candles                          : full history
  - /api/v5/public/funding-rate-history                     : full history
  - /api/v5/rubik/stat/contracts/open-interest-history      : last ~3 months
  - /api/v5/rubik/stat/contracts/long-short-account-ratio-contract : last ~3 months

For bars older than the rubik retention window the OI / LSR fields are
written as None; backtest already tolerates missing fapi fields via
core.backtest._safe.

Rows are written in chronological order. Existing rows in the target file
are preserved; backfill rows for the same (ts, symbol) pair are deduped
(file rows win - we never overwrite a real live capture).
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

_DATA_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "data")
)
_SNAPSHOTS = os.path.join(_DATA_DIR, "snapshots.jsonl")

_SYMBOL_TO_OKX = {"BTC": "BTC-USDT-SWAP", "ETH": "ETH-USDT-SWAP"}
_INTERVAL_HOURS = {"1h": 1, "4h": 4, "1d": 24}
_OKX_KLINE_BAR = {"1h": "1H", "4h": "4H", "1d": "1D"}
_OKX_RUBIK_PERIOD = {"1h": "1H", "4h": "4H", "1d": "1D"}
_OKX_PAGE_LIMIT = 100
_PAUSE_BETWEEN_PAGES = 0.25
_HTTP_TIMEOUT = 15.0
_API_BASE = os.environ.get("OKX_REST_BASE", "https://www.okx.com").rstrip("/")
_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def _http_get(path: str, params: dict) -> dict:
    qs = urllib.parse.urlencode(params)
    url = f"{_API_BASE}{path}?{qs}" if qs else f"{_API_BASE}{path}"
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if payload.get("code") not in ("0", 0):
        raise RuntimeError(f"OKX {path} code={payload.get('code')} msg={payload.get('msg')}")
    return payload


def _isoz(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def _now_ms() -> int:
    return int(time.time() * 1000)


def _rsi_series(closes: list[float], period: int = 14) -> list[float | None]:
    n = len(closes)
    out: list[float | None] = [None] * n
    if n <= period:
        return out
    gains = 0.0
    losses = 0.0
    for i in range(1, period + 1):
        delta = closes[i] - closes[i - 1]
        if delta >= 0:
            gains += delta
        else:
            losses += -delta
    avg_gain = gains / period
    avg_loss = losses / period
    if avg_loss == 0:
        out[period] = 100.0
    else:
        rs = avg_gain / avg_loss
        out[period] = 100.0 - (100.0 / (1.0 + rs))
    for i in range(period + 1, n):
        delta = closes[i] - closes[i - 1]
        gain = max(delta, 0.0)
        loss = max(-delta, 0.0)
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        if avg_loss == 0:
            out[i] = 100.0
        else:
            rs = avg_gain / avg_loss
            out[i] = 100.0 - (100.0 / (1.0 + rs))
    return out


def _fetch_klines(inst_id: str, bar: str, start_ms: int, end_ms: int) -> list[dict]:
    """Walk OKX /api/v5/market/history-candles backwards until we cross start_ms.

    OKX returns newest-first; pagination uses `after` (= "older than this ts").
    """
    out: dict[int, float] = {}
    after_param: int | None = None
    last_oldest: int | None = None
    while True:
        params: dict = {"instId": inst_id, "bar": bar, "limit": _OKX_PAGE_LIMIT}
        if after_param is not None:
            params["after"] = after_param
        payload = _http_get("/api/v5/market/history-candles", params)
        rows = payload.get("data") or []
        if not rows:
            break
        oldest_in_page = None
        for row in rows:
            try:
                ts = int(row[0])
                close = float(row[4])
            except (IndexError, TypeError, ValueError):
                continue
            if ts > end_ms or ts < start_ms:
                if ts < start_ms:
                    oldest_in_page = ts
                continue
            out[ts] = close
            oldest_in_page = ts if oldest_in_page is None else min(oldest_in_page, ts)
        if oldest_in_page is None:
            break
        if oldest_in_page <= start_ms:
            break
        if last_oldest is not None and oldest_in_page >= last_oldest:
            break
        last_oldest = oldest_in_page
        after_param = oldest_in_page
        if len(rows) < _OKX_PAGE_LIMIT:
            break
        time.sleep(_PAUSE_BETWEEN_PAGES)
    return [{"t": t, "c": out[t]} for t in sorted(out.keys())]


def _fetch_funding(inst_id: str, start_ms: int, end_ms: int) -> list[tuple[int, float]]:
    """Walk /api/v5/public/funding-rate-history backwards.

    OKX pagination here also uses `after` (older than this fundingTime).
    """
    out: dict[int, float] = {}
    after_param: int | None = None
    last_oldest: int | None = None
    while True:
        params: dict = {"instId": inst_id, "limit": _OKX_PAGE_LIMIT}
        if after_param is not None:
            params["after"] = after_param
        payload = _http_get("/api/v5/public/funding-rate-history", params)
        rows = payload.get("data") or []
        if not rows:
            break
        oldest_in_page = None
        for row in rows:
            try:
                ts = int(row.get("fundingTime", 0))
                rate = float(row.get("realizedRate") or row.get("fundingRate") or 0.0)
            except (TypeError, ValueError):
                continue
            if ts == 0:
                continue
            if ts > end_ms:
                continue
            if ts < start_ms:
                oldest_in_page = ts
                continue
            out[ts] = rate
            oldest_in_page = ts if oldest_in_page is None else min(oldest_in_page, ts)
        if oldest_in_page is None:
            break
        if oldest_in_page <= start_ms:
            break
        if last_oldest is not None and oldest_in_page >= last_oldest:
            break
        last_oldest = oldest_in_page
        after_param = oldest_in_page
        if len(rows) < _OKX_PAGE_LIMIT:
            break
        time.sleep(_PAUSE_BETWEEN_PAGES)
    return sorted(out.items())


def _fetch_oi_hist(inst_id: str, period: str, start_ms: int, end_ms: int) -> dict[int, float]:
    """Best-effort /api/v5/rubik/stat/contracts/open-interest-history (~3mo window)."""
    out: dict[int, float] = {}
    after_param: int | None = None
    last_oldest: int | None = None
    while True:
        params: dict = {
            "instId": inst_id,
            "period": period,
            "limit": _OKX_PAGE_LIMIT,
        }
        if after_param is not None:
            params["end"] = after_param
        try:
            payload = _http_get(
                "/api/v5/rubik/stat/contracts/open-interest-history", params
            )
        except Exception:
            return out
        rows = payload.get("data") or []
        if not rows:
            break
        oldest_in_page = None
        for row in rows:
            try:
                ts = int(row[0])
                oi = float(row[1])
            except (IndexError, TypeError, ValueError):
                continue
            if ts > end_ms:
                continue
            if ts < start_ms:
                oldest_in_page = ts
                continue
            out[ts] = oi
            oldest_in_page = ts if oldest_in_page is None else min(oldest_in_page, ts)
        if oldest_in_page is None:
            break
        if oldest_in_page <= start_ms:
            break
        if last_oldest is not None and oldest_in_page >= last_oldest:
            break
        last_oldest = oldest_in_page
        after_param = oldest_in_page
        if len(rows) < _OKX_PAGE_LIMIT:
            break
        time.sleep(_PAUSE_BETWEEN_PAGES)
    return out


def _fetch_lsr_hist(inst_id: str, period: str, start_ms: int, end_ms: int) -> dict[int, float]:
    """Best-effort /api/v5/rubik/stat/contracts/long-short-account-ratio-contract."""
    out: dict[int, float] = {}
    after_param: int | None = None
    last_oldest: int | None = None
    while True:
        params: dict = {
            "instId": inst_id,
            "period": period,
            "limit": _OKX_PAGE_LIMIT,
        }
        if after_param is not None:
            params["end"] = after_param
        try:
            payload = _http_get(
                "/api/v5/rubik/stat/contracts/long-short-account-ratio-contract", params
            )
        except Exception:
            return out
        rows = payload.get("data") or []
        if not rows:
            break
        oldest_in_page = None
        for row in rows:
            try:
                ts = int(row[0])
                ratio = float(row[1])
            except (IndexError, TypeError, ValueError):
                continue
            if ts > end_ms:
                continue
            if ts < start_ms:
                oldest_in_page = ts
                continue
            out[ts] = ratio
            oldest_in_page = ts if oldest_in_page is None else min(oldest_in_page, ts)
        if oldest_in_page is None:
            break
        if oldest_in_page <= start_ms:
            break
        if last_oldest is not None and oldest_in_page >= last_oldest:
            break
        last_oldest = oldest_in_page
        after_param = oldest_in_page
        if len(rows) < _OKX_PAGE_LIMIT:
            break
        time.sleep(_PAUSE_BETWEEN_PAGES)
    return out


def _funding_for_bar(funding_rows: list[tuple[int, float]], bar_open_ms: int,
                     bar_close_ms: int) -> float | None:
    """Most recent funding rate whose fundingTime <= bar_close_ms.

    Matches live snapshot semantics: binance_fapi.funding_rate returns the
    latest published rate at sample time, not the rate that landed inside
    this specific bar. Carrying forward keeps every bar populated even on
    intervals (4h, 1h) where most bars contain no funding event.
    """
    latest: float | None = None
    for ts, rate in funding_rows:
        if ts <= bar_close_ms:
            latest = rate
        else:
            break
    return latest


def _existing_keys(path: str) -> set:
    keys = set()
    if not os.path.exists(path):
        return keys
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            ts = row.get("ts")
            sym = row.get("symbol")
            if ts and sym:
                keys.add((ts, sym))
    return keys


def backfill_symbol(symbol: str, days: int = 180, interval: str = "4h",
                    out_path: str | None = None) -> dict:
    if symbol not in _SYMBOL_TO_OKX:
        raise ValueError("symbol must be one of {}".format(
            sorted(_SYMBOL_TO_OKX)
        ))
    if interval not in _INTERVAL_HOURS:
        raise ValueError("interval must be one of {}".format(
            sorted(_INTERVAL_HOURS)
        ))
    inst_id = _SYMBOL_TO_OKX[symbol]
    hours = _INTERVAL_HOURS[interval]
    bar_ms = hours * 3_600_000
    end_ms = _now_ms()
    start_ms = end_ms - days * 24 * 3_600_000

    klines = _fetch_klines(inst_id, _OKX_KLINE_BAR[interval], start_ms, end_ms)
    funding = _fetch_funding(inst_id, start_ms, end_ms)
    oi = _fetch_oi_hist(inst_id, _OKX_RUBIK_PERIOD[interval], start_ms, end_ms)
    lsr = _fetch_lsr_hist(inst_id, _OKX_RUBIK_PERIOD[interval], start_ms, end_ms)

    closes: list[float] = []
    bar_ts: list[int] = []
    for k in klines:
        try:
            closes.append(float(k["c"]))
            bar_ts.append(int(k["t"]))
        except (KeyError, TypeError, ValueError):
            continue
    rsi = _rsi_series(closes, period=14)

    target = out_path or _SNAPSHOTS
    os.makedirs(os.path.dirname(target), exist_ok=True)
    existing = _existing_keys(target)

    appended = 0
    skipped = 0
    with open(target, "a", encoding="utf-8") as fh:
        for i, t_ms in enumerate(bar_ts):
            ts_iso = _isoz(t_ms)
            if (ts_iso, symbol) in existing:
                skipped += 1
                continue
            close = closes[i]
            prev_oi = oi.get(bar_ts[i - 1]) if i > 0 else None
            cur_oi = oi.get(t_ms)
            oi_change = None
            if prev_oi and cur_oi:
                oi_change = (cur_oi - prev_oi) / prev_oi
            funding_val = _funding_for_bar(funding, t_ms, t_ms + bar_ms)
            row = {
                "ts": ts_iso,
                "symbol": symbol,
                "spot": {"price": close, "rsi": rsi[i]},
                "fapi": {
                    "price": close,
                    "funding": funding_val,
                    "oi_change_1h": oi_change,
                    "long_short_ratio": lsr.get(t_ms),
                },
                "errors": {},
                "source": "okx_backfill",
            }
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            existing.add((ts_iso, symbol))
            appended += 1

    return {
        "symbol": symbol,
        "interval": interval,
        "days": days,
        "bars_fetched": len(bar_ts),
        "funding_events": len(funding),
        "oi_points": len(oi),
        "lsr_points": len(lsr),
        "appended": appended,
        "skipped_existing": skipped,
        "target": target,
    }


def backfill(symbols=("BTC", "ETH"), days: int = 180, interval: str = "4h",
             out_path: str | None = None) -> list[dict]:
    return [backfill_symbol(sym, days=days, interval=interval,
                            out_path=out_path) for sym in symbols]
