#!/bin/python3

import argparse
import csv
import json
from pathlib import Path


def convert_videos_to_csv(json_path: Path, csv_path: Path) -> None:
    if not json_path.exists():
        raise FileNotFoundError(f"Input JSON file not found: {json_path}")

    with open(json_path, mode="r", encoding="utf-8") as jf:
        data = json.load(jf)

    if not data:
        print("JSON file is empty.")
        return

    if isinstance(data, dict):
        data = [data]

    # Collect existing keys
    headers = list(dict.fromkeys(key for item in data for key in item.keys()))

    # Insert 'vimeo_url' right after 'id'
    if "id" in headers:
        headers.insert(headers.index("id") + 1, "vimeo_url")
    else:
        headers.append("vimeo_url")

    # Insert 'youtube_url' right after 'youtube_id'
    if "youtube_id" in headers:
        headers.insert(headers.index("youtube_id") + 1, "youtube_url")
    else:
        headers.append("youtube_url")

    # Build full Vimeo and YouTube URLs for each record
    for item in data:
        vimeo_id = item.get("id")
        item["vimeo_url"] = f"https://vimeo.com/{vimeo_id}" if vimeo_id else ""

        yt_id = item.get("youtube_id")
        item["youtube_url"] = (
            f"https://youtube.com//watch?v={yt_id}" if yt_id else ""
        )

    # Ensure output parent directory exists
    csv_path.parent.mkdir(parents=True, exist_ok=True)

    with open(csv_path, mode="w", newline="", encoding="utf-8") as cf:
        writer = csv.DictWriter(cf, fieldnames=headers, restval="")
        writer.writeheader()
        writer.writerows(data)

    print(f"Successfully converted {len(data)} records to '{csv_path}'.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert a video metadata JSON file to CSV with Vimeo and YouTube URLs."
    )
    parser.add_argument(
        "-j",
        "--json",
        type=Path,
        default=Path("videos.json"),
        help="Path to the input JSON file (default: videos.json)",
    )
    parser.add_argument(
        "-c",
        "--csv",
        type=Path,
        default=Path("videos.csv"),
        help="Path to the output CSV file (default: videos.csv)",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    convert_videos_to_csv(args.json, args.csv)
