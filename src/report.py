"""Markdown report builder with optional OpenAI-compatible LLM summary."""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from src.fetch_market import MarketSnapshot, QuoteItem
from src.fetch_news import NewsItem

logger = logging.getLogger(__name__)


def _fmt_pct(pct: float | None) -> str:
    if pct is None:
        return "N/A"
    icon = "🔴" if pct > 0 else ("🟢" if pct < 0 else "⚪")
    return f"{icon} {pct:+.2f}%"


def _fmt_price(price: float | None) -> str:
    if price is None:
        return "N/A"
    if price >= 1000:
        return f"{price:,.2f}"
    return f"{price:.2f}"


def _generate_llm_summary(raw_report: str) -> str | None:
    """Optional concise AI summary if LLM_API_KEY is configured in env."""
    api_key = os.getenv("LLM_API_KEY", "").strip()
    if not api_key:
        return None

    base_url = os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
    model = os.getenv("LLM_MODEL", "deepseek-chat")

    prompt = (
        "你是一名专注半导体、AI与存储行业的资深投研助手。请根据以下今日市场数据与新闻，"
        "提炼出3~4条最核心的结论（总字数控制在180字以内），重点突出：\n"
        "1. 市场整体情绪与半导体/AI/存储主线表现；\n"
        "2. 最值得留意的异动个股（如美股龙头、NBIS、腾讯、MiniMax、智谱等）；\n"
        "3. 最重要的一两条行业催化新闻。\n"
        "直接输出要点列表，不要客套话。\n\n"
        f"{raw_report[:6000]}"
    )

    try:
        resp = requests.post(
            f"{base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.3,
                "max_tokens": 350,
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"].strip()
    except Exception as exc:
        logger.warning("LLM summary generation failed (non-fatal): %s", exc)
        return None


def build_report(
    mode: str,
    snapshots: list[MarketSnapshot],
    news_grouped: dict[str, list[NewsItem]],
) -> tuple[str, str]:
    """Return (title, markdown_body)."""
    bj_now = datetime.now(timezone(timedelta(hours=8)))
    date_str = bj_now.strftime("%Y-%m-%d")
    short_date = bj_now.strftime("%m-%d")
    time_str = bj_now.strftime("%H:%M")

    mode_titles = {
        "morning": f"📊 美股早报 & AI半导体异动 ({short_date})",
        "evening": f"📊 A股+港股复盘 & AI半导体异动 ({short_date})",
        "all": f"📊 全球三市全景 & AI半导体异动 ({short_date})",
    }
    title = mode_titles.get(mode, f"📊 财经日报 ({short_date})")

    lines: list[str] = []
    lines.append(f"# {title}")
    lines.append(f"> 生成时间：{date_str} {time_str} (北京时间) | 聚焦：半导体 · AI · 存储")
    lines.append("")

    # 1. Anomaly Radar (Top Priority)
    all_anomalies: list[tuple[str, QuoteItem]] = []
    for snap in snapshots:
        for item in snap.anomalies:
            all_anomalies.append((snap.market_name, item))

    lines.append("## 🚨 今日异动雷达")
    if all_anomalies:
        for market_name, item in all_anomalies:
            tags = " / ".join(item.anomalies)
            tag_label = f"[{item.tag}]" if item.tag else ""
            lines.append(
                f"- **{item.name}** `{item.symbol}` {tag_label}（{market_name}）："
                f"{_fmt_price(item.price)}（{_fmt_pct(item.pct_change)}）— **{tags}**"
            )
    else:
        lines.append("- 重点关注标的无显著涨跌或放量异动，整体走势平稳。")
    lines.append("")

    # 2. Market Snapshots
    for snap in snapshots:
        lines.append(f"## 📈 {snap.market_name}")

        # Indices
        if snap.indices:
            lines.append("### 大盘指数")
            lines.append("| 指数 | 最新价 | 涨跌幅 | 交易日 |")
            lines.append("| :--- | ---: | ---: | :---: |")
            for idx in snap.indices:
                lines.append(
                    f"| {idx.name} | {_fmt_price(idx.price)} | {_fmt_pct(idx.pct_change)} | {idx.trade_date or '-'} |"
                )
            lines.append("")

        # Extra A-share market breadth & sectors (when akshare succeeded)
        if snap.extra:
            breadth = snap.extra.get("breadth")
            if breadth:
                amt_txt = f"，两市成交额 **{breadth['total_amount_yi']}亿**" if breadth.get("total_amount_yi") else ""
                lines.append(
                    f"**市场情绪**：上涨 {breadth['up']} 家 / 下跌 {breadth['down']} 家 "
                    f"（涨停 {breadth['limit_up']} / 跌停 {breadth['limit_down']}）{amt_txt}"
                )
                lines.append("")

            focus_sec = snap.extra.get("focus_sectors")
            if focus_sec:
                sec_str = " · ".join(
                    f"{s['板块名称']}({s['涨跌幅']:+.2f}%)" for s in focus_sec
                )
                lines.append(f"**重点跟踪板块**：{sec_str}")
                lines.append("")

            top_up = snap.extra.get("sectors_top_up")
            top_down = snap.extra.get("sectors_top_down")
            if top_up and top_down:
                up_str = "、".join(f"{s['板块名称']}({s['涨跌幅']:+.2f}%)" for s in top_up)
                dn_str = "、".join(f"{s['板块名称']}({s['涨跌幅']:+.2f}%)" for s in top_down)
                lines.append(f"- 领涨板块：{up_str}")
                lines.append(f"- 领跌板块：{dn_str}")
                lines.append("")

        # Watchlist
        if snap.watchlist:
            lines.append("### 重点标的追踪")
            lines.append("| 名称 | 代码 | 方向 | 最新价 | 涨跌幅 | 量比(20D) |")
            lines.append("| :--- | :--- | :--- | ---: | ---: | ---: |")
            for st in snap.watchlist:
                vol_str = f"{st.volume_ratio:.2f}x" if st.volume_ratio is not None else "-"
                if st.volume_ratio is not None and st.volume_ratio >= 1.8:
                    vol_str = f"**{vol_str}🔥**"
                lines.append(
                    f"| {st.name} | `{st.symbol}` | {st.tag or '-'} | "
                    f"{_fmt_price(st.price)} | {_fmt_pct(st.pct_change)} | {vol_str} |"
                )
            lines.append("")

    # 3. Curated News
    lines.append("## 📰 核心资讯（半导体 · AI · 存储）")
    if news_grouped:
        for topic_name, items in news_grouped.items():
            lines.append(f"### {topic_name}")
            for n in items:
                time_badge = f" `{n.published}`" if n.published else ""
                if n.url:
                    lines.append(f"- [{n.title}]({n.url}) — *{n.source}*{time_badge}")
                else:
                    lines.append(f"- {n.title} — *{n.source}*{time_badge}")
            lines.append("")
    else:
        lines.append("- 暂无最新匹配资讯。")
        lines.append("")

    raw_body = "\n".join(lines)

    # Optional AI summary injected near the top
    ai_summary = _generate_llm_summary(raw_body)
    if ai_summary:
        insert_block = f"## 🤖 AI 核心速览\n{ai_summary}\n\n"
        marker = "## 🚨 今日异动雷达"
        raw_body = raw_body.replace(marker, insert_block + marker, 1)

    return title, raw_body
