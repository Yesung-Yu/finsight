"""pykrx 시세·지표 수집 (FR-1~4).

pykrx 1.2.x 부터 종목 목록·PER/PBR·시가총액은 KRX 정보데이터시스템(data.krx.co.kr) 로그인이 필요하다.
.env 에 KRX_ID / KRX_PW 를 넣으면 자동 로그인되고, 없으면 해당 값은 None("-" 표시)이 된다.
일별 시세(OHLCV)는 로그인 없이 받을 수 있으므로 거래량·52주 최고/최저는 시세로 계산한다.
"""
from __future__ import annotations

import contextlib
import io
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

# 실행 위치와 상관없이 프로젝트 루트의 .env를 찾도록 이 파일 기준으로 경로를 만든다.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")  # pykrx가 import 시점에 KRX_ID/KRX_PW를 읽으므로 먼저

# KRX 서버가 간헐적으로 503을 돌려주므로 몇 번 다시 시도한다.
KRX_ATTEMPTS = 3
KRX_RETRY_DELAY = 2  # 초


def _import_krx():
    """pykrx를 불러온다. 실패하면 None이고, 이때는 캐시로 계속 동작한다."""
    for attempt in range(KRX_ATTEMPTS):
        if attempt:
            time.sleep(KRX_RETRY_DELAY)
        try:
            with contextlib.redirect_stdout(io.StringIO()):  # pykrx의 로그인 안내 출력 숨김
                from pykrx import stock
            return stock
        except ValueError:  # 503이면 로그인 응답이 HTML이라 JSONDecodeError(ValueError의 하위 클래스)가 난다.
            continue
        except Exception:  # KRX 계정이 있으면 import 때 로그인하므로 오프라인에서는 실패한다. 기다리지 않고 넘어간다.
            return None
    return None


krx = _import_krx()

from src import db  # noqa: E402

# KRX 로그인이 없을 때도 검색되도록 내장한 시연 종목
DEMO_STOCKS = [
    ("005930", "삼성전자", "KOSPI"),
    ("000660", "SK하이닉스", "KOSPI"),
    ("373220", "LG에너지솔루션", "KOSPI"),
    ("005380", "현대차", "KOSPI"),
    ("000270", "기아", "KOSPI"),
    ("035420", "NAVER", "KOSPI"),
    ("035720", "카카오", "KOSPI"),
    ("068270", "셀트리온", "KOSPI"),
    ("247540", "에코프로비엠", "KOSDAQ"),
    ("196170", "알테오젠", "KOSDAQ"),
]

# 초기 화면 버튼에는 넣지 않고, 관람객이 많이 찾을 만한 종목을 미리 캐시하는 데만 쓴다.
WARM_EXTRA_STOCKS = [
    ("352820", "하이브", "KOSPI"),
    ("323410", "카카오뱅크", "KOSPI"),
    ("207940", "삼성바이오로직스", "KOSPI"),
    ("005490", "POSCO홀딩스", "KOSPI"),
    ("105560", "KB금융", "KOSPI"),
    ("055550", "신한지주", "KOSPI"),
    ("012330", "현대모비스", "KOSPI"),
    ("259960", "크래프톤", "KOSPI"),
    ("012450", "한화에어로스페이스", "KOSPI"),
    ("051910", "LG화학", "KOSPI"),
]

PRICE_COLUMNS = {"시가": "open", "고가": "high", "저가": "low", "종가": "close", "거래량": "volume"}


def _quiet(func, *args, **kwargs):
    """pykrx 내부 print 를 숨기고 호출한다."""
    with contextlib.redirect_stdout(io.StringIO()):
        return func(*args, **kwargs)


def _krx_call(func, *args, **kwargs):
    """pykrx 조회. 503은 로그인 중이면 예외로, 조회 중이면 빈 표로 나타나므로 둘 다 다시 시도한다."""
    result = None
    for attempt in range(KRX_ATTEMPTS):
        if attempt:
            time.sleep(KRX_RETRY_DELAY)
        try:
            result = _quiet(func, *args, **kwargs)
        except ValueError:
            if attempt == KRX_ATTEMPTS - 1:
                raise
            continue
        if result is not None and not result.empty:
            return result
    return result


def _ymd(d: datetime) -> str:
    return d.strftime("%Y%m%d")


# 값을 숫자로 바꾼다. 숫자가 아니거나 NaN이거나 0이면 None(화면에서 "-")으로 처리한다.
# 시가총액이나 PER이 0이라는 것은 실제 값이 아니라 값이 없다는 뜻으로 본다.
def _num(value) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(v) or v == 0 else v


# ---------- FR-1 종목 목록 ----------
STOCK_LIST_MAX_AGE = timedelta(days=7)


