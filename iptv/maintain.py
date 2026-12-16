import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html import escape
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import unicodedata

from .probe import https_url, stable_url, validate


ROOT = Path(__file__).resolve().parents[1]
SCHEDULED_ORIGIN = "GitHub-hosted runner (country unverified)"
NL_ORIGIN = "Netherlands (local connection)"


def key(name):
    letters = unicodedata.normalize("NFKD", name.casefold()).replace("ı", "i")
    return "".join(char for char in letters if char.isascii() and char.isalnum())


def load_catalog(path):
    channels = json.loads(path.read_text(encoding="utf-8"))
    ids, names = set(), set()
    urls = set()
    for channel in channels:
        identity = channel["id"]
        name = channel["name"]
        group = channel["group"]
        normalized = key(name)
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", identity) or identity in ids:
            raise ValueError(f"Invalid or duplicate channel ID {identity!r}")
        if normalized in names or not normalized or any(char in name + group for char in '\r\n"'):
            raise ValueError(f"Invalid or duplicate channel name {name!r}")
        if any(excluded in normalized for excluded in ("acunmedya", "cnnturk", "tv8")):
            raise ValueError(f"Excluded channel {name!r}")
        if not https_url(channel["official"]):
            raise ValueError(f"Expected an official HTTPS reference for {identity}")
        if "watch_url" in channel and not https_url(channel["watch_url"]):
            raise ValueError(f"Invalid official viewing link for {identity}")
        candidates = channel.get("candidates", [])
        if "preferred_url" in channel and not any(
            candidate["url"] == channel["preferred_url"] for candidate in candidates
        ):
            raise ValueError(f"The preferred stream must be an approved candidate for {identity}")
        ids.add(identity)
        names.add(normalized)
        for candidate in candidates:
            url = candidate["url"]
            if not stable_url(url) or url in urls or not https_url(candidate["evidence"]):
                raise ValueError(f"Invalid, duplicate or unproven stream candidate for {identity}")
            urls.add(url)
    return channels


def baseline_urls(path):
    urls = {}
    title = None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("#EXTINF:"):
            title = key(line.partition(",")[2])
        elif title and line and not line.startswith("#"):
            urls[title] = line.strip()
            title = None
    if not urls:
        raise ValueError("The V3 baseline did not contain any M3U entries")
    return urls


def preferred_baseline(channels, source):
    result = {}
    for channel in channels:
        for name in (channel["name"], *channel.get("aliases", [])):
            if key(name) in source:
                url = source[key(name)]
                approved = any(candidate["url"] == url for candidate in channel.get("candidates", []))
                result[channel["id"]] = {"status": "eligible", "url": url} if approved else {"status": "unverified"}
                break
    return result


def assess(channel, last, baseline, confirmed_nl, local_nl):
    candidates = channel.get("candidates", [])
    existing = last.get("url")
    preferred = channel.get("preferred_url")
    v3_url = baseline.get("url")
    programme_unverified = channel.get("programme_unverified", False)
    allowed = {candidate["url"] for candidate in candidates}
    confirmed_nl = set() if programme_unverified else set(confirmed_nl) & allowed
    ordered = sorted(candidates, key=lambda candidate: (
        candidate["url"] != preferred, candidate["url"] != existing, candidate["url"] != v3_url,
    ))
    probes, passed = [], []
    for candidate in ordered:
        result = validate(candidate["url"])
        if result["status"] == "ffmpeg-short-decode":
            result = {"initial_status": result["status"], **validate(candidate["url"])}
        probes.append({**candidate, **result})
        if result["status"] == "validated":
            passed.append(candidate["url"])
            if local_nl and not programme_unverified:
                confirmed_nl.add(candidate["url"])
        if result["status"] == "geo-restricted":
            break
    capable = next((url for url in passed if url in confirmed_nl), None)
    selection = capable or (existing if existing in confirmed_nl else None)
    status = "not-published"
    if capable:
        status = "validated"
    elif selection:
        status = "retained-last-known"
    elif passed:
        status = "awaiting-programme-check" if programme_unverified else "awaiting-netherlands-check"
    if v3_url:
        baseline_status = "exact-url-preserved" if selection == v3_url else "eligible-url-not-selected"
    elif baseline:
        baseline_status = "source-unverified-or-restricted"
    else:
        baseline_status = "outside-v3"
    return selection, sorted(confirmed_nl), {
        "id": channel["id"], "name": channel["name"], "group": channel["group"],
        "official": channel["official"], "notes": channel["notes"],
        **({"watch_url": channel["watch_url"]} if "watch_url" in channel else {}),
        "status": status, "published_url": selection, "baseline": baseline_status,
        "attempts": probes,
    }


def playlist(channels, selections):
    lines = ["#EXTM3U"]
    for channel in channels:
        identity = channel["id"]
        if identity in selections:
            name, group = channel["name"], channel["group"]
            lines.extend((
                f'#EXTINF:-1 tvg-id="{identity}" tvg-name="{name}" group-title="{group}",{name}',
                selections[identity]["url"],
            ))
    return "\n".join(lines) + "\n"


def atomic_write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="wb") as stream:
        stream.write(content.encode("utf-8"))
        temporary = Path(stream.name)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_json(path, data):
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def link(url, label):
    return f'<a href="{escape(url, quote=True)}">{escape(label)}</a>'


