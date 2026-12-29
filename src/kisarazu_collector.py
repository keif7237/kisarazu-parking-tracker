from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import hashlib
import os
import requests
import jpholiday

JST = timezone(timedelta(hours=9))

PARKING_SOURCES: list[tuple[str, str]] = [
    ("001", "https://cnt.parkingweb.jp/000000/000020/000001/001/0020parking_status.png"),
    ("002", "https://cnt.parkingweb.jp/000000/000020/000001/002/0020parking_status.png"),
    ("003", "https://cnt.parkingweb.jp/000000/000020/000001/003/0020parking_status.png"),
]

KNOWN_HASH_MAP: dict[tuple[str, str], tuple[str, str]] = {
    ("001", "4fe5af34b2d8da21437c7cdd62a8bab1400537ed7810263841f711eb5387527e"): ("空車", "available"),
    ("001", "c037f0a45a047bfb27bbcf119e0de1f6a579917dbbe87893d056083c7c39dd59"): ("満車", "full"),
    ("002", "4ee221b74e8bdc581d3e426f938fdba66daede6d885b91061e9b658723d95a0e"): ("空車", "available"),
    ("002", "69d2ff995cd42d389a233c299d1b09bbd90e5004570caf709c58c61aac43038c"): ("満車", "full"),
    ("003", "32d72c17c17105ee920a8ea20ef5c39d8d9628e6583a2e661a6e6c164a822f72"): ("空車", "available"),
}


@dataclass
class KisarazuParkingSnapshot:
    fetched_at: str
    slot_code: str
    image_url: str
    image_sha256: str
    raw_status: str
    status: str
    day_of_week: int
    is_holiday: bool


def classify_image_bytes(slot_code: str, img_bytes: bytes) -> tuple[str, str, str]:
    digest = hashlib.sha256(img_bytes).hexdigest()
    key = (slot_code, digest)
    if key in KNOWN_HASH_MAP:
        raw_status, norm_status = KNOWN_HASH_MAP[key]
        return digest, raw_status, norm_status
    return digest, f"UNKNOWN_HASH:{digest[:12]}", "unknown"


def collect_kisarazu_parking(timeout_sec: int = 15) -> list[dict]:
    now_jst = datetime.now(JST)
    is_hol = jpholiday.is_holiday(now_jst.date())
    dow = now_jst.weekday()
    fetched_iso = now_jst.isoformat()

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://mitsui-shopping-park.com/mop/kisarazu/access/",
    }

    rows: list[dict] = []
    for slot_code, url in PARKING_SOURCES:
        resp = requests.get(url, headers=headers, timeout=timeout_sec)
        resp.raise_for_status()
        digest, raw_status, norm_status = classify_image_bytes(slot_code, resp.content)

        snap = KisarazuParkingSnapshot(
            fetched_at=fetched_iso,
            slot_code=slot_code,
            image_url=url,
            image_sha256=digest,
            raw_status=raw_status,
            status=norm_status,
            day_of_week=dow,
            is_holiday=is_hol,
        )
        rows.append(snap.__dict__)

    return rows


def save_to_supabase(rows: list[dict], timeout_sec: int = 15) -> None:
    supabase_url = os.environ["SUPABASE_URL"].rstrip("/")
    service_key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]

    endpoint = f"{supabase_url}/rest/v1/kisarazu_parking_logs"
    headers = {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
        "Content-Type": "application/json",
        "Prefer": "return=minimal",
    }
    resp = requests.post(endpoint, headers=headers, json=rows, timeout=timeout_sec)
    if not resp.ok:
        raise RuntimeError(f"Supabase error {resp.status_code}: {resp.text}")


def run() -> None:
    rows = collect_kisarazu_parking()
    save_to_supabase(rows)
    for r in rows:
        print(f"[{r['slot_code']}] status={r['status']} raw={r['raw_status']} sha={r['image_sha256'][:12]}")


if __name__ == "__main__":
    run()
