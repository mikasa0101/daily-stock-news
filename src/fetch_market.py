"""Market data fetching and anomaly detection (US / HK / CN A-shares).

Primary engine: Tencent Finance batch quote API (fast, single HTTP request, no rate limits).
Optional enrichment: yfinance (for 20-day avg volume ratio / fallback) & akshare (CN breadth/sectors).
"""

from __future__ import annotations

import concurrent.futures
import logging
import re
from dataclasses import dataclass, field
from typing import Any

import pandas as pd
import requests

logger = logging.getLogger(__name__)

TENCENT_INDEX_MAP = {
    "^GSPC": "us.INX",
    "^IXIC": "us.IXIC",
    "^DJI": "us.DJI",
    "^HXC": "usHXC",
    "^VIX": "us.VIX",
    "^HSI": "hkHSI",
    "^HSTECH": "hkHSTECH",
}


@dataclass
class QuoteItem:
    symbol: str
    name: str
    tag: str = ""
    price: float | None = None
    prev_close: float | None = None
    pct_change: float | None = None
    volume: float | None = None
    avg_volume_20d: float | None = None
    volume_ratio: float | None = None
    trade_date: str = ""
    anomalies: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass
class MarketSnapshot:
    market_key: str
    market_name: str
    indices: list[QuoteItem] = field(default_factory=list)
    watchlist: list[QuoteItem] = field(default_factory=list)
    anomalies: list[QuoteItem] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


def _to_tencent_code(symbol: str) -> str | None:
    if symbol in TENCENT_INDEX_MAP:
        return TENCENT_INDEX_MAP[symbol]
    if symbol.endswith(".HK"):
        num = symbol[:-3].zfill(5)
        return f"hk{num}"
    if symbol.endswith(".SS"):
        return f"sh{symbol[:-3]}"
    if symbol.endswith(".SZ"):
        return f"sz{symbol[:-3]}"
    if not symbol.startswith("^"):
        return f"us{symbol}"
    return None


def _safe_float(val: str) -> float | None:
    try:
        v = float(val)
        return v
    except (ValueError, TypeError):
        return None


def _parse_trade_date(raw: str) -> str:
    raw = (raw or "").strip()
    if not raw:
        return ""
    m = re.search(r"(\d{4})[-/]?(\d{2})[-/]?(\d{2})", raw)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return raw[:10]


def _fetch_tencent_quotes(symbols: list[str]) -> dict[str, dict[str, Any]]:
    """Fetch real-time / latest close quotes for US, HK, and CN symbols in one batch."""
    sym_to_tc: dict[str, str] = {}
    tc_to_sym: dict[str, str] = {}
    for sym in symbols:
        tc = _to_tencent_code(sym)
        if tc:
            sym_to_tc[sym] = tc
            tc_to_sym[tc] = sym

    if not sym_to_tc:
        return {}

    results: dict[str, dict[str, Any]] = {}
    tc_list = list(sym_to_tc.values())

    # Batch in chunks of 40 to keep URL concise
    for i in range(0, len(tc_list), 40):
        chunk = tc_list[i : i + 40]
        url = f"https://qt.gtimg.cn/q={','.join(chunk)}"
        try:
            resp = requests.get(url, timeout=12)
            resp.raise_for_status()
            resp.encoding = "gbk"
            for line in resp.text.splitlines():
                line = line.strip()
                if not line or '="' not in line:
                    continue
                lhs, rhs = line.split('="', 1)
                tc_code = lhs.replace("v_", "").strip()
                payload = rhs.rstrip('";')
                parts = payload.split("~")
                if len(parts) < 33:
                    continue

                sym = tc_to_sym.get(tc_code)
                if not sym:
                    continue

                price = _safe_float(parts[3])
                prev_close = _safe_float(parts[4])
                pct_change = _safe_float(parts[32])
                volume = _safe_float(parts[6])
                trade_date = _parse_trade_date(parts[30])

                if price is None or price == 0:
                    continue
                if pct_change is None and prev_close and prev_close > 0:
                    pct_change = (price - prev_close) / prev_close * 100.0

                results[sym] = {
                    "price": price,
                    "prev_close": prev_close,
                    "pct_change": pct_change,
                    "volume": volume,
                    "trade_date": trade_date,
                }
        except Exception as exc:
            logger.warning("Tencent Finance batch fetch failed: %s", exc)

    return results