def ensure_stock_list(conn) -> int:
    """종목 목록을 DB에 채운다. 7일마다 새로 받고, KRX 로그인이 안 되면 시연 종목만 넣는다."""
    # 내장 종목은 항상 먼저 넣어 둔다. KRX 로그인이 안 돼도 이 종목들은 검색된다.
    db.save_stocks(conn, DEMO_STOCKS + WARM_EXTRA_STOCKS)
    updated = db.get_meta(conn, "stock_list_updated")
    if updated and datetime.now() - datetime.fromisoformat(updated) < STOCK_LIST_MAX_AGE:
        return db.count_stocks(conn)
    rows = []
    try:
        for market in ("KOSPI", "KOSDAQ"):
            # 코스피와 코스닥의 전체 종목을 받는다. krx가 None이면 AttributeError가 나서 아래 except로 간다.
            for code in _quiet(krx.get_market_ticker_list, market=market):
                rows.append((code, _quiet(krx.get_market_ticker_name, code), market))
    except Exception:
        rows = []
    if len(rows) > 1000:  # 로그인 실패 시 빈 목록이 오므로 충분히 받았을 때만 기록
        db.save_stocks(conn, rows)
        db.set_meta(conn, "stock_list_updated", db.now_str())
    return db.count_stocks(conn)


def resolve(conn, query: str):
    """종목명 또는 6자리 종목코드 → stocks 행. 없으면 None."""
    q = query.strip()
    if not q:
        return None
    # 6자리 숫자는 종목코드로 보고, 그 외에는 종목명으로 찾는다.
    if q.isdigit() and len(q) == 6:
        row = db.get_stock(conn, q)
        if row:
            return row
        try:  # 목록에 없는 코드는 pykrx에 이름을 물어본다
            name = _quiet(krx.get_market_ticker_name, q)
        except Exception:
            name = None
        if isinstance(name, str) and name:
            db.save_stocks(conn, [(q, name, None)])
            return db.get_stock(conn, q)
        return None
    return db.find_stock_by_name(conn, q)


# ---------- FR-2~4 시세·지표 ----------
def fetch_prices(code: str, days: int = 400) -> pd.DataFrame:
    """최근 days일 일별 시세. 실패하면 예외."""
    global krx
    if krx is None:  # 앱을 켤 때 연결하지 못했어도 수집할 때 다시 시도한다.
        krx = _import_krx()
    if krx is None:
        raise RuntimeError("KRX에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.")
    end = datetime.now()
    # OHLCV는 시가·고가·저가·종가·거래량이다. 52주 최고·최저를 계산하려고 1년보다 넉넉한 400일을 받는다.
    df = _krx_call(krx.get_market_ohlcv, _ymd(end - timedelta(days=days)), _ymd(end), code)
    if df is None or df.empty:
        raise RuntimeError(f"{code} 시세를 가져오지 못했습니다.")
    # 한글 열 이름을 DB에서 쓰는 영어 이름으로 바꾸고, 필요한 열만 남긴다.
    df = df.rename(columns=PRICE_COLUMNS)[list(PRICE_COLUMNS.values())]
    df = df[df["close"] > 0]  # 거래정지일 제거
    df.index = pd.to_datetime(df.index)
    return df


def fetch_fundamentals(code: str, prices: pd.DataFrame) -> dict:
    """투자 지표. 받지 못한 값은 None."""
    # 장이 쉬는 날에도 값이 있도록 오늘이 아니라 마지막 거래일을 기준으로 한다.
    last_date = prices.index[-1]
    year_ago = last_date - pd.Timedelta(days=365)
    recent = prices[prices.index > year_ago]
    result = {
        "market_cap": None,
        "per": None,
        "pbr": None,
        "high_52w": _num(recent["high"].max()),
        "low_52w": _num(recent["low"].min()),
    }
    d = _ymd(last_date)
    try:
        # 시가총액과 PER·PBR은 KRX 로그인이 필요하다. 실패해도 None으로 두고 나머지 값은 그대로 보여 준다.
        cap = _krx_call(krx.get_market_cap, d, d, code)
        if cap is not None and not cap.empty:
            result["market_cap"] = _num(cap["시가총액"].iloc[-1])
    except Exception:
        pass
    try:
        fund = _krx_call(krx.get_market_fundamental, d, d, code)
        if fund is not None and not fund.empty:
            result["per"] = _num(fund["PER"].iloc[-1])
            result["pbr"] = _num(fund["PBR"].iloc[-1])
    except Exception:
        pass
    return result


def refresh(conn, code: str) -> None:
    """시세·지표를 새로 받아 DB에 저장한다. 시세를 못 받으면 예외."""
    prices = fetch_prices(code)
    db.save_prices(conn, code, prices)
    fund = fetch_fundamentals(code, prices)
    db.save_fundamentals(conn, code, prices.index[-1].strftime("%Y-%m-%d"), fund)


def quote(prices: pd.DataFrame) -> dict | None:
    """현재가(최근 종가)와 전일 대비 등락."""
    if prices.empty:
        return None
    # iloc[-1]은 마지막 거래일, iloc[-2]는 그 전날이다. 상장 첫날처럼 하루치뿐이면 등락을 0으로 계산한다.
    close = float(prices["close"].iloc[-1])
    prev = float(prices["close"].iloc[-2]) if len(prices) > 1 else close
    change = close - prev
    return {
        "date": prices.index[-1].strftime("%Y-%m-%d"),
        "close": close,
        "change": change,
        "change_pct": change / prev * 100 if prev else 0.0,
        "volume": int(prices["volume"].iloc[-1]),
    }
