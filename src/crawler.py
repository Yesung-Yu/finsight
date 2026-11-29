"""뉴스 수집 (FR-5).

수집 대상: 네이버 금융·네이버 뉴스는 robots.txt가 전체 수집을 금지(Disallow: /)하므로 사용하지 않는다.
대신 네이버 검색 API(뉴스, NAVER API HUB)로 기사 목록을 받고, 본문은 원문 언론사 페이지에서
robots.txt 허용 여부를 확인한 뒤 1초 간격으로 가져온다.
API 키는 프로젝트 최상위 .env 파일의 NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 으로 설정한다.
"""
from __future__ import annotations

import html
import os
import re
import time
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib import robotparser
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# 네이버 검색 API는 2026-07-31부터 개발자센터 신규 신청이 끝나고 NAVER API HUB(네이버클라우드)로 이관되었다.
# 기본은 HUB를 쓰고, 예전 개발자센터 키(2027-06-30까지 동작)는 .env 에 NAVER_API=legacy 로 쓸 수 있다.
API = {
    "hub": ("https://naverapihub.apigw.ntruss.com/search/v1/news", "X-NCP-APIGW-API-KEY-ID", "X-NCP-APIGW-API-KEY"),
    "legacy": ("https://openapi.naver.com/v1/search/news.json", "X-Naver-Client-Id", "X-Naver-Client-Secret"),
}
USER_AGENT = "FinSightBot/0.1 (student project; news summary demo)"
REQUEST_DELAY = 1.0  # 요청 사이 지연(초)
TIMEOUT = 10

# 언론사 본문 영역으로 자주 쓰이는 선택자
BODY_SELECTORS = [
    "[itemprop=articleBody]", "#articleBody", "#article-view-content-div", "#articletxt",
    "#news_body_area", "#article_body", "#articeBody", ".article_body", ".article-body",
    ".news_body", ".view_con", ".art_txt", "#textBody", ".article_txt", "#newsEndContents",
    "article",
]

# 사이트별 robots.txt 결과를 기억해 같은 사이트에 다시 요청하지 않는다.
# 값의 의미: 파서 객체 = 규칙대로 판단, None = 제한 없음, False = 확인 실패(수집 안 함).
_robots_cache: dict[str, robotparser.RobotFileParser | None] = {}
_last_request = 0.0


class NewsApiError(RuntimeError):
    pass


# 언론사 서버에 부담을 주지 않도록 직전 요청 뒤 최소 REQUEST_DELAY초가 지나도록 기다린다.
def _wait() -> None:
    global _last_request
    gap = time.monotonic() - _last_request
    if gap < REQUEST_DELAY:
        time.sleep(REQUEST_DELAY - gap)
    _last_request = time.monotonic()


# API 응답의 <b> 태그를 지우고 &quot; 같은 HTML 특수문자를 원래 글자로 되돌린다.
def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    return html.unescape(text).strip()


