"""주식 뉴스 요약 · 투자 보조 — Streamlit 메인 화면.

실행: streamlit run app.py
"""
# [전체 흐름] Streamlit은 사용자가 버튼을 누르거나 값을 입력할 때마다 이 파일을 위에서 아래로 다시 실행한다.
# 그래서 한 번만 해야 할 일(DB 연결, 모델 로딩)은 st.cache_resource로 저장해 두고 다시 만들지 않는다.
# 실행 순서: 설정 → DB·모델 준비 → 사이드바 → 검색창 → 종목 찾기 → 데이터 준비(service.get_view) → 화면 그리기.
import os
import threading

import streamlit as st

from src import db, market, service, ui

KIOSK = os.environ.get("FINSIGHT_KIOSK") == "1"  # 전시 모드: 여러 명이 접속하므로 새로고침 버튼을 숨긴다

# Streamlit 명령 중 가장 먼저 호출해야 한다. page_title이 브라우저 탭 제목이 된다.
st.set_page_config(page_title="주식 뉴스 요약 · 투자 보조", page_icon="📈", layout="wide")
ui.inject_css()


# st.cache_resource: 처음 한 번만 실행하고, 이후 재실행과 다른 접속자도 같은 객체를 함께 쓴다.
@st.cache_resource
def get_conn():
    conn = db.connect()
    market.ensure_stock_list(conn)
    return conn


# 모델 로딩은 수십 초 걸릴 수 있어 서버당 한 번만 한다. 처음 접속한 사람에게만 이 안내가 보인다.
@st.cache_resource(show_spinner="요약·감성 분석 모델을 불러오는 중입니다... (처음 한 번만)")
def get_models():
    return service.load_models()


@st.cache_resource
def get_collect_lock():
    """새 종목 수집·분석은 한 번에 하나씩만 돌린다. 여러 관람객이 동시에 검색해도 PC가 멈추지 않게 한다."""
    return threading.Lock()


# 위 함수들을 실제로 호출하는 곳. 두 번째 실행부터는 저장된 객체를 바로 돌려받는다.
conn = get_conn()
summarizer, analyzer = get_models()


# 버튼의 on_click 콜백. 콜백은 다음 재실행이 시작되기 전에 돌기 때문에,
# 검색창(key="query")이 그려지기 전에 값을 넣을 수 있다. 버튼을 누르면 그 종목을 검색한 것처럼 동작한다.
def pick(name: str) -> None:
    st.session_state.query = name


def finish() -> None:
    """사이드바의 저장된 종목 목록과 하단 안내를 그리고 끝낸다. 수집 결과가 반영되도록 마지막에 그린다."""
    # cached_box는 사이드바에 미리 잡아 둔 자리다. 수집이 끝난 뒤에 채워야 방금 받은 종목까지 목록에 나온다.
    with cached_box:
        st.subheader("저장된 종목")
        cached = db.cached_stock_list(conn)
        if not cached:
            st.caption("아직 저장된 종목이 없습니다.")
        for s in cached:
            st.button(f"{s['name']} ({s['code']})", key=f"cached-{s['code']}", on_click=pick, args=(s["name"],),
                      width="stretch")
            st.caption(f"마지막 갱신 {s['updated_at'][:16]}")
    ui.footer()
    # 여기서 스크립트 실행을 끝낸다. 그래서 finish()를 호출한 뒤의 코드는 실행되지 않는다.
    st.stop()


# ---------- 사이드바 (FR-9) ----------
with st.sidebar:
    refresh = False
    if not KIOSK:
        st.subheader("관리")
        refresh = st.button("데이터 새로고침", width="stretch", type="primary",
                            help="선택한 종목의 시세와 뉴스를 다시 수집합니다.")
    if summarizer is None or analyzer is None:
        st.warning("AI 모델을 불러오지 못해 새 뉴스는 요약·판정 없이 표시됩니다.")
    # 빈 자리만 만들어 두고 내용은 finish()에서 채운다.
    cached_box = st.container()

# ---------- 2단 화면과 왼쪽 위 검색 (FR-1) ----------
left, right = st.columns([11, 10], gap="large")  # 뉴스가 맨 위부터 나오도록 검색창을 왼쪽 단에 넣는다
with left:
    query = st.text_input("종목 검색", key="query", placeholder="종목명 또는 종목코드 (예: 삼성전자, 005930)",
                          label_visibility="collapsed")

