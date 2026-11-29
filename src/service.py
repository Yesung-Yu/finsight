"""시세·뉴스·요약·판정을 묶어 한 화면에 필요한 데이터를 만든다 (FR-8 캐시 포함)."""
from __future__ import annotations

# [이 파일의 역할] 화면(app.py)과 데이터 수집(market, crawler), 저장(db), AI 모델 사이를 잇는다.
# 핵심 함수는 get_view로, "새로 수집할지 저장된 값을 쓸지"를 여기서 결정한다.
import socket
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pandas as pd
import requests

from src import crawler, db, market

NEWS_LIMIT = 5
RETRY_AFTER = timedelta(minutes=10)  # 수집에 실패한 종목은 이 시간 동안 다시 시도하지 않는다
OFFLINE_MESSAGE = "인터넷에 연결되어 있지 않아 저장된 데이터를 보여 줍니다."


# 화면 하나를 그리는 데 필요한 값을 한데 묶은 상자. app.py는 이 객체만 보고 화면을 그린다.
@dataclass
class StockView:
    stock: dict
    prices: pd.DataFrame
    quote: dict | None
    fundamentals: dict | None
    news: list[dict]
    from_cache: bool  # 이번 요청에서 새로 받지 않고 저장된 데이터를 보여주는지
    updated_at: str | None
    errors: list[str] = field(default_factory=list)

    @property
    # 화면에 보이는 기사들의 호재·중립·악재 개수. @property라서 괄호 없이 view.sentiment_counts로 읽는다.
    def sentiment_counts(self) -> dict[str, int]:
        counts = {"호재": 0, "중립": 0, "악재": 0}
        for n in self.news:
            if n.get("sentiment") in counts:
                counts[n["sentiment"]] += 1
        return counts


def load_models():
    """(요약 모델, 감성 모델). 저장된 모델 파일을 먼저 쓰고, 없으면 내려받는다. 실패한 모델은 None."""
    # torch와 transformers는 불러오는 데 시간이 오래 걸려서 실제로 필요할 때 import한다.
    from src.sentiment import SentimentAnalyzer
    from src.summarizer import Summarizer

    loaded = []
    for cls in (Summarizer, SentimentAnalyzer):
        try:
            # 1차: 내려받아 둔 파일만 사용한다. 오프라인에서도 동작하고 네트워크를 기다리지 않는다.
            loaded.append(cls(local_files_only=True))
        except Exception:
            try:
                # 2차: 파일이 없으면 인터넷에서 내려받는다.
                loaded.append(cls())
            except Exception:
                # 둘 다 실패해도 앱은 켜진다. 요약·판정 없이 기사만 표시된다.
                loaded.append(None)
    return tuple(loaded)


def latest_news(conn, code: str, limit: int = NEWS_LIMIT) -> list[dict]:
    """화면에 보여 줄 최신 기사. 비슷한 제목의 기사는 하나로 합친다."""
    stock = db.get_stock(conn, code)
    # 중복을 합치면 개수가 줄어들므로 limit의 10배를 읽은 뒤 합치고 앞에서 limit개만 남긴다.
    return crawler.dedupe(db.load_news(conn, code, limit * 10), stock["name"])[:limit]


def analyze_pending(conn, code: str, summarizer, analyzer, limit: int = NEWS_LIMIT) -> None:
    """아직 요약·판정하지 않은 기사를 처리한다. 같은 기사는 다시 처리하지 않는다 (FR-6, FR-7)."""
    # 모델이 없으면 기사만 저장된 상태로 두고, 나중에 모델이 준비되면 이 함수가 다시 처리한다.
    if summarizer is None or analyzer is None:
        return
    for n in latest_news(conn, code, limit):
        if n["summary"] is not None:
            continue
        # 본문이 없으면 제목을 요약 입력으로 쓴다. 판정은 제목과 요약문을 함께 입력한다.
        summary = summarizer.summarize(n["body"] or n["title"])
        sentiment, confidence = analyzer.predict(n["title"], summary)
        db.save_analysis(conn, n["id"], summary, sentiment, confidence)


