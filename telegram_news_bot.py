"""
실시간 뉴스 텔레그램 봇 (Gemini + Google 검색)
Fly.io 배포용 — 환경변수로 설정값을 읽습니다.

환경변수 설정 (fly.io secrets):
  TELEGRAM_TOKEN    : BotFather에서 발급한 봇 토큰
  TELEGRAM_CHAT_ID  : 본인 Chat ID (숫자)
  GEMINI_API_KEY    : Google AI Studio에서 발급한 키

명령어:
  /news           : 즉시 뉴스 가져오기
  /auto on 30     : 30분마다 자동 전송
  /auto off       : 자동 전송 중단
  /topics         : 현재 관심 분야 보기
  /set AI,주식    : 관심 분야 변경
  /status         : 현재 상태 확인
  /help           : 도움말
"""

import os
import time
import threading
import re
import json
import requests
import schedule
from datetime import datetime

import google.generativeai as genai
from google.generativeai.types import Tool, GenerationConfig

# ──────────────────────────────────────────────
#  환경변수에서 설정값 읽기 (Fly.io secrets)
# ──────────────────────────────────────────────
TELEGRAM_TOKEN    = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID  = os.environ["TELEGRAM_CHAT_ID"]
GEMINI_API_KEY    = os.environ["GEMINI_API_KEY"]

# 기본 관심 분야
DEFAULT_TOPICS = ["AI 인공지능", "한국 주식", "글로벌 경제"]

# Gemini 모델
GEMINI_MODEL = "gemini-2.0-flash"
# ──────────────────────────────────────────────

# Gemini 초기화
genai.configure(api_key=GEMINI_API_KEY)

google_search_tool = Tool(google_search=genai.protos.GoogleSearch())

model = genai.GenerativeModel(
    model_name=GEMINI_MODEL,
    tools=[google_search_tool],
    generation_config=GenerationConfig(temperature=0.3),
)

# 상태 관리
state = {
    "topics": DEFAULT_TOPICS.copy(),
    "auto_interval": None,
    "last_sent": None,
}


# ─── 텔레그램 API ───────────────────────────────

def tg_send(text: str):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "Markdown",
        "disable_web_page_preview": True,
    }
    try:
        r = requests.post(url, json=payload, timeout=10)
        r.raise_for_status()
    except Exception as e:
        print(f"[전송 오류] {e}")


def tg_get_updates(offset: int = 0):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates"
    try:
        r = requests.get(url, params={"offset": offset, "timeout": 30}, timeout=35)
        return r.json().get("result", [])
    except Exception:
        return []


# ─── 뉴스 가져오기 (Gemini + Google 검색) ──────────

def fetch_news(topics: list) -> str:
    topics_str = ", ".join(topics)
    now = datetime.now().strftime("%Y년 %m월 %d일 %H:%M")

    prompt = f"""오늘({now}) 기준으로 다음 분야의 최신 뉴스를 Google 검색으로 찾아서
각 분야당 1~2개씩, 총 {min(len(topics) * 2, 8)}개 이내로 정리해 주세요.

분야: {topics_str}

반드시 JSON 배열만 출력하고, 다른 설명이나 마크다운 코드블록 없이 순수 JSON만 반환하세요.

[
  {{
    "topic": "분야명",
    "title": "뉴스 제목",
    "summary": "핵심 내용 2문장",
    "source": "출처",
    "time": "몇 시간 전 또는 오늘/어제"
  }}
]"""

    try:
        response = model.generate_content(prompt)
        raw = response.text.strip()
        raw = re.sub(r"```(?:json)?", "", raw).strip("`").strip()
        match = re.search(r"\[[\s\S]*\]", raw)
        if not match:
            return "❌ 뉴스를 파싱하지 못했습니다. 잠시 후 다시 시도해 주세요."
        news_list = json.loads(match.group())
    except Exception as e:
        return f"❌ 뉴스 수집 오류: {e}"

    lines = [f"📰 *실시간 뉴스* — {now}\n"]
    for n in news_list:
        lines.append(
            f"🔹 *[{n.get('topic', '')}] {n.get('title', '')}*\n"
            f"{n.get('summary', '')}\n"
            f"_출처: {n.get('source', '')} · {n.get('time', '최근')}_\n"
        )
    return "\n".join(lines)


# ─── 자동 전송 스케줄러 ─────────────────────────

def auto_send_job():
    print(f"[자동] 뉴스 전송 중... {datetime.now().strftime('%H:%M')}")
    tg_send("⏰ *자동 뉴스 알림*")
    msg = fetch_news(state["topics"])
    tg_send(msg)
    state["last_sent"] = datetime.now()