# 이 URL을 수집해도 되는지 해당 사이트의 robots.txt로 확인한다.
def allowed_by_robots(url: str) -> bool:
    parts = urlparse(url)
    base = f"{parts.scheme}://{parts.netloc}"
    if base not in _robots_cache:
        rp = robotparser.RobotFileParser()
        try:
            resp = requests.get(base + "/robots.txt", headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
            if resp.status_code >= 400:
                rp = None  # robots.txt 없음 → 제한 없음
            else:
                rp.parse(resp.text.splitlines())
        except requests.RequestException:
            rp = False  # 확인 실패 → 안전하게 수집하지 않음
        _robots_cache[base] = rp
    rp = _robots_cache[base]
    if rp is None:
        return True
    if rp is False:
        return False
    return rp.can_fetch(USER_AGENT, url)


# 네이버 검색 API로 기사 목록(제목, 주소, 날짜, 짧은 설명)을 받는다. 본문은 포함되지 않는다.
# display는 한 번에 받을 개수, start는 시작 위치, sort=date는 최신순이다.
def search_news(query: str, display: int = 20, start: int = 1) -> list[dict]:
    cid, secret = os.getenv("NAVER_CLIENT_ID"), os.getenv("NAVER_CLIENT_SECRET")
    if not cid or not secret:
        raise NewsApiError("NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 이 .env 에 설정되지 않았습니다.")
    # NAVER_API 값에 따라 주소와 인증 헤더 이름을 고른다. 모르는 값이면 hub를 쓴다.
    url, id_header, secret_header = API.get(os.getenv("NAVER_API", "hub").lower(), API["hub"])
    resp = requests.get(
        url,
        params={"query": query, "display": display, "start": start, "sort": "date"},
        headers={id_header: cid, secret_header: secret},
        timeout=TIMEOUT,
    )
    if resp.status_code != 200:
        raise NewsApiError(f"네이버 검색 API 오류 {resp.status_code}: {resp.text[:200]}")
    try:
        data = resp.json()
    except ValueError:
        raise NewsApiError(f"네이버 검색 API 응답을 해석할 수 없습니다: {resp.text[:200]}")
    items = []
    for it in data.get("items", []):
        # originallink는 언론사 원문 주소다. 네이버 뉴스 주소는 수집이 금지되어 있으므로 원문을 먼저 쓴다.
        url = it.get("originallink") or it.get("link")
        try:
            # "Mon, 02 Nov 2026 09:00:00 +0900" 형식을 DB에서 정렬하기 쉬운 형식으로 바꾼다.
            published = parsedate_to_datetime(it["pubDate"]).strftime("%Y-%m-%d %H:%M:%S")
        except (KeyError, TypeError, ValueError):
            published = None
        items.append({
            "title": _clean(it.get("title", "")),
            "url": url,
            "published_at": published,
            "description": _clean(it.get("description", "")),
        })
    return items


# HTML에서 기사 본문만 뽑는다. 언론사마다 구조가 달라서 알려진 선택자를 차례로 시도한다.
def _extract_body(soup: BeautifulSoup) -> str:
    # 본문이 아닌 요소를 먼저 제거한다.
    for tag in soup(["script", "style", "noscript", "iframe", "figure", "figcaption", "table", "aside"]):
        tag.decompose()
    for sel in BODY_SELECTORS:
        node = soup.select_one(sel)
        if node:
            text = node.get_text("\n", strip=True)
            # 너무 짧으면 본문이 아닌 영역을 잘못 고른 것으로 보고 다음 선택자를 시도한다.
            if len(text) > 200:
                return text
    # 선택자가 맞지 않으면 <p> 글자가 가장 많은 블록을 본문으로 본다
    best, best_len = "", 0
    for div in soup.find_all(["div", "section"]):
        ps = div.find_all("p", recursive=False)
        text = "\n".join(p.get_text(" ", strip=True) for p in ps)
        if len(text) > best_len:
            best, best_len = text, len(text)
    return best


# 기자 이메일, 저작권 문구처럼 요약을 방해하는 줄을 지우고 공백을 정리한다.
def _clean_body(text: str) -> str:
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if not line or "@" in line and len(line) < 60:  # 기자 이메일 줄
            continue
        if re.search(r"무단\s*전재|재배포\s*금지|Copyright|ⓒ|©", line):
            continue
        lines.append(line)
    text = re.sub(r"\[[^\]]{0,20}기자\]|\([^)]{0,30}=\S{0,10}\)", " ", " ".join(lines))  # [홍길동 기자], (서울=연합뉴스)
    return re.sub(r"\s+", " ", text).strip()


def fetch_article(url: str) -> tuple[str | None, str | None]:
    """(언론사명, 본문). 수집할 수 없으면 (None, None)."""
    if not url or not allowed_by_robots(url):
        return None, None
    _wait()
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        resp.raise_for_status()
    except requests.RequestException:
        return None, None
    # 서버가 문자 인코딩을 알려 주지 않으면 requests가 ISO-8859-1로 가정해 한글이 깨지므로, 내용을 보고 추정한 값을 쓴다.
    resp.encoding = resp.apparent_encoding if resp.encoding in (None, "ISO-8859-1") else resp.encoding
    soup = BeautifulSoup(resp.text, "lxml")
    # 언론사 이름은 페이지의 메타 태그에서 읽는다.
    site = soup.find("meta", property="og:site_name")
    press = site["content"].strip() if site and site.get("content") else None
    body = _clean_body(_extract_body(soup))
    # 100자 이하는 제대로 된 본문이 아니라고 보고 None을 돌려준다. 그러면 collect가 API 설명으로 대체한다.
    return press, (body if len(body) > 100 else None)


# 언론사 이름을 못 읽었을 때 도메인을 대신 표시한다. 예: www.abc.co.kr → abc.co.kr
def press_from_url(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


# 기사에서 다른 이름으로 더 많이 쓰는 종목
ALIASES = {"NAVER": ["네이버"], "LG에너지솔루션": ["LG엔솔"], "SK하이닉스": ["하이닉스"], "기아": ["기아차"]}


def _name_pattern(stock_name: str) -> re.Pattern:
    """종목명 뒤에 조사나 문장부호가 올 때만 일치한다. '카카오게임즈', '카카오맵' 같은 다른 이름은 제외."""
    names = "|".join(re.escape(n) for n in [stock_name] + ALIASES.get(stock_name, []))
    # 예: "카카오는"(조사), "카카오,"(문장부호), 문장 끝의 "카카오"는 일치하고 "카카오게임즈"는 일치하지 않는다.
    particle = "은|는|이|가|을|를|의|와|과|도|에|로|만|측|株"
    # (?=...)는 뒤에 오는 글자를 확인만 하고 일치 범위에는 넣지 않는 문법이다.
    return re.compile(rf"(?:{names})(?:(?=[^가-힣A-Za-z0-9])|$|(?={particle}))", re.IGNORECASE)


def candidates(stock_name: str, items: list[dict]) -> list[dict]:
    """제목에 종목명이 있는 기사를 먼저, 부족하면 요약문에만 있는 기사를 뒤에 둔다. 둘 다 없으면 제외."""
    pattern = _name_pattern(stock_name)
    in_title, in_desc = [], []
    for it in items:
        if pattern.search(it["title"]):
            in_title.append(it)
        elif pattern.search(it["description"]):
            in_desc.append(it)
    return in_title + in_desc


SIMILAR_THRESHOLD = 0.4  # 실제 기사로 확인: 같은 사건 0.4 이상, 다른 기사 0.2 이하
# 기사 제목에 자주 쓰는 줄임말 → 원래 말 (비교할 때만 사용)
TITLE_SYNONYMS = {"유증": "유상증자", "영업익": "영업이익", "순익": "순이익", "목표가": "목표주가", "자사주": "자기주식"}


def _title_grams(title: str, stock_name: str) -> set[str]:
    """제목에서 말머리·종목명·기호를 빼고 두 글자씩 자른 조각."""
    # [속보] 같은 말머리와 모든 기사에 공통인 종목명은 비교에 방해되므로 지운다.
    text = re.sub(r"\[[^\]]*\]", " ", title)
    for n in [stock_name] + ALIASES.get(stock_name, []):
        text = re.sub(re.escape(n), " ", text, flags=re.IGNORECASE)
    # "유증"과 "유상증자"를 같은 말로 비교하도록 줄임말을 펼친다. 뒤에 한글이 이어지는 경우는 다른 단어로 보고 제외한다.
    for short, full in TITLE_SYNONYMS.items():
        text = re.sub(rf"{short}(?![가-힣])", full, text)
    text = re.sub(r"[^가-힣A-Za-z0-9]", "", text).lower()
    # 예: "실적발표" → {"실적", "적발", "발표"}. 단어 순서가 달라도 겹치는 조각으로 비슷한 정도를 잴 수 있다.
    return {text[i:i + 2] for i in range(len(text) - 1)}


def is_similar(title_a: str, title_b: str, stock_name: str) -> bool:
    """같은 사건을 다룬 기사인지 제목으로 판단한다."""
    a, b = _title_grams(title_a, stock_name), _title_grams(title_b, stock_name)
    if not a or not b:
        return title_a == title_b
    common = len(a & b)
    if min(len(a), len(b)) < 4:  # 아주 짧은 제목은 거의 같을 때만 같은 기사로 본다
        # 짧은 제목은 우연히 겹치기 쉬워서, 전체 조각 대비 겹침으로 엄격하게 본다.
        return common / len(a | b) >= 0.8
    # 보통은 짧은 쪽 제목 기준으로 겹침을 잰다. 길이가 다른 제목도 같은 사건이면 합칠 수 있다.
    return common / min(len(a), len(b)) >= SIMILAR_THRESHOLD


def dedupe(items: list[dict], stock_name: str) -> list[dict]:
    """비슷한 제목의 기사를 하나로 합친다. 앞에 있는(최신) 기사를 남긴다."""
    kept: list[dict] = []
    for it in items:
        if not any(is_similar(it["title"], k["title"], stock_name) for k in kept):
            kept.append(it)
    return kept


def collect(stock_name: str, limit: int = 5, skip_url=lambda url: False) -> list[dict]:
    """종목 관련 최신 기사 limit건을 수집한다. skip_url(url)이 True면 이미 저장된 기사로 보고 건너뛴다."""
    # 1단계: API에서 후보를 모은다(주소 기준으로 중복 제거).
    seen, unique = set(), []
    for start in (1, 101):  # 후보가 모자라면 다음 100건까지 본다
        for query in [stock_name] + ALIASES.get(stock_name, []):
            for it in search_news(query, display=100, start=start):
                if it["url"] not in seen:
                    seen.add(it["url"])
                    unique.append(it)
        # 관련 기사가 충분하면 다음 페이지를 요청하지 않아 API 호출을 아낀다.
        if len(dedupe(candidates(stock_name, unique), stock_name)) >= limit:
            break
    # 2단계: 관련 있는 순서로 limit건을 채운다. 이미 저장된 기사는 본문을 다시 받지 않는다.
    results = []
    for it in dedupe(candidates(stock_name, unique), stock_name):
        if len(results) >= limit:
            break
        if skip_url(it["url"]):
            results.append({**it, "cached": True})
            continue
        press, body = fetch_article(it["url"])
        results.append({
            **it,
            "press": press or press_from_url(it["url"]),
            "body": body or it["description"],  # 본문을 못 가져오면 API 요약 문구로 대체
            "cached": False,
        })
    return results