def is_online(timeout: float = 1.0) -> bool:
    """뉴스 API 서버에 연결되는지 빠르게 확인한다."""
    try:
        # URL "https://호스트/경로"를 /로 나누면 [2]가 호스트다. 연결만 해 보고 바로 닫는다(최대 1초).
        socket.create_connection((crawler.API["hub"][0].split("/")[2], 443), timeout=timeout).close()
        return True
    except OSError:
        return False


# 기술적인 예외 메시지를 관람객이 읽을 수 있는 문장으로 바꾼다.
def _friendly(what: str, e: Exception) -> str:
    if isinstance(e, requests.RequestException):
        return f"{what} 서버에 연결하지 못했습니다."
    return f"{what} 수집 실패: {e}"


def update_stock(conn, stock, summarizer=None, analyzer=None, news_limit: int = NEWS_LIMIT) -> list[str]:
    """시세·뉴스를 새로 수집하고 분석한다. 실패한 항목의 오류 메시지 목록을 돌려준다."""
    code, name = stock["code"], stock["name"]
    errors = []
    try:
        # 시세, 뉴스, 분석을 각각 try로 감싼다. 하나가 실패해도 나머지는 계속 진행한다.
        market.refresh(conn, code)
    except Exception as e:
        errors.append(_friendly("시세", e))
    try:
        # 이미 저장된 기사는 본문을 다시 받지 않도록 skip_url로 알려 준다.
        for item in crawler.collect(name, limit=news_limit, skip_url=lambda url: db.news_exists(conn, url)):
            if not item["cached"]:
                db.save_news(conn, code, item)
    except Exception as e:
        errors.append(_friendly("뉴스", e))
    try:
        analyze_pending(conn, code, summarizer, analyzer, news_limit)
    except Exception as e:
        errors.append(f"뉴스 분석 실패: {e}")
    if len(errors) < 2:  # 시세·뉴스 중 하나라도 받았으면 갱신 시각 기록
        db.set_meta(conn, f"updated:{code}", db.now_str())
    else:
        # 실패 시각을 남겨 두면 recently_failed가 10분 동안 재시도를 막는다.
        db.set_meta(conn, f"failed:{code}", db.now_str())
    return errors


def recently_failed(conn, code: str) -> bool:
    failed = db.get_meta(conn, f"failed:{code}")
    return bool(failed) and datetime.now() - datetime.fromisoformat(failed) < RETRY_AFTER


def is_fresh(conn, code: str) -> bool:
    """오늘 이미 갱신했으면 True."""
    updated = db.get_meta(conn, f"updated:{code}")
    return bool(updated) and updated[:10] == datetime.now().strftime("%Y-%m-%d")


def get_view(conn, stock, summarizer=None, analyzer=None, force_refresh: bool = False) -> StockView:
    code = stock["code"]
    errors: list[str] = []
    fetched = False
    # 새로 수집하는 조건: 새로고침 버튼을 눌렀거나, 오늘 갱신하지 않았고 최근에 실패하지도 않은 경우.
    needs_update = force_refresh or not (is_fresh(conn, code) or recently_failed(conn, code))
    # 분기 1: 수집이 필요한데 오프라인 → 안내 문구만 남기고 저장된 데이터를 보여 준다.
    # 분기 2: 수집이 필요하고 온라인 → 새로 수집한다(종목당 수십 초 걸릴 수 있음).
    # 분기 3: 수집이 필요 없음 → 분석이 밀린 기사만 처리한다.
    if needs_update and not is_online():
        errors = [OFFLINE_MESSAGE]
    elif needs_update:
        errors = update_stock(conn, stock, summarizer, analyzer)
        fetched = len(errors) < 2
    else:
        try:  # 이전에 모델 없이 수집한 기사가 있으면 지금 분석
            analyze_pending(conn, code, summarizer, analyzer)
        except Exception as e:
            errors.append(f"뉴스 분석 실패: {e}")
    # 어느 분기를 지나든 화면에 쓰는 값은 항상 DB에서 읽는다. 그래서 캐시가 있으면 오프라인에서도 같은 화면이 나온다.
    prices = db.load_prices(conn, code)
    return StockView(
        stock=dict(db.get_stock(conn, code)),
        prices=prices,
        quote=market.quote(prices),
        fundamentals=db.load_latest_fundamentals(conn, code),
        news=latest_news(conn, code),
        from_cache=not fetched,
        updated_at=db.get_meta(conn, f"updated:{code}"),
        errors=errors,
    )