def render_report(report):
    rows = []
    for entry in report["channels"]:
        attempts = []
        for attempt in entry["attempts"]:
            video = attempt.get("video", {})
            audio = attempt.get("audio", {})
            summary = attempt.get("detail", "")
            if video and audio:
                summary += (
                    f" {video['height']}p {video['codec_name']}/{audio['codec_name']}, "
                    f"{attempt['segments_checked']} segments"
                )
            if attempt.get("initial_status") == "ffmpeg-short-decode":
                summary += " · Rechecked after a short initial playback sample"
            attempts.append(
                f'<li>{link(attempt["evidence"], "Source")} · '
                f'{escape(attempt["status"])} {escape(summary.strip())}</li>'
            )
        watch = f'<p>{link(entry["watch_url"], "Official browser or app")}</p>' if "watch_url" in entry else ""
        rows.append(
            f'<tr><th scope="row">{link(entry["official"], entry["name"])}</th>'
            f'<td>{escape(entry["status"])}</td><td>{escape(entry["notes"])}'
            f'{watch}<br>V3 · {escape(entry["baseline"])}<ul>{"".join(attempts)}</ul></td></tr>'
        )
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Türkiye TV playlist health</title>
<style>body{{font:1rem/1.5 system-ui,sans-serif;max-width:70rem;margin:2rem auto;padding:0 1rem}}
table{{border-collapse:collapse;width:100%}}td,th{{text-align:left;vertical-align:top;padding:.5rem;
border-bottom:1px solid #999}}ul{{margin:.3rem 0;padding-left:1.2rem}}</style>
<h1>Türkiye TV playlist health</h1>
<p>{escape(report["checked_at"])} · {escape(report["origin"])}</p>
<p>{report["published"]} published · {report["validated"]} passed this check ·
{report["retained"]} retained from an earlier successful check</p>
<p>{link("turkiye-tv.m3u", "SS IPTV playlist")} · {link("health-nl.html", "Netherlands baseline")} ·
{link(report["json_file"], "JSON report")}</p>
<p>Validation checks live HLS manifests, media segments and H.264/AAC decode in FFmpeg.
Toshiba VIDAA device playback has not been tested.</p>
<table><thead><tr><th>Channel</th><th>Status</th><th>Details</th></tr></thead>
<tbody>{"".join(rows)}</tbody></table></html>
"""


def run(root, local_nl, v3):
    channels = load_catalog(root / "channels.json")
    state_file = root / "state.json"
    public = root / "public"
    state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
    prior = state.get("selections", {})
    confirmed_nl = state.get("netherlands_verified", {})
    baseline = preferred_baseline(channels, baseline_urls(v3)) if v3 else state.get("baseline", {})
    actual_playlist = public / "turkiye-tv.m3u"
    if prior and not actual_playlist.is_file():
        raise ValueError("The published playlist corresponding to the saved state is missing")

    def examine(channel):
        identity = channel["id"]
        return assess(channel, prior.get(identity, {}), baseline.get(identity, {}),
                      confirmed_nl.get(identity, []), local_nl)

    with ThreadPoolExecutor(max_workers=8) as executor:
        evaluations = list(executor.map(examine, channels))
    selected, verified, results = {}, {}, []
    for channel, (selection, approved, result) in zip(channels, evaluations, strict=True):
        identity = channel["id"]
        if selection:
            selected[identity] = {"url": selection}
        if approved:
            verified[identity] = approved
        results.append(result)
    report = {
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "origin": NL_ORIGIN if local_nl else SCHEDULED_ORIGIN,
        "published": len(selected),
        "validated": sum(
            any(attempt["status"] == "validated" for attempt in result["attempts"]) for result in results
        ),
        "retained": sum(result["status"] == "retained-last-known" for result in results),
        "channels": results,
        "json_file": "health.json",
    }
    if selected:
        content = playlist(channels, selected)
        if not actual_playlist.exists() or actual_playlist.read_bytes() != content.encode("utf-8"):
            atomic_write(actual_playlist, content)
        write_json(state_file, {"selections": selected, "netherlands_verified": verified, "baseline": baseline})
    elif prior:
        raise ValueError("No previous selection remains authorized. Review the catalogue and state before publishing.")
    write_json(public / "health.json", report)
    atomic_write(public / "index.html", render_report(report))
    if local_nl:
        nl_report = {**report, "json_file": "health-nl.json"}
        write_json(public / "health-nl.json", nl_report)
        atomic_write(public / "health-nl.html", render_report(nl_report))
    print(f'{report["origin"]}: {report["published"]} published, {report["validated"]} passed, '
          f'{report["retained"]} retained')
    return 0 if selected else 1


def main():
    parser = argparse.ArgumentParser(description="Maintain the official Turkish live TV playlist")
    parser.add_argument("--v3", type=Path, help="Local V3 M3U to reconcile against the approved catalogue")
    parser.add_argument("--netherlands", action="store_true", help="Assert this run uses a verified Dutch internet connection")
    args = parser.parse_args()
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            parser.error(f"{tool} must be on PATH")
    return run(ROOT, args.netherlands, args.v3)


if __name__ == "__main__":
    raise SystemExit(main())
