"""화면 구성 요소 (요구사항 4장)."""
from __future__ import annotations

import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

UP, DOWN, FLAT = "#d6293e", "#1e5bd6", "#8a8f98"  # 국내 증시 관례: 상승 빨강, 하락 파랑
BADGE = {"호재": UP, "악재": DOWN, "중립": FLAT}
# 차트 기간 버튼의 이름과 달력 기준 일수.
PERIODS = {"1주": 7, "1개월": 30, "3개월": 91}
MARKET_NAMES = {"KOSPI": "코스피", "KOSDAQ": "코스닥", "KONEX": "코넥스"}

# 지표 이름 옆 도움말. 투자 초보 관람객도 이해할 수 있는 문장으로 쓴다.
TOOLTIPS = {
    "시가총액": "회사 전체의 가격입니다. 주가 × 발행 주식 수로 계산합니다.",
    "거래량": "가장 최근 거래일에 사고팔린 주식 수입니다. 많을수록 관심이 많다는 뜻입니다.",
    "PER": "주가수익비율. 주가가 1주당 순이익의 몇 배인지 나타냅니다. 같은 업종끼리 비교했을 때 낮으면 이익에 비해 싸다고 봅니다. 적자 기업은 계산할 수 없어 \"-\"로 표시됩니다.",
    "PBR": "주가순자산비율. 주가가 1주당 순자산(자본)의 몇 배인지 나타냅니다. 1보다 낮으면 장부상 자산보다 싸게 거래된다는 뜻입니다.",
    "52주 최고": "최근 1년(52주) 동안 가장 높았던 가격입니다.",
    "52주 최저": "최근 1년(52주) 동안 가장 낮았던 가격입니다.",
}

# 화면 디자인. fs-로 시작하는 클래스는 이 프로젝트에서 만든 것이고, data-testid는 Streamlit 내부 요소를 가리킨다.
# st-key-fs-indicator-cards는 st.container(key="fs-indicator-cards")에 Streamlit이 붙여 주는 클래스다.
# !important는 Streamlit 기본 스타일을 덮어쓰기 위해 쓴다.
CSS = """
<style>
[data-testid="stToolbarActions"], [data-testid="stDecoration"] {display: none !important;}
[data-testid="stHeader"] {height: 2.5rem !important; background: transparent !important;}
.stMainBlockContainer.block-container {padding-top: 1.75rem !important; padding-bottom: 1rem !important;}
.fs-name {font-size: 1.75rem; font-weight: 700; margin: 0;}
.fs-sub {color: #6b7280; font-size: 0.95rem; margin-left: 0.4rem;}
.fs-price {font-size: 2.1rem; font-weight: 700; line-height: 1.2;}
.fs-change {font-size: 1.05rem; font-weight: 600; margin-left: 0.6rem;}
.fs-section {font-weight: 700; font-size: 1.1rem; margin: 0.6rem 0 0.3rem;}
.fs-bar {display: flex; height: 26px; border-radius: 6px; overflow: hidden; margin: 0.3rem 0 0.4rem;}
.fs-bar div {display: flex; align-items: center; justify-content: center; color: #fff;
             font-size: 0.8rem; font-weight: 600; white-space: nowrap; overflow: hidden;}
.fs-legend {display: flex; gap: 1rem; font-size: 0.9rem; color: #4b5563;}
.fs-dot {display: inline-block; width: 0.7rem; height: 0.7rem; border-radius: 50%; margin-right: 0.3rem;}
.fs-badge {display: inline-block; padding: 0.1rem 0.55rem; border-radius: 999px; color: #fff;
           font-size: 0.8rem; font-weight: 700; margin-right: 0.45rem; vertical-align: 2px;}
.fs-title a {font-weight: 650; font-size: 1.02rem; color: inherit; text-decoration: none;}
.fs-title a:hover {text-decoration: underline;}
.fs-meta {color: #6b7280; font-size: 0.82rem; margin: 0.15rem 0 0.35rem;}
.fs-summary {margin: 0 0 0.3rem 0; padding: 0; list-style: none; font-size: 0.93rem;}
.fs-summary li {margin-bottom: 0.15rem;}
.fs-judge {color: #6b7280; font-size: 0.82rem;}
.fs-footer {color: #9ca3af; font-size: 0.8rem; text-align: center; margin-top: 1.5rem;
            border-top: 1px solid rgba(128,128,128,0.2); padding-top: 0.7rem;}
/* 스크롤 없이 투자 지표까지 보이도록 카드를 낮게 만들고, 좁아도 값이 잘리지 않게 줄바꿈을 허용한다. */
.st-key-fs-indicator-cards {gap: 0.5rem !important;}
.st-key-fs-indicator-cards [data-testid="stMetric"] {padding: 0 !important;}
.st-key-fs-indicator-cards [data-testid="stMetric"] > div {padding: 0.45rem 0.6rem !important;}
.st-key-fs-indicator-cards [data-testid="stMetricLabel"] p {font-size: 0.88rem !important;}
.st-key-fs-indicator-cards [data-testid="stMetricValue"] {font-size: 1.2rem !important; font-weight: 700; padding: 0 !important;}
.st-key-fs-indicator-cards [data-testid="stMetricValue"] p {white-space: normal !important; line-height: 1.3 !important;}
@media (max-width: 1365px) {
    .st-key-fs-indicator-cards [data-testid="stMetricValue"] {font-size: 1.05rem !important;}
}
.fs-list {display: none;}
.fs-list details {border-bottom: 1px solid rgba(128,128,128,0.2);}
.fs-list summary {display: flex; justify-content: space-between; align-items: baseline; gap: 1rem;
                  padding: 0.5rem 0.1rem; cursor: pointer; list-style: none;}
.fs-list summary::-webkit-details-marker {display: none;}
.fs-list-label {color: #6b7280; font-size: 0.92rem; white-space: nowrap;}
.fs-list-label::after {content: " ⓘ"; font-size: 0.75rem; opacity: 0.7;}
.fs-list-value {font-weight: 700; font-size: 1.02rem; text-align: right;}
.fs-list p {color: #6b7280; font-size: 0.82rem; margin: 0 0.1rem 0.5rem; padding: 0;}
/* Streamlit이 st.columns를 한 줄로 쌓는 폭에서 카드 대신 목록을 보여 준다. */
@media (max-width: 640px) {
    .st-key-fs-indicator-cards {display: none !important;}
    .fs-list {display: block;}
}
</style>
"""


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