def start_auto(interval_min: int):
    schedule.clear("auto_news")
    schedule.every(interval_min).minutes.do(auto_send_job).tag("auto_news")
    state["auto_interval"] = interval_min
    print(f"[자동] {interval_min}분마다 뉴스 전송 시작")


def stop_auto():
    schedule.clear("auto_news")
    state["auto_interval"] = None
    print("[자동] 뉴스 전송 중단")


def scheduler_thread():
    while True:
        schedule.run_pending()
        time.sleep(10)


# ─── 명령어 핸들러 ──────────────────────────────

def handle_command(text: str):
    text = text.strip()

    if text in ("/start", "/help"):
        tg_send(
            "👋 *뉴스 봇 도움말* _(Gemini 구동)_\n\n"
            "/news — 즉시 뉴스 가져오기\n"
            "/auto on 30 — 30분마다 자동 전송\n"
            "/auto off — 자동 전송 중단\n"
            "/topics — 현재 관심 분야 보기\n"
            "/set AI,주식,부동산 — 관심 분야 변경\n"
            "/status — 현재 상태 확인\n"
            "/help — 도움말"
        )

    elif text == "/news":
        tg_send("🔍 Gemini가 뉴스를 검색 중입니다... (10~30초 소요)")
        msg = fetch_news(state["topics"])
        tg_send(msg)
        state["last_sent"] = datetime.now()

    elif text.startswith("/auto"):
        parts = text.split()
        if len(parts) >= 2 and parts[1] == "off":
            stop_auto()
            tg_send("🔕 자동 뉴스 전송을 *중단*했습니다.")
        elif len(parts) >= 3 and parts[1] == "on":
            try:
                mins = int(parts[2])
                if mins < 5:
                    tg_send("⚠️ 최소 5분 이상으로 설정해 주세요.")
                else:
                    start_auto(mins)
                    tg_send(f"✅ *{mins}분*마다 자동 뉴스 전송 시작!\n첫 뉴스를 바로 가져올게요.")
                    auto_send_job()
            except ValueError:
                tg_send("⚠️ 사용법: /auto on 30  (숫자는 분 단위)")
        else:
            tg_send("사용법:\n/auto on 30 — 30분마다 자동 전송\n/auto off — 중단")

    elif text == "/topics":
        topics_str = "\n".join(f"  • {t}" for t in state["topics"])
        tg_send(f"📌 *현재 관심 분야:*\n{topics_str}")

    elif text.startswith("/set "):
        raw = text[5:].strip()
        new_topics = [t.strip() for t in raw.split(",") if t.strip()]
        if not new_topics:
            tg_send("⚠️ 사용법: /set AI,주식,부동산")
        else:
            state["topics"] = new_topics
            tg_send("✅ 관심 분야를 변경했습니다:\n" + "\n".join(f"  • {t}" for t in new_topics))

    elif text == "/status":
        auto_str = f"{state['auto_interval']}분마다 자동" if state["auto_interval"] else "꺼짐"
        last_str = state["last_sent"].strftime("%H:%M") if state["last_sent"] else "없음"
        tg_send(
            f"📊 *현재 상태*\n"
            f"AI 엔진: Gemini ({GEMINI_MODEL})\n"
            f"자동 전송: {auto_str}\n"
            f"마지막 전송: {last_str}\n"
            f"관심 분야: {', '.join(state['topics'])}"
        )

    else:
        tg_send("❓ 알 수 없는 명령어입니다. /help 로 확인하세요.")


# ─── 메인 폴링 루프 ─────────────────────────────

def main():
    print("=" * 50)
    print(f"  텔레그램 뉴스 봇 시작 (Gemini {GEMINI_MODEL})")
    print(f"  관심 분야: {', '.join(state['topics'])}")
    print("=" * 50)

    t = threading.Thread(target=scheduler_thread, daemon=True)
    t.start()

    tg_send(
        f"🤖 *뉴스 봇이 시작되었습니다!*\n"
        f"AI 엔진: Gemini ({GEMINI_MODEL})\n"
        f"/help 로 명령어를 확인하세요."
    )

    offset = 0
    while True:
        updates = tg_get_updates(offset)
        for update in updates:
            offset = update["update_id"] + 1
            msg = update.get("message", {})
            text = msg.get("text", "")
            chat_id = str(msg.get("chat", {}).get("id", ""))

            if chat_id != str(TELEGRAM_CHAT_ID):
                continue

            if text.startswith("/"):
                print(f"[명령] {text}")
                handle_command(text)

        time.sleep(1)


if __name__ == "__main__":
    main()
