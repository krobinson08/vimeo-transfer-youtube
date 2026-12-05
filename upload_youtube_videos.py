#!/bin/python3

import argparse
import json
import os
import sys
import time
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www." + "googleapis.com" + "/auth/youtube.upload"]
CLIENT_SECRETS_FILE = "client_secrets.json"
TOKEN_FILE = "token.json"
CHUNK_SIZE = 5 * 1024 * 1024  # 5 MB chunks to enable live progress updates


def get_authenticated_service():
    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                CLIENT_SECRETS_FILE, SCOPES
            )
            creds = flow.run_local_server(port=0)
        with open(TOKEN_FILE, "w") as token:
            token.write(creds.to_json())

    return build("youtube", "v3", credentials=creds)


def save_json(json_path, data):
    """Safely writes updated metadata back to the JSON file."""
    temp_path = f"{json_path}.tmp"
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(temp_path, json_path)


def is_quota_or_limit_error(http_err):
    """Checks if an HttpError is caused by YouTube API quota or daily upload limits."""
    try:
        error_data = json.loads(http_err.content.decode("utf-8"))
        reasons = [
            err.get("reason")
            for err in error_data.get("error", {}).get("errors", [])
        ]
        return any(r in ("quotaExceeded", "uploadLimitExceeded") for r in reasons)
    except Exception:
        return "quotaExceeded" in str(http_err)


def format_eta(seconds):
    """Formats remaining seconds into MM:SS or HH:MM:SS."""
    if seconds is None or seconds < 0:
        return "--:--"
    seconds = int(seconds)
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def print_progress(uploaded_bytes, total_bytes, start_time):
    """Renders an in-place terminal progress bar with MB, speed, and ETA."""
    percent = (uploaded_bytes / total_bytes) * 100 if total_bytes > 0 else 100
    bar_length = 25
    filled = (
        int(bar_length * uploaded_bytes // total_bytes)
        if total_bytes > 0
        else bar_length
    )
    bar = "█" * filled + "░" * (bar_length - filled)

    uploaded_mb = uploaded_bytes / (1024 * 1024)
    total_mb = total_bytes / (1024 * 1024)

    elapsed = time.monotonic() - start_time
    if elapsed > 0 and uploaded_bytes > 0:
        speed_bps = uploaded_bytes / elapsed
        speed_mbps = speed_bps / (1024 * 1024)
        remaining_bytes = max(0, total_bytes - uploaded_bytes)
        eta_str = format_eta(remaining_bytes / speed_bps)
    else:
        speed_mbps = 0.0
        eta_str = "--:--"

    # Trailing spaces clear leftover characters if line length shrinks
    line = (
        f"\r  [{bar}] {percent:5.1f}% "
        f"({uploaded_mb:.1f}/{total_mb:.1f} MB) | "
        f"{speed_mbps:.2f} MB/s | ETA {eta_str}   "
    )
    sys.stdout.write(line)
    sys.stdout.flush()


def upload_video(youtube, file_path, title, description):
    body = {
        "snippet": {
            "title": title,
            "description": description,
            "categoryId": "22",
        },
        "status": {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": False,
        },
    }

    total_bytes = os.path.getsize(file_path)
    media = MediaFileUpload(file_path, chunksize=CHUNK_SIZE, resumable=True)
    request = youtube.videos().insert(
        part="snippet,status", body=body, media_body=media
    )

    print(f"Uploading '{title}' ({file_path})...")
    start_time = time.monotonic()
    print_progress(0, total_bytes, start_time)

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print_progress(status.resumable_progress, total_bytes, start_time)

    print_progress(total_bytes, total_bytes, start_time)
    print(f"\nUpload complete! YouTube Video ID: {response['id']}\n")
    return response["id"]


def main():
    parser = argparse.ArgumentParser(
        description="Upload videos to YouTube as private from a JSON manifest."
    )
    parser.add_argument(
        "-j",
        "--json",
        required=True,
        help="Path to the JSON file containing video metadata.",
    )
    parser.add_argument(
        "-d",
        "--dir",
        default=".",
        help="Directory containing the .mp4 files (defaults to current folder).",
    )
    args = parser.parse_args()

    if not os.path.exists(args.json):
        print(f"Error: JSON file '{args.json}' not found.")
        sys.exit(1)

    with open(args.json, "r", encoding="utf-8") as f:
        data = json.load(f)

    is_single_dict = isinstance(data, dict)
    videos = [data] if is_single_dict else data

    pending_count = sum(
        1 for v in videos if not v.get("youtube_id") and v.get("download_success", True)
    )
    print(f"Found {len(videos)} total entries ({pending_count} pending upload).\n")

    youtube = get_authenticated_service()

    for idx, video in enumerate(videos, start=1):
        video_id = str(video.get("id"))
        prefix = f"[{idx}/{len(videos)}]"

        if video.get("youtube_id"):
            print(f"{prefix} Skipping '{video_id}': Already uploaded (youtube_id={video['youtube_id']}).\n")
            continue

        if not video.get("download_success", True):
            print(f"{prefix} Skipping '{video_id}': download_success is false.\n")
            continue

        title = (video.get("name") or "Untitled Video")[:100]
        raw_description = (video.get("description") or "").strip()
        description = f"{raw_description}\n\n\n{video_id}" if raw_description else video_id

        file_name = f"{video_id}.mp4"
        file_path = os.path.join(args.dir, file_name)

        if not os.path.exists(file_path):
            print(f"{prefix} Skipping '{video_id}': File '{file_path}' not found.\n")
            continue

        try:
            print(f"{prefix} Starting upload:")
            yt_id = upload_video(youtube, file_path, title, description)
            video["youtube_id"] = yt_id
            save_json(args.json, data)
        except HttpError as e:
            if is_quota_or_limit_error(e):
                print("\n\n[STOPPED] YouTube API quota or daily upload limit reached.")
                print("Progress has been saved. Re-run this script tomorrow after your quota resets.")
                sys.exit(0)
            print(f"\nHTTP error uploading '{file_name}': {e}\n")
        except Exception as e:
            print(f"\nFailed to upload '{file_name}': {e}\n")

    print("All eligible videos processed!")


if __name__ == "__main__":
    main()