# ---------- 숫자 표시 ----------
def won(v) -> str:
    return "-" if v is None else f"{v:,.0f}원"


def big_won(v) -> str:
    """시가총액: 조/억 단위"""
    if v is None:
        return "-"
    # 억 단위로 바꾼 뒤 10000으로 나눈 몫이 조, 나머지가 억이다. 예: 1,315조 4,127억 → (1315, 4127)
    jo, eok = divmod(round(v / 1e8), 10000)
    if jo:
        return f"{jo:,}조 {eok:,}억원" if eok else f"{jo:,}조원"
    return f"{eok:,}억원"


def big_won_short(v) -> str:
    """좁은 PC 카드용 시가총액: 1조 이상은 소수 첫째 자리까지만"""
    if v is None or v < 1e12:
        return big_won(v)
    return f"{v / 1e12:,.1f}조원"


def times(v) -> str:
    return "-" if v is None else f"{v:,.2f}배"


def shares(v) -> str:
    return "-" if v is None else f"{v:,.0f}주"


# 등락 값에 맞는 색. 상승 빨강, 하락 파랑, 보합 회색.
def color_of(change: float) -> str:
    return UP if change > 0 else DOWN if change < 0 else FLAT


# ---------- 왼쪽: 시세 ----------
def stock_header(stock: dict, quote: dict | None) -> None:
    # html.escape: 외부에서 온 글자가 HTML 태그로 해석되지 않게 막는다. 이 파일의 다른 곳도 같다.
    market = MARKET_NAMES.get(stock.get("market") or "", "-")
    st.markdown(
        f'<p class="fs-name">{html.escape(stock["name"])}'
        f'<span class="fs-sub">{stock["code"]} · {market}</span></p>',
        unsafe_allow_html=True,
    )
    if quote is None:
        st.markdown('<div class="fs-price">-</div>', unsafe_allow_html=True)
        return
    c = quote["change"]
    arrow = "▲" if c > 0 else "▼" if c < 0 else "-"
    st.markdown(
        f'<div class="fs-price" style="color:{color_of(c)}">{quote["close"]:,.0f}원'
        f'<span class="fs-change">{arrow} {abs(c):,.0f} ({quote["change_pct"]:+.2f}%)</span></div>'
        f'<div class="fs-meta">{quote["date"]} 종가 기준 · 전일 대비</div>',
        unsafe_allow_html=True,
    )


def price_chart(prices: pd.DataFrame, period: str) -> None:
    if prices.empty:
        st.info("시세 데이터가 없습니다.")
        return
    # 오늘이 아니라 마지막 거래일에서 기간만큼 거슬러 올라간다. 저장된 데이터만 있어도 기간이 맞게 나온다.
    start = prices.index[-1] - pd.Timedelta(days=PERIODS[period])
    df = prices[prices.index > start]
    # 선택한 기간의 처음과 끝을 비교해 선 색을 정한다.
    color = color_of(df["close"].iloc[-1] - df["close"].iloc[0])
    fig = go.Figure(go.Scatter(
        # 점이 적으면(1주) 날짜별 점을 함께 찍어 읽기 쉽게 한다.
        x=df.index, y=df["close"], mode="lines+markers" if len(df) <= 10 else "lines",
        line=dict(color=color, width=2.4), marker=dict(size=6),
        hovertemplate="%{x|%Y-%m-%d}<br>종가 %{y:,.0f}원<extra></extra>",
    ))
    fig.update_layout(
        height=230, margin=dict(l=8, r=8, t=8, b=8), showlegend=False,
        # 휴대폰에서 스크롤하다 차트가 확대·이동되지 않도록 줌과 드래그를 막는다.
        xaxis=dict(tickformat="%m/%d", showgrid=False, fixedrange=True),
        yaxis=dict(tickformat=",", gridcolor="rgba(128,128,128,0.18)", fixedrange=True),
        dragmode=False,
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)", hovermode="x unified",
    )
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False, "scrollZoom": False,
                                                  "doubleClick": False})