def _run_with_timeout(fn, timeout_sec: float = 10.0):
    import threading

    result: dict[str, Any] = {}
    exc_box: dict[str, BaseException] = {}

    def _target():
        try:
            result["val"] = fn()
        except BaseException as e:
            exc_box["err"] = e

    t = threading.Thread(target=_target, daemon=True)
    t.start()
    t.join(timeout_sec)
    if t.is_alive():
        raise TimeoutError(f"Timed out after {timeout_sec}s")
    if "err" in exc_box:
        raise exc_box["err"]
    return result.get("val")


def _fetch_cn_akshare_extra(focus_sectors: list[str]) -> dict[str, Any]:
    """Optional A-share breadth & sector movers via akshare with hard timeout."""
    extra: dict[str, Any] = {}
    try:
        import akshare as ak  # type: ignore

        try:
            board_df = _run_with_timeout(ak.stock_board_industry_name_em, timeout_sec=12.0)
            if board_df is not None and not board_df.empty and "涨跌幅" in board_df.columns:
                board_df = board_df.copy()
                board_df["涨跌幅"] = pd.to_numeric(board_df["涨跌幅"], errors="coerce")
                board_df = board_df.dropna(subset=["涨跌幅"]).sort_values("涨跌幅", ascending=False)

                extra["sectors_top_up"] = board_df.head(5)[["板块名称", "涨跌幅"]].to_dict("records")
                extra["sectors_top_down"] = (
                    board_df.tail(5).sort_values("涨跌幅", ascending=True)[["板块名称", "涨跌幅"]].to_dict("records")
                )

                if focus_sectors:
                    pattern = "|".join(focus_sectors)
                    matched = board_df[board_df["板块名称"].astype(str).str.contains(pattern, case=False, na=False)]
                    if not matched.empty:
                        extra["focus_sectors"] = matched[["板块名称", "涨跌幅"]].head(8).to_dict("records")
        except Exception as exc:
            logger.info("akshare industry board skipped (non-fatal): %s", exc)

        try:
            spot_df = _run_with_timeout(ak.stock_zh_a_spot_em, timeout_sec=12.0)
            if spot_df is not None and not spot_df.empty and "涨跌幅" in spot_df.columns:
                pct = pd.to_numeric(spot_df["涨跌幅"], errors="coerce").dropna()
                amt = pd.to_numeric(spot_df.get("成交额", pd.Series(dtype=float)), errors="coerce").dropna()
                extra["breadth"] = {
                    "up": int((pct > 0).sum()),
                    "down": int((pct < 0).sum()),
                    "flat": int((pct == 0).sum()),
                    "limit_up": int((pct >= 9.8).sum()),
                    "limit_down": int((pct <= -9.8).sum()),
                    "total_amount_yi": round(float(amt.sum()) / 1e8, 1) if len(amt) else None,
                }
        except Exception as exc:
            logger.info("akshare A-share spot breadth skipped (non-fatal): %s", exc)

    except ImportError:
        logger.info("akshare not installed, skipping CN extra stats.")
    return extra


def _apply_anomalies(
    item: QuoteItem,
    pct_threshold: float,
    vol_threshold: float,
    is_index: bool,
) -> None:
    if item.pct_change is None:
        return
    if not is_index:
        if item.pct_change >= pct_threshold:
            item.anomalies.append(f"大涨 {item.pct_change:+.2f}%")
        elif item.pct_change <= -pct_threshold:
            item.anomalies.append(f"大跌 {item.pct_change:+.2f}%")
        if item.volume_ratio is not None and item.volume_ratio >= vol_threshold:
            item.anomalies.append(f"放量 {item.volume_ratio:.1f}x")
    else:
        idx_threshold = max(1.8, pct_threshold * 0.6)
        if abs(item.pct_change) >= idx_threshold:
            direction = "大涨" if item.pct_change > 0 else "大跌"
            item.anomalies.append(f"指数{direction} {item.pct_change:+.2f}%")


