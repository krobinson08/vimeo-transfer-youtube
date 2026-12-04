#!/bin/python3

import csv
import json
import os
import time
from datetime import datetime, timezone
from dotenv import load_dotenv
import vimeo

load_dotenv()

ACCESS_TOKEN = os.getenv("VIMEO_ACCESS_TOKEN")
CLIENT_ID = os.getenv("VIMEO_CLIENT_ID")
CLIENT_SECRET = os.getenv("VIMEO_CLIENT_SECRET")

if not ACCESS_TOKEN:
    raise ValueError("Missing VIMEO_ACCESS_TOKEN in .env file.")

client = vimeo.VimeoClient(
    token=ACCESS_TOKEN,
    key=CLIENT_ID,
    secret=CLIENT_SECRET,
)

FIELDS = (
    "uri,name,description,privacy.view,width,height,"
    "files.codec,files.width,files.height,files.fps,files.size"
)


def wait_for_rate_limit(headers, buffer_requests=2):
    """Pause until X-RateLimit-Reset if remaining requests drop to or below buffer_requests."""
    remaining = headers.get("X-RateLimit-Remaining")
    reset_header = headers.get("X-RateLimit-Reset")

    if remaining is not None and int(remaining) <= buffer_requests:
        sleep_seconds = 60
        if reset_header:
            reset_dt = datetime.fromisoformat(reset_header.replace("Z", "+00:00"))
            now_dt = datetime.now(timezone.utc)
            sleep_seconds = max((reset_dt - now_dt).total_seconds() + 1, 1)

        print(f"\nRate limit low ({remaining} remaining). Sleeping {sleep_seconds:.1f}s until reset...")
        time.sleep(sleep_seconds)


def fetch_with_rate_limit(url, params=None):
    """Make a GET request via PyVimeo while respecting rate limits and 429 responses."""
    while True:
        response = client.get(url, params=params)

        if response.status_code == 429:
            wait_for_rate_limit(response.headers, buffer_requests=999999)
            continue

        response.raise_for_status()
        wait_for_rate_limit(response.headers)
        return response.json()


def get_all_videos():
    videos_data = []
    next_url = "/me/videos"
    params = {
        "per_page": 100,
        "fields": FIELDS,
    }
    page = 1

    while next_url:
        payload = fetch_with_rate_limit(next_url, params=params)
        total_videos = payload.get("total", "?")

        for item in payload.get("data", []):
            video_id = item.get("uri", "").split("/")[-1]
            files = item.get("files", [])

            # Pick the highest-resolution video file available
            video_files = [f for f in files if f.get("width") and f.get("height")]
            best_file = max(
                video_files,
                key=lambda f: (f.get("width", 0) * f.get("height", 0), f.get("size", 0)),
                default={},
            )

            width = best_file.get("width") or item.get("width")
            height = best_file.get("height") or item.get("height")
            resolution = f"{width}x{height}" if width and height else None

            size_bytes = best_file.get("size")
            size_mb = round(size_bytes / (1024 * 1024), 2) if size_bytes is not None else None

            privacy_view = item.get("privacy", {}).get("view")
            visibility = "public" if privacy_view == "anybody" else "private"

            videos_data.append({
                "id": video_id,
                "name": item.get("name"),
                "description": item.get("description"),
                "visibility": visibility,
                "privacy_setting": privacy_view,
                "codec": best_file.get("codec"),
                "resolution": resolution,
                "framerate": best_file.get("fps"),
                "size_mb": size_mb,
            })

        print(f"Page {page}: Fetched {len(videos_data)} / {total_videos} videos...")
        page += 1
        next_url = payload.get("paging", {}).get("next")
        params = None

    return videos_data


def save_files(data):
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base_filename = f"vimeo-{timestamp}"

    total_mb = round(sum(v["size_mb"] for v in data if v["size_mb"] is not None), 2)
    total_gb = round(total_mb / 1024, 2)

    # 1. Save to JSON
    json_filename = f"{base_filename}.json"
    with open(json_filename, "w", encoding="utf-8") as jf:
        json.dump(data, jf, indent=2, ensure_ascii=False)

    # 2. Save to CSV (with a TOTAL row at the bottom)
    csv_filename = f"{base_filename}.csv"
    fieldnames = [
        "id",
        "name",
        "description",
        "visibility",
        "privacy_setting",
        "codec",
        "resolution",
        "framerate",
        "size_mb",
    ]
    with open(csv_filename, "w", newline="", encoding="utf-8-sig") as cf:
        writer = csv.DictWriter(cf, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(data)
        writer.writerow({"name": "TOTAL", "size_mb": total_mb})

    print(f"\nExported {len(data)} videos to:")
    print(f" - {json_filename}")
    print(f" - {csv_filename}")
    print(f"Total size: {total_mb:,.2f} MB ({total_gb:,.2f} GB)")


if __name__ == "__main__":
    videos = get_all_videos()
    save_files(videos)
