"""SQLite 읽기/쓰기 (요구사항 5장)."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "finsight.db"

# 테이블 구성
# - stocks: 종목 목록(코드, 이름, 시장). 검색에 쓴다.
# - prices: 일별 시세. (종목코드, 날짜)마다 한 행.
# - fundamentals: 시가총액, PER, PBR, 52주 최고·최저.
# - news: 기사. url이 UNIQUE라서 같은 기사는 한 번만 저장된다.
# - analysis: 기사별 요약과 판정. news와 1:1로 연결되고, 기사가 지워지면 함께 지워진다.
# - meta: 그 밖의 값. 예: "updated:005930"(마지막 갱신 시각), "failed:005930"(마지막 실패 시각)
SCHEMA = """
CREATE TABLE IF NOT EXISTS stocks (
    code   TEXT PRIMARY KEY,
    name   TEXT NOT NULL,
    market TEXT
);
CREATE TABLE IF NOT EXISTS prices (
    code   TEXT NOT NULL,
    date   TEXT NOT NULL,
    open   REAL, high REAL, low REAL, close REAL, volume INTEGER,
    PRIMARY KEY (code, date)
);
CREATE TABLE IF NOT EXISTS fundamentals (
    code       TEXT NOT NULL,
    date       TEXT NOT NULL,
    market_cap REAL, per REAL, pbr REAL, high_52w REAL, low_52w REAL,
    PRIMARY KEY (code, date)
);
CREATE TABLE IF NOT EXISTS news (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    code         TEXT NOT NULL,
    title        TEXT NOT NULL,
    press        TEXT,
    published_at TEXT,
    url          TEXT NOT NULL UNIQUE,
    body         TEXT
);
CREATE TABLE IF NOT EXISTS analysis (
    news_id     INTEGER PRIMARY KEY REFERENCES news(id) ON DELETE CASCADE,
    summary     TEXT,
    sentiment   TEXT,
    confidence  REAL,
    analyzed_at TEXT
);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE INDEX IF NOT EXISTS idx_news_code ON news(code, published_at);
"""


def connect(path: Path | str = DB_PATH) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    # Streamlit은 접속자마다 다른 스레드에서 실행되고 이 연결 하나를 함께 쓰므로 스레드 검사를 끈다.
    conn = sqlite3.connect(path, check_same_thread=False)
    # 결과를 row["name"]처럼 열 이름으로 읽을 수 있게 한다.
    conn.row_factory = sqlite3.Row
    # SQLite는 외래 키 검사가 기본으로 꺼져 있어 직접 켠다. ON DELETE CASCADE가 동작하려면 필요하다.
    conn.execute("PRAGMA foreign_keys = ON")
    # IF NOT EXISTS라서 이미 테이블이 있으면 아무 일도 하지 않는다. 매번 실행해도 데이터는 그대로다.
    conn.executescript(SCHEMA)
    return conn


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------- stocks ----------
def save_stocks(conn, rows: list[tuple[str, str, str]]) -> None:
    # ON CONFLICT ... DO UPDATE: 같은 코드가 있으면 새로 넣는 대신 이름과 시장을 갱신한다.
    conn.executemany(
        "INSERT INTO stocks(code, name, market) VALUES (?, ?, ?) "
        "ON CONFLICT(code) DO UPDATE SET name=excluded.name, market=excluded.market",
        rows,
    )
    conn.commit()


def count_stocks(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM stocks").fetchone()[0]


def get_stock(conn, code: str):
    return conn.execute("SELECT * FROM stocks WHERE code = ?", (code,)).fetchone()


def find_stock_by_name(conn, name: str):
    row = conn.execute("SELECT * FROM stocks WHERE name = ?", (name,)).fetchone()
    if row is None:  # 대소문자/공백 차이 허용 (예: "naver" → "NAVER")
        row = conn.execute(
            "SELECT * FROM stocks WHERE REPLACE(UPPER(name), ' ', '') = ?",
            (name.replace(" ", "").upper(),),
        ).fetchone()
    return row


def search_stock_names(conn, keyword: str, limit: int = 10) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM stocks WHERE name LIKE ? ORDER BY LENGTH(name) LIMIT ?",
        (f"%{keyword}%", limit),
    ).fetchall()


# ---------- prices ----------
def save_prices(conn, code: str, df: pd.DataFrame) -> None:
    """df: index=날짜, columns=open/high/low/close/volume"""
    # numpy 값을 그대로 넣으면 SQLite에 blob으로 저장되므로 float, int로 바꾼다.
    rows = [
        (code, idx.strftime("%Y-%m-%d"), float(r.open), float(r.high), float(r.low), float(r.close),
         int(r.volume))
        for idx, r in df.iterrows()
    ]
    conn.executemany(
        # INSERT OR REPLACE: 같은 종목·날짜 행이 있으면 새 값으로 덮어쓴다.
        "INSERT OR REPLACE INTO prices(code, date, open, high, low, close, volume) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()


def load_prices(conn, code: str, start: str | None = None) -> pd.DataFrame:
    sql = "SELECT date, open, high, low, close, volume FROM prices WHERE code = ?"
    params: list = [code]
    if start:
        sql += " AND date >= ?"
        params.append(start)
    # ?에 값을 따로 넘겨서 사용자 입력이 SQL 문장으로 해석되지 않게 한다. 이 파일의 다른 쿼리도 같다.
    df = pd.read_sql_query(sql + " ORDER BY date", conn, params=params)
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"])
        df = df.set_index("date")
    return df


# ---------- fundamentals ----------
def save_fundamentals(conn, code: str, date: str, f: dict) -> None:
    conn.execute(
        # COALESCE: 같은 날 다시 수집하다 실패해도 먼저 받아 둔 값을 빈 값으로 덮어쓰지 않는다.
        "INSERT INTO fundamentals(code, date, market_cap, per, pbr, high_52w, low_52w) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(code, date) DO UPDATE SET "
        "market_cap=COALESCE(excluded.market_cap, market_cap), per=COALESCE(excluded.per, per), "
        "pbr=COALESCE(excluded.pbr, pbr), high_52w=COALESCE(excluded.high_52w, high_52w), "
        "low_52w=COALESCE(excluded.low_52w, low_52w)",
        (code, date, f.get("market_cap"), f.get("per"), f.get("pbr"), f.get("high_52w"), f.get("low_52w")),
    )
    conn.commit()


def load_latest_fundamentals(conn, code: str) -> dict | None:
    """최신 지표. KRX에서 받지 못한 날은 값이 비어 있으므로 마지막으로 받은 값을 대신 쓴다."""
    row = conn.execute(
        "SELECT * FROM fundamentals WHERE code = ? ORDER BY date DESC LIMIT 1", (code,)
    ).fetchone()
    if row is None:
        return None
    result = dict(row)
    cap = conn.execute(
        "SELECT market_cap FROM fundamentals WHERE code = ? AND market_cap IS NOT NULL "
        "ORDER BY date DESC LIMIT 1", (code,)
    ).fetchone()
    # PER과 PBR은 함께 조회하므로 둘 다 비었을 때만 실패로 본다. PER만 비었으면 적자 기업이므로 예전 PER을 쓰지 않는다.
    ratios = conn.execute(
        "SELECT per, pbr FROM fundamentals WHERE code = ? AND (per IS NOT NULL OR pbr IS NOT NULL) "
        "ORDER BY date DESC LIMIT 1", (code,)
    ).fetchone()
    if cap:
        result["market_cap"] = cap["market_cap"]
    if ratios:
        result["per"], result["pbr"] = ratios["per"], ratios["pbr"]
    return result


# ---------- news / analysis ----------
def news_exists(conn, url: str) -> bool:
    return conn.execute("SELECT 1 FROM news WHERE url = ?", (url,)).fetchone() is not None


def save_news(conn, code: str, item: dict) -> int | None:
    """같은 URL은 저장하지 않는다. 새로 저장했으면 id, 아니면 None."""
    cur = conn.execute(
        # INSERT OR IGNORE: url이 이미 있으면 조용히 건너뛴다.
        "INSERT OR IGNORE INTO news(code, title, press, published_at, url, body) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (code, item["title"], item.get("press"), item.get("published_at"), item["url"], item.get("body")),
    )
    conn.commit()
    # 건너뛰었으면 rowcount가 0이다.
    return cur.lastrowid if cur.rowcount else None


def load_news(conn, code: str, limit: int = 5) -> list[dict]:
    rows = conn.execute(
        # LEFT JOIN이라 아직 분석하지 않은 기사도 나오고, 이때 summary 등은 None이다. analyze_pending이 이 값으로 분석할 기사를 고른다.
        "SELECT n.*, a.summary, a.sentiment, a.confidence, a.analyzed_at "
        "FROM news n LEFT JOIN analysis a ON a.news_id = n.id "
        "WHERE n.code = ? ORDER BY n.published_at DESC LIMIT ?",
        (code, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def save_analysis(conn, news_id: int, summary: str, sentiment: str, confidence: float) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO analysis(news_id, summary, sentiment, confidence, analyzed_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (news_id, summary, sentiment, confidence, now_str()),
    )
    conn.commit()


# ---------- meta ----------
def set_meta(conn, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value))
    conn.commit()


def get_meta(conn, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def cached_stock_list(conn) -> list[dict]:
    """시세가 캐시된 종목과 마지막 갱신 시각 (FR-8, FR-9)."""
    rows = conn.execute(
        # ||는 SQL의 문자열 연결이다. meta에 "updated:종목코드"가 있는 종목만 나온다.
        "SELECT s.code, s.name, s.market, m.value AS updated_at "
        "FROM stocks s JOIN meta m ON m.key = 'updated:' || s.code "
        "ORDER BY m.value DESC"
    ).fetchall()
    return [dict(r) for r in rows]
