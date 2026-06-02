from __future__ import annotations

import json
import urllib.parse
import urllib.request

GAMMA = 'https://gamma-api.polymarket.com'
_TIMEOUT = 10
_LIMIT = 5
_FETCH_EVENTS = 30
_CRYPTO_TAG_ID = '21'
_UA = 'Mozilla/5.0 (decision-ledger/0.1; +https://example.local)'

_SYMBOL_TO_KEYWORDS = dict(
    BTC=('bitcoin', 'btc'),
    ETH=('ethereum', 'eth'),
)


def _parse_outcome_prices(raw):
    if raw is None:
        return []
    if isinstance(raw, list):
        seq = raw
    elif isinstance(raw, str):
        try:
            seq = json.loads(raw)
        except json.JSONDecodeError:
            return []
    else:
        return []
    out = []
    for item in seq:
        try:
            out.append(float(item))
        except (TypeError, ValueError):
            continue
    return out


def _matches(title, keywords):
    t = (title or '').lower()
    return any(kw in t for kw in keywords)


def _coerce_float(raw):
    try:
        return float(raw or 0.0)
    except (TypeError, ValueError):
        return 0.0


def snapshot(symbol):
    kws = _SYMBOL_TO_KEYWORDS.get(symbol.upper())
    if kws is None:
        raise ValueError('polymarket: unsupported symbol ' + repr(symbol))
    params = dict(
        tag_id=_CRYPTO_TAG_ID,
        active='true',
        closed='false',
        order='volume',
        ascending='false',
        limit=str(_FETCH_EVENTS),
    )
    url = GAMMA + '/events?' + urllib.parse.urlencode(params)
    headers = dict()
    headers['User-Agent'] = _UA
    headers['Accept'] = 'application/json'
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
        payload = json.loads(resp.read().decode())
    if not isinstance(payload, list):
        raise RuntimeError(
            'polymarket: unexpected payload type ' + type(payload).__name__
        )
    flattened = []
    for evt in payload:
        if not _matches(evt.get('title', ''), kws):
            continue
        evt_end = (evt.get('endDate') or '')[:10]
        for mkt in (evt.get('markets') or []):
            prices = _parse_outcome_prices(mkt.get('outcomePrices'))
            prob = prices[0] if prices else None
            volume = _coerce_float(mkt.get('volume'))
            row = dict()
            row['q'] = (mkt.get('question') or '')[:140]
            row['prob'] = prob
            row['volume'] = volume
            row['end'] = (mkt.get('endDate') or evt_end or '')[:10]
            flattened.append(row)
    flattened.sort(key=lambda m: m['volume'], reverse=True)
    return dict(top_markets=flattened[:_LIMIT])