def fetch_markets(config: dict[str, Any], target_markets: list[str]) -> list[MarketSnapshot]:
    anomaly_cfg = config.get("anomaly", {})
    pct_th = float(anomaly_cfg.get("pct_change_threshold", 3.0))
    vol_th = float(anomaly_cfg.get("volume_ratio_threshold", 1.8))

    markets_cfg = config.get("markets", {})
    all_symbols: list[str] = []
    for key in target_markets:
        m = markets_cfg.get(key)
        if not m:
            continue
        for item in m.get("indices", []):
            all_symbols.append(item["symbol"])
        for item in m.get("watchlist", []):
            all_symbols.append(item["symbol"])

    unique_symbols = list(dict.fromkeys(all_symbols))
    logger.info("Fetching %d symbols via Tencent Finance batch API...", len(unique_symbols))
    tc_data = _fetch_tencent_quotes(unique_symbols)
    logger.info("Tencent Finance returned %d / %d symbols.", len(tc_data), len(unique_symbols))

    # Fallback to yfinance only for symbols missing from Tencent
    missing = [s for s in unique_symbols if s not in tc_data]
    if missing:
        logger.info("Falling back to yfinance for %d missing symbols: %s", len(missing), missing)
        try:
            import yfinance as yf

            df = yf.download(
                tickers=missing,
                period="5d",
                interval="1d",
                group_by="ticker",
                progress=False,
                threads=False,
            )
            multi = isinstance(df.columns, pd.MultiIndex)
            for sym in missing:
                try:
                    close_s = (
                        df[sym]["Close"].dropna()
                        if multi and sym in df.columns.get_level_values(0)
                        else df["Close"].dropna()
                    )
                    if len(close_s) >= 1:
                        latest = float(close_s.iloc[-1])
                        prev = float(close_s.iloc[-2]) if len(close_s) >= 2 else latest
                        tc_data[sym] = {
                            "price": latest,
                            "prev_close": prev,
                            "pct_change": (latest - prev) / prev * 100.0 if prev else 0.0,
                            "volume": None,
                            "trade_date": str(close_s.index[-1])[:10],
                        }
                except Exception:
                    continue
        except Exception as exc:
            logger.warning("yfinance fallback skipped: %s", exc)

    snapshots: list[MarketSnapshot] = []
    for key in target_markets:
        m = markets_cfg.get(key)
        if not m:
            continue

        snap = MarketSnapshot(market_key=key, market_name=m.get("name", key.upper()))

        for idx in m.get("indices", []):
            sym = idx["symbol"]
            q = QuoteItem(symbol=sym, name=idx["name"], tag="指数")
            data = tc_data.get(sym)
            if data:
                q.price = data["price"]
                q.prev_close = data["prev_close"]
                q.pct_change = data["pct_change"]
                q.volume = data["volume"]
                q.trade_date = data["trade_date"]
                _apply_anomalies(q, pct_th, vol_th, is_index=True)
            else:
                q.error = "无行情数据"
            snap.indices.append(q)
            if q.anomalies:
                snap.anomalies.append(q)

        for stock in m.get("watchlist", []):
            sym = stock["symbol"]
            q = QuoteItem(symbol=sym, name=stock["name"], tag=stock.get("tag", ""))
            data = tc_data.get(sym)
            if data:
                q.price = data["price"]
                q.prev_close = data["prev_close"]
                q.pct_change = data["pct_change"]
                q.volume = data["volume"]
                q.trade_date = data["trade_date"]
                _apply_anomalies(q, pct_th, vol_th, is_index=False)
            else:
                q.error = "无行情数据"
            snap.watchlist.append(q)
            if q.anomalies:
                snap.anomalies.append(q)

        snap.watchlist.sort(
            key=lambda x: x.pct_change if x.pct_change is not None else -9999.0,
            reverse=True,
        )

        if key == "cn":
            snap.extra = _fetch_cn_akshare_extra(m.get("focus_sectors", []))

        snapshots.append(snap)

    return snapshots