# 경우 1: 검색어가 없음 → 안내 문구와 시연 종목 버튼만 보여 주고 끝낸다.
if not query.strip():
    st.markdown("#### 종목을 검색해 보세요")
    st.write("종목 하나만 검색하면 시세·차트·투자 지표와 최신 뉴스 요약, 호재·악재 판정을 한 화면에서 볼 수 있습니다.")
    cols = st.columns(5)
    # cols * 2로 칸 5개를 두 번 이어 붙여, 버튼 10개를 5개씩 두 줄로 배치한다.
    for col, (code, name, _) in zip(cols * 2, market.DEMO_STOCKS):
        col.button(name, key=f"demo-{code}", on_click=pick, args=(name,), width="stretch")
    finish()

# 경우 2: 검색어로 종목을 찾지 못함 → 이름이 비슷한 종목을 제안하고 끝낸다.
stock = market.resolve(conn, query)
if stock is None:
    st.warning(f"'{query}' 종목을 찾을 수 없습니다. 종목명이나 6자리 종목코드를 확인해 주세요.")
    similar = db.search_stock_names(conn, query.strip(), limit=5) if not query.strip().isdigit() else []
    if similar:
        st.write("혹시 이 종목을 찾으시나요?")
        for col, s in zip(st.columns(len(similar)), similar):
            col.button(s["name"], key=f"similar-{s['code']}", on_click=pick, args=(s["name"],))
    finish()

# 새로 수집해야 하는 경우에만 안내 문구를 만든다. 오늘 이미 갱신했거나 최근에 실패한 종목은 None이 된다.
spinner = ("처음 검색하는 종목입니다. 시세와 뉴스를 수집하고 분석하는 중입니다... (최대 1분 정도 걸립니다)"
           if refresh or not (service.is_fresh(conn, stock["code"]) or service.recently_failed(conn, stock["code"]))
           else None)
if spinner:
    # 수집과 AI 분석은 PC 자원을 많이 쓰므로 Lock으로 한 번에 한 종목만 처리한다. 나머지 접속자는 순서를 기다린다.
    lock = get_collect_lock()
    if lock.locked():
        st.caption("다른 종목을 분석하고 있어서 순서를 기다리는 중입니다.")
    with st.spinner(spinner):
        with lock:  # 기다리는 동안 다른 사람이 같은 종목을 끝냈다면 get_view가 캐시를 그대로 쓴다
            view = service.get_view(conn, stock, summarizer, analyzer, force_refresh=refresh)
else:
    # 수집이 필요 없으면 잠금 없이 저장된 데이터만 읽으므로 바로 끝난다.
    view = service.get_view(conn, stock, summarizer, analyzer)

# 경우 3: 시세도 뉴스도 없음(인터넷이 안 되고 저장된 적도 없는 종목) → 오류를 보여 주고 끝낸다.
if view.prices.empty and not view.news:
    st.error("데이터를 가져오지 못했고 저장된 데이터도 없습니다. 인터넷 연결을 확인해 주세요."
             if KIOSK else
             "데이터를 가져오지 못했고 저장된 데이터도 없습니다. 인터넷 연결을 확인한 뒤 '데이터 새로고침'을 눌러 주세요.")
    for e in view.errors:
        st.caption(e)
    finish()

# 경우 4: 정상. 맨 위에서 만든 왼쪽·오른쪽 단을 이어서 채운다.
with left:
    for e in view.errors:  # 수집 오류 안내
        st.caption(f"⚠️ {e}")
    ui.stock_header(view.stock, view.quote)
    head, sel = st.columns([1, 1])
    head.markdown('<div class="fs-section">주가 추이</div>', unsafe_allow_html=True)
    with sel:
        # 선택을 해제하면 None이 오므로 기본값 "1개월"로 되돌린다.
        period = st.segmented_control("기간", list(ui.PERIODS), default="1개월", key="period",
                                      label_visibility="collapsed") or "1개월"
    ui.price_chart(view.prices, period)
    st.markdown('<div class="fs-section">투자 지표</div>', unsafe_allow_html=True)
    ui.indicator_cards(view.fundamentals, view.quote)

# 오른쪽 단: 호재·악재 비율과 뉴스 카드.
with right:
    st.markdown('<div class="fs-section">오늘의 호재·악재</div>', unsafe_allow_html=True)
    ui.sentiment_bar(view.sentiment_counts)
    st.markdown(f'<div class="fs-section">관련 뉴스 {len(view.news)}건</div>', unsafe_allow_html=True)
    if not view.news:
        st.caption("수집된 뉴스가 없습니다.")
    for n in view.news:
        ui.news_card(n)

finish()
