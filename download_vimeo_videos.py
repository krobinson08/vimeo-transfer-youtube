#!/bin/python3

import argparse
import csv
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
import vimeo
from dotenv import load_dotenv
from tqdm import tqdm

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
    "files.codec,files.width,files.height,files.fps,files.size,files.link,"
    "download.codec,download.width,download.height,download.fps,download.size,download.link"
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


def load_completed_ids(json_path):
    """Load video IDs marked as download_success=True from a previous JSON file."""
    if not json_path:
        return set()

    path = Path(json_path)
    if not path.exists():
        raise FileNotFoundError(f"Specified JSON file not found: {json_path}")

    with open(path, "r", encoding="utf-8") as f:
        records = json.load(f)

    completed = {
        str(item["id"])
        for item in records
        if item.get("download_success") is True and item.get("id")
    }
    print(f"Loaded {len(completed)} previously verified downloads from '{json_path}'.")
    return completed


def get_all_videos():
    """Fetch metadata and best downloadable file links for all videos."""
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

            # Prefer 'download' links (direct MP4s), fallback to 'files'
            candidates = item.get("download") or item.get("files") or []
            video_files = [
                f for f in candidates
                if f.get("width") and f.get("height") and f.get("link")
            ]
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
                "expected_bytes": size_bytes,
                "download_url": best_file.get("link"),
                "download_success": False,
                "download_status": "pending",
            })

        print(f"Page {page}: Fetched {len(videos_data)} / {total_videos} videos...")
        page += 1
        next_url = payload.get("paging", {}).get("next")
        params = None

    return videos_data


def get_extension_from_url(url):
    """Extract file extension from URL path, defaulting to .mp4."""
    path = urlparse(url).path
    ext = os.path.splitext(path)[1]
    return ext if ext else ".mp4"


def format_export_rows(data):
    """Strip internal fields before writing JSON or CSV."""
    return [
        {k: v for k, v in item.items() if k not in ("download_url", "expected_bytes")}
        for item in data
    ]


def save_json_atomic(data, json_filename):
    """Atomically write JSON progress so power loss never corrupts the file."""
    export_rows = format_export_rows(data)
    temp_filename = f"{json_filename}.tmp"

    with open(temp_filename, "w", encoding="utf-8") as jf:
        json.dump(export_rows, jf, indent=2, ensure_ascii=False)
        jf.flush()
        os.fsync(jf.fileno())

    os.replace(temp_filename, json_filename)


def save_csv_report(data, csv_filename):
    """Save final CSV report with summary total."""
    export_rows = format_export_rows(data)
    total_mb = round(sum(v["size_mb"] for v in export_rows if v["size_mb"] is not None), 2)
    total_gb = round(total_mb / 1024, 2)
    success_count = sum(1 for v in export_rows if v["download_success"])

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
        "download_success",
        "download_status",
    ]
    with open(csv_filename, "w", newline="", encoding="utf-8-sig") as cf:
        writer = csv.DictWriter(cf, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(export_rows)
        writer.writerow({"name": "TOTAL", "size_mb": total_mb})

    print(f"\nCompleted run ({success_count} / {len(export_rows)} verified downloads):")
    print(f" - CSV saved to: {csv_filename}")
    print(f"Total size: {total_mb:,.2f} MB ({total_gb:,.2f} GB)")


def download_and_verify(video, output_dir, completed_ids, max_retries=3):
    """Download video file with progress bar, retries, and exact byte verification."""
    video_id = video["id"]
    api_bytes = video["expected_bytes"]
    download_url = video["download_url"]

    ext = get_extension_from_url(download_url) if download_url else ".mp4"
    filepath = output_dir / f"{video_id}{ext}"

    # 1. Skip if already marked successful in the provided JSON
    if video_id in completed_ids:
        video["download_success"] = True
        video["download_status"] = "skipped_from_json"
        print(f"[{video_id}] Already verified in JSON. Skipping.")
        return

    # 2. Skip if valid file already exists on disk matching API byte size
    if filepath.exists() and api_bytes and filepath.stat().st_size == api_bytes:
        video["download_success"] = True
        video["download_status"] = "verified_existing_file"
        print(f"[{video_id}] File already exists ({api_bytes:,} bytes). Skipping.")
        return

    if not download_url:
        video["download_success"] = False
        video["download_status"] = "no_download_link"
        print(f"[{video_id}] No downloadable link available.")
        return

    # 3. Stream download with automatic retries
    for attempt in range(1, max_retries + 1):
        try:
            with requests.get(download_url, stream=True, timeout=(15, 60)) as resp:
                resp.raise_for_status()

                # CDN Content-Length is the authoritative byte count of the served file
                cdn_header = resp.headers.get("content-length")
                cdn_bytes = int(cdn_header) if cdn_header and cdn_header.isdigit() else None
                expected_bytes = cdn_bytes if cdn_bytes is not None else api_bytes

                with open(filepath, "wb") as f, tqdm(
                    total=expected_bytes or 0,
                    unit="B",
                    unit_scale=True,
                    unit_divisor=1024,
                    desc=f"{video_id}{ext}" if attempt == 1 else f"{video_id}{ext} (retry {attempt})",
                    leave=True,
                ) as progress_bar:
                    for chunk in resp.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            f.write(chunk)
                            progress_bar.update(len(chunk))

            # 4. Verify downloaded file size against CDN Content-Length (or API size fallback)
            actual_bytes = filepath.stat().st_size

            if expected_bytes is not None and actual_bytes == expected_bytes:
                video["download_success"] = True
                video["size_mb"] = round(actual_bytes / (1024 * 1024), 2)
                if api_bytes and api_bytes != actual_bytes:
                    video["download_status"] = f"verified_cdn (api_size={api_bytes}, cdn_size={actual_bytes})"
                else:
                    video["download_status"] = "verified"
                return

            # Size mismatch -> remove incomplete file and retry
            msg = f"size_mismatch (expected {expected_bytes}, got {actual_bytes})"
            print(f"[{video_id}] Attempt {attempt}/{max_retries} failed: {msg}")
            if filepath.exists():
                filepath.unlink()
                video["download_status"] = msg
        except Exception as exc:
            print(f"[{video_id}] Attempt {attempt}/{max_retries} error: {exc}")
            if filepath.exists():
                filepath.unlink()
                video["download_status"] = f"error: {exc}"
            if attempt < max_retries:
                time.sleep(2 * attempt)
                video["download_success"] = False

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
    description="Download Vimeo videos by ID, verify file sizes, and save incremental JSON/CSV reports."
    )
    parser.add_argument(
    "-j", "--resume-json",
    help="Path to a previous vimeo-*.json export to skip videos where download_success is true.",
    default=None,
    )
    parser.add_argument(
    "-o", "--output-dir",
    help="Directory where downloaded video files will be saved (default: ./downloads).",
    default="downloads",
    )
    args = parser.parse_args()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    json_filename = f"vimeo-{timestamp}.json"
    csv_filename = f"vimeo-{timestamp}.csv"
    completed_ids = load_completed_ids(args.resume_json)
    videos = get_all_videos()
    save_json_atomic(videos, json_filename)
    print(f"\nLive progress JSON initialized: {json_filename}")
    print(f"Starting downloads into '{output_dir.resolve()}'...\n")
    for video in videos:
        download_and_verify(video, output_dir, completed_ids)
        save_json_atomic(videos, json_filename)
        save_csv_report(videos, csv_filename)
