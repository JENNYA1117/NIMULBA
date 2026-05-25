"""
US Food Trend Detector
Sources: Google Trends (pytrends) + Reddit (PRAW)

Reddit 설정:
  1. https://www.reddit.com/prefs/apps 에서 앱 생성 (type: script)
  2. .env 파일에 아래 값 저장:
       REDDIT_CLIENT_ID=xxx
       REDDIT_CLIENT_SECRET=xxx

Google Trends:
  - 클라우드 서버 IP 차단으로 인해 로컬 환경에서만 동작합니다.
  - 로컬에서 실행 시 자동으로 활성화됩니다.
"""

import os
import time
import re
from collections import Counter
from datetime import datetime, timezone

import pandas as pd

# .env 파일 로드 (python-dotenv 없이 직접 파싱)
_env_path = os.path.join(os.path.dirname(__file__), ".env")
if os.path.exists(_env_path):
    with open(_env_path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

# ── Google Trends ─────────────────────────────────────────────────────────────

FOOD_KEYWORDS = [
    "birria tacos",
    "smash burger",
    "cottage cheese",
    "pistachio cream",
    "Dubai chocolate",
    "hot honey",
    "bento cake",
    "pickle pizza",
]


def fetch_google_trends(keywords: list[str], timeframe: str = "today 3-m") -> pd.DataFrame:
    """
    키워드별 최근 검색량 추이를 반환합니다.
    timeframe 예시: 'today 1-m', 'today 3-m', 'today 12-m'
    ※ 클라우드 환경에서는 Google이 403을 반환합니다 — 로컬에서 실행하세요.
    """
    from pytrends.request import TrendReq

    pytrends = TrendReq(hl="en-US", tz=300)  # tz=300 → US Central
    results = []

    # pytrends는 한 번에 최대 5개 키워드 처리
    for i in range(0, len(keywords), 5):
        batch = keywords[i : i + 5]
        pytrends.build_payload(batch, cat=71, geo="US", timeframe=timeframe)  # cat=71: Food & Drink
        df = pytrends.interest_over_time()
        if not df.empty:
            df = df.drop(columns=["isPartial"], errors="ignore")
            results.append(df)
        time.sleep(1)

    if not results:
        return pd.DataFrame()

    combined = pd.concat(results, axis=1)
    combined.index.name = "date"
    return combined


def summarize_trends(df: pd.DataFrame) -> pd.DataFrame:
    """최근 4주 평균과 이전 4주 평균을 비교해 상승률을 계산합니다."""
    if df.empty or len(df) < 8:
        return pd.DataFrame()

    recent = df.iloc[-4:].mean()
    prior  = df.iloc[-8:-4].mean().replace(0, 1)
    growth = ((recent - prior) / prior * 100).round(1)

    return pd.DataFrame({
        "recent_avg": recent.round(1),
        "prior_avg":  prior.round(1),
        "growth_%":   growth,
    }).sort_values("growth_%", ascending=False)


# ── Reddit ────────────────────────────────────────────────────────────────────

FOOD_SUBREDDITS = ["food", "recipes", "cooking", "FoodPorn", "AskCulinary"]


def fetch_reddit_posts(subreddits: list[str], limit: int = 50) -> pd.DataFrame:
    """
    PRAW로 Reddit hot 게시글을 수집합니다.
    환경변수 REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET 필요.
    """
    import praw

    client_id     = os.environ.get("REDDIT_CLIENT_ID", "")
    client_secret = os.environ.get("REDDIT_CLIENT_SECRET", "")

    if not client_id or not client_secret:
        raise EnvironmentError(
            "Reddit credentials 없음.\n"
            "  1. https://www.reddit.com/prefs/apps 에서 'script' 앱 생성\n"
            "  2. .env 파일에 REDDIT_CLIENT_ID=xxx / REDDIT_CLIENT_SECRET=xxx 추가"
        )

    reddit = praw.Reddit(
        client_id=client_id,
        client_secret=client_secret,
        user_agent="food-trend-bot/1.0 (by u/your_username)",
    )

    rows = []
    for sub_name in subreddits:
        try:
            for post in reddit.subreddit(sub_name).hot(limit=limit):
                rows.append({
                    "subreddit": sub_name,
                    "title":     post.title,
                    "score":     post.score,
                    "comments":  post.num_comments,
                    "created":   datetime.fromtimestamp(post.created_utc, tz=timezone.utc).strftime("%Y-%m-%d"),
                    "url":       post.url,
                })
            time.sleep(0.5)
        except Exception as e:
            print(f"  [skip] r/{sub_name}: {e}")

    return pd.DataFrame(rows)


def extract_food_keywords(df: pd.DataFrame, top_n: int = 20) -> pd.Series:
    """제목에서 음식 관련 단어 빈도를 추출합니다."""
    stopwords = {
        "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for",
        "of", "with", "my", "i", "is", "it", "this", "that", "made", "make",
        "just", "from", "what", "how", "do", "did", "first", "time", "home",
        "your", "our", "any", "so", "like", "not", "have", "been", "can",
    }
    all_words = []
    for title in df["title"].dropna():
        words = re.findall(r"[a-zA-Z]{3,}", title.lower())
        all_words.extend(w for w in words if w not in stopwords)

    return pd.Series(Counter(all_words)).sort_values(ascending=False).head(top_n)


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print("=" * 55)
    print("  US Food Trend Report")
    print(f"  Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print("=" * 55)

    # 1. Google Trends
    print("\n[1] Google Trends — 최근 3개월 검색량 추이 (US)")
    print("    키워드:", ", ".join(FOOD_KEYWORDS))
    try:
        df_trends = fetch_google_trends(FOOD_KEYWORDS, timeframe="today 3-m")
        summary = summarize_trends(df_trends)
        if not summary.empty:
            print("\n  최근 4주 vs 이전 4주 — 상승률 순위:")
            print(summary.to_string())
            df_trends.to_csv("trends_raw.csv")
            print("\n  원본 데이터 → trends_raw.csv 저장")
        else:
            print("  데이터 부족 또는 응답 없음")
    except Exception as e:
        print(f"  [건너뜀] {e}")
        print("  → 로컬 환경에서 실행하면 Google Trends 데이터를 수집할 수 있습니다.")

    # 2. Reddit
    print("\n[2] Reddit — 인기 게시글 수집")
    print("    서브레딧:", ", ".join(f"r/{s}" for s in FOOD_SUBREDDITS))
    try:
        df_reddit = fetch_reddit_posts(FOOD_SUBREDDITS, limit=50)
        if not df_reddit.empty:
            print(f"\n  수집된 게시글: {len(df_reddit)}개")

            print("\n  Top 10 게시글 (score 기준):")
            top = df_reddit.nlargest(10, "score")[["subreddit", "title", "score", "comments"]]
            for _, row in top.iterrows():
                print(f"    [{row['subreddit']}] {row['title'][:60]}  ↑{row['score']}")

            print("\n  자주 등장하는 단어 Top 20:")
            print(" ", dict(extract_food_keywords(df_reddit, top_n=20)))

            df_reddit.to_csv("reddit_posts.csv", index=False)
            print("\n  원본 데이터 → reddit_posts.csv 저장")
    except EnvironmentError as e:
        print(f"\n  [설정 필요]\n  {e}")
    except Exception as e:
        print(f"  [오류] {e}")

    print("\n" + "=" * 55)
    print("  완료")
    print("=" * 55)


if __name__ == "__main__":
    main()
