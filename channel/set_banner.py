#!/usr/bin/env python3
"""Set a channel's banner image (the picture across the top of the channel page).

    uv run python -m channel.set_banner IMAGE --channel-id UC...            # dry run
    uv run python -m channel.set_banner IMAGE --channel-id UC... --apply

Three API calls: ``channelBanners.insert`` uploads the image and returns a
URL; ``channels.list`` reads the channel's current ``brandingSettings``; and
``channels.update`` writes them back with only ``image.bannerExternalUrl``
changed.  ``channels.update`` replaces the whole ``brandingSettings`` part, so
the channel's own settings (description, keywords, trailer, country, ...) are
re-sent exactly as read; nothing else about the channel is touched.

Safety: the token's channel must be ``--channel-id`` (the script refuses to
write to any other channel), the image must meet YouTube's banner rules
(16:9, at least 2048 x 1152, at most 6 MiB, JPEG or PNG), and without
``--apply`` nothing is written.  The before and after ``brandingSettings`` are
printed as JSON so a run can be kept as a record.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

from googleapiclient.http import MediaFileUpload

from auth.auth import get_service

MAX_BYTES = 6 * 1024 * 1024
MIN_W, MIN_H = 2048, 1152


def image_info(path: Path) -> tuple[str, int, int]:
    """(mime type, width, height) of a PNG or JPEG, read from its header."""

    data = path.read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        width, height = struct.unpack(">II", data[16:24])
        return "image/png", width, height
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                height, width = struct.unpack(">HH", data[i + 5 : i + 9])
                return "image/jpeg", width, height
            i += 2 + struct.unpack(">H", data[i + 2 : i + 4])[0]
    raise SystemExit(f"{path}: not a PNG or JPEG image")


def check_image(path: Path) -> str:
    size = path.stat().st_size
    mime, width, height = image_info(path)
    problems = []
    if size > MAX_BYTES:
        problems.append(f"{size} bytes is over YouTube's 6 MiB limit")
    if width < MIN_W or height < MIN_H:
        problems.append(f"{width}x{height} is under the {MIN_W}x{MIN_H} minimum")
    if width * 9 != height * 16:
        problems.append(f"{width}x{height} is not 16:9")
    if problems:
        raise SystemExit(f"{path}: " + "; ".join(problems))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    print(f"image: {path} {mime} {width}x{height} {size} bytes sha256 {digest}", file=sys.stderr)
    return mime


def read_channel(youtube) -> dict:
    response = youtube.channels().list(part="id,snippet,brandingSettings", mine=True).execute()
    items = response.get("items", [])
    if len(items) != 1:
        raise SystemExit(f"expected the token to own exactly one channel, found {len(items)}")
    return items[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("image", type=Path, help="banner image (PNG or JPEG, 16:9, >= 2048x1152)")
    parser.add_argument(
        "--channel-id", required=True, help="the channel the banner is for (UC...); must be the token's"
    )
    parser.add_argument("--apply", action="store_true", help="write the banner (default: dry run)")
    parser.add_argument("--client-secret", type=Path, default=None)
    parser.add_argument("--token", type=Path, default=None)
    args = parser.parse_args()

    mime = check_image(args.image)
    youtube = get_service(args.client_secret, args.token)

    channel = read_channel(youtube)
    if channel["id"] != args.channel_id:
        raise SystemExit(
            f"the token belongs to channel {channel['id']} ({channel['snippet']['title']}), "
            f"not {args.channel_id}; nothing written"
        )
    before = channel.get("brandingSettings", {})
    print(json.dumps({"channel": channel["id"], "title": channel["snippet"]["title"],
                      "before": before}, indent=2, ensure_ascii=False))
    if not args.apply:
        print("dry run: pass --apply to upload and set the banner", file=sys.stderr)
        return

    uploaded = youtube.channelBanners().insert(
        body={}, media_body=MediaFileUpload(str(args.image), mimetype=mime)
    ).execute()
    url = uploaded["url"]

    settings = {"channel": before.get("channel", {}), "image": {"bannerExternalUrl": url}}
    youtube.channels().update(
        part="brandingSettings", body={"id": channel["id"], "brandingSettings": settings}
    ).execute()

    after = read_channel(youtube).get("brandingSettings", {})
    changed = sorted(
        key for key in set(before.get("channel", {})) | set(after.get("channel", {}))
        if before.get("channel", {}).get(key) != after.get("channel", {}).get(key)
    )
    print(json.dumps({"channel": channel["id"], "uploaded_url": url, "after": after,
                      "channel_settings_changed": changed}, indent=2, ensure_ascii=False))
    if changed:
        raise SystemExit(f"channel settings changed unexpectedly: {changed}")


if __name__ == "__main__":
    main()