def indicator_cards(fund: dict | None, quote: dict | None) -> None:
    fund = fund or {}
    values = {
        "시가총액": big_won(fund.get("market_cap")),
        "거래량": shares(quote["volume"] if quote else None),
        "PER": times(fund.get("per")),
        "PBR": times(fund.get("pbr")),
        "52주 최고": won(fund.get("high_52w")),
        "52주 최저": won(fund.get("low_52w")),
    }
    items = list(values.items())
    # PC용 카드. 같은 값을 카드와 목록 두 가지로 그려 두고, CSS가 화면 폭에 맞는 쪽만 보여 준다.
    with st.container(key="fs-indicator-cards"):
        for row in (items[:3], items[3:]):
            for col, (label, value) in zip(st.columns(3), row):
                # 카드는 폭이 좁아 시가총액을 줄여 쓴다. 목록에는 위 values의 전체 표기를 쓴다.
                if label == "시가총액":
                    value = big_won_short(fund.get("market_cap"))
                col.metric(label, value, help=TOOLTIPS[label], border=True)
    # 휴대폰용 목록. 터치 화면에는 마우스 오버가 없어 행을 누르면 설명을 펼친다.
    rows = "".join(
        f'<details><summary><span class="fs-list-label">{label}</span>'
        f'<span class="fs-list-value">{value}</span></summary><p>{html.escape(TOOLTIPS[label])}</p></details>'
        for label, value in items
    )
    st.markdown(f'<div class="fs-list">{rows}</div>', unsafe_allow_html=True)


# ---------- 오른쪽: 뉴스 ----------
def sentiment_bar(counts: dict[str, int]) -> None:
    total = sum(counts.values())
    if total == 0:
        st.caption("판정된 뉴스가 없습니다.")
        return
    # 개수 비율만큼 폭을 준 막대 조각을 이어 붙인다. 0건인 항목은 조각을 만들지 않는다.
    segs = "".join(
        f'<div style="width:{n / total * 100:.1f}%;background:{BADGE[k]}">{k} {n}</div>'
        for k, n in counts.items() if n
    )
    legend = "".join(
        f'<span><span class="fs-dot" style="background:{BADGE[k]}"></span>{k} {n}건 ({n / total:.0%})</span>'
        for k, n in counts.items()
    )
    st.markdown(f'<div class="fs-bar">{segs}</div><div class="fs-legend">{legend}</div>',
                unsafe_allow_html=True)


# "2026-11-02 09:30:00" → "11-02 09:30"
def _short_time(ts: str | None) -> str:
    return ts[5:16] if ts else ""


def news_card(n: dict) -> None:
    sentiment = n.get("sentiment")
    badge = (f'<span class="fs-badge" style="background:{BADGE[sentiment]}">{sentiment}</span>'
             if sentiment else '<span class="fs-badge" style="background:#c4c7cc">분석 전</span>')
    # 요약은 줄바꿈으로 구분되어 저장되어 있어 줄마다 목록 항목으로 만든다. 분석 전 기사는 요약이 없다.
    lines = [l for l in (n.get("summary") or "").split("\n") if l.strip()]
    summary = ("<ul class='fs-summary'>" + "".join(f"<li>{html.escape(l)}</li>" for l in lines) + "</ul>"
               if lines else "")
    judge = (f'<div class="fs-judge">KR-FinBERT 판정 · 신뢰도 {n["confidence"]:.1f}%</div>'
             if sentiment else "")
    meta = " · ".join(x for x in (n.get("press"), _short_time(n.get("published_at"))) if x)
    with st.container(border=True):
        st.markdown(
            f'<div class="fs-title">{badge}<a href="{html.escape(n["url"])}" target="_blank">'
            f'{html.escape(n["title"])}</a></div>'
            f'<div class="fs-meta">{html.escape(meta)}</div>{summary}{judge}',
            unsafe_allow_html=True,
        )


# 면책 문구. 프로젝트 필수 요건이므로 지우지 않는다.
def footer() -> None:
    st.markdown(
        '<div class="fs-footer">이 사이트는 정보 제공을 목적으로 하며 투자 추천이나 매수·매도 신호를 제공하지 않습니다. '
        "뉴스 요약과 호재·악재 판정은 AI 모델의 결과로 틀릴 수 있으며, 투자 판단의 책임은 이용자 본인에게 있습니다.</div>",
        unsafe_allow_html=True,
    )
