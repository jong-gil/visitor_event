import json
import os
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import uuid4
from flask import Flask, make_response, render_template, request
from flask.cli import load_dotenv

app = Flask(__name__)
load_dotenv()
app.secret_key = os.environ.get("FLASK_SECRET_KEY")

REDIS_URL = os.environ.get("UPSTASH_REDIS_REST_URL", "").rstrip("/")
REDIS_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")

COOKIE_NAME = "device_event_id"
WIN_EVERY_N = 10  # 10번째, 20번째, 30번째... 방문자 당첨
COUNTER_KEY = "event:total_visitors"
PARTICIPANT_PREFIX = "event:participant:"


class RedisConfigError(RuntimeError):
    pass

def redis_command(*args) -> object:
    """Upstash Redis REST API에 명령을 전송하고 result를 반환합니다."""
    if not REDIS_URL or not REDIS_TOKEN:
        raise RedisConfigError(
            "UPSTASH_REDIS_REST_URL 또는 UPSTASH_REDIS_REST_TOKEN 환경변수가 설정되지 않았습니다."
        )

    encoded_path = "/".join(quote(str(arg), safe="") for arg in args)
    url = f"{REDIS_URL}/{encoded_path}"

    req = Request(
        url,
        method="POST",
        headers={
            "Authorization": f"Bearer {REDIS_TOKEN}",
        },
    )
    try:
        with urlopen(req, timeout=5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            if "error" in payload and payload["error"]:
                raise RuntimeError(f"Redis 오류: {payload['error']}")
            return payload.get("result")
    except (HTTPError, URLError) as exc:
        raise RuntimeError(f"Redis 통신 실패: {exc}") from exc


def get_client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or ""

def parse_hash_result(raw_result) -> dict[str, str]:
    """Redis HGETALL 결과(리스트 또는 딕셔너리 형태)를 dict로 변환합니다."""
    if not raw_result:
        return {}
    if isinstance(raw_result, dict):
        return {str(k): str(v) for k, v in raw_result.items()}
    if isinstance(raw_result, list):
        it = iter(raw_result)
        return {str(k): str(v) for k, v in zip(it, it)}
    return {}

@app.route("/")
def index():
    raw_cookie = request.cookies.get(COOKIE_NAME)
    device_id = raw_cookie.strip() if raw_cookie else None

    # 1) 기존 쿠키가 있으면 Redis 해시에서 참여 기록 조회
    if device_id:
        participant_key = f"{PARTICIPANT_PREFIX}{device_id}"
        raw_data = redis_command("HGETALL", participant_key)
        participant = parse_hash_result(raw_data)

        if participant and "visitor_num" in participant:
            return render_template(
                "already.html",
                visitor_num=int(participant["visitor_num"]),
                is_winner=participant.get("is_winner") == "1",
            )

    # 2) 신규 참여(또는 DB에 없는 쿠키): INCR로 원자적 순번 발급
    incr_result = redis_command("INCR", COUNTER_KEY)
    new_visitor_num = int(incr_result)
    is_winner = 1 if (new_visitor_num % WIN_EVERY_N == 0) else 0

    new_device_id = device_id or str(uuid4())
    participant_key = f"{PARTICIPANT_PREFIX}{new_device_id}"
    now_iso = datetime.now(timezone.utc).isoformat()
    client_ip = get_client_ip()
    user_agent = request.headers.get("User-Agent", "")[:300]

    redis_command(
        "HSET",
        participant_key,
        "visitor_num",
        str(new_visitor_num),
        "is_winner",
        str(is_winner),
        "client_ip",
        client_ip,
        "user_agent",
        user_agent,
        "created_at",
        now_iso,
    )

    template_name = "win.html" if is_winner else "lose.html"
    resp = make_response(
        render_template(template_name, visitor_num=new_visitor_num)
    )
    resp.set_cookie(
        COOKIE_NAME,
        new_device_id,
        max_age=60 * 60 * 24 * 30,
        path="/",
        httponly=True,
        samesite="Lax",
        secure=request.is_secure,
    )
    return resp



if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001, debug=True)