import json
import re
import subprocess
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


MANIFEST_LIMIT = 1024 * 1024
PLAYER_PARAMETERS = {"app", "ce"}
ATTRIBUTES = re.compile(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)')
RIGHTS_MARKER = re.compile(r"geo[-_]?(?:blocked|restricted|block|restriction)|blackout", re.I)


class ProbeError(Exception):
    def __init__(self, status, detail, **metrics):
        super().__init__(detail)
        self.status = status
        self.metrics = metrics


def https_url(url):
    try:
        parts = urlsplit(url)
        return (
            parts.scheme == "https"
            and bool(parts.hostname)
            and parts.username is None
            and parts.password is None
            and parts.port in (None, 443)
            and not parts.fragment
            and not any(char.isspace() for char in url)
        )
    except ValueError:
        return False


def stable_url(url):
    if not https_url(url):
        return False
    parts = urlsplit(url)
    hls_path = parts.path.lower().endswith(".m3u8") or "/live/hls/" in parts.path.lower()
    return hls_path and all(
        name in PLAYER_PARAMETERS and re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
    )


class HttpsRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not https_url(newurl):
            raise ProbeError("unsafe-redirect", "Redirect was not a public HTTPS URL")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = build_opener(HttpsRedirect())


def fetch(url, limit, stage):
    if not https_url(url):
        raise ProbeError("invalid-url", f"{stage} URI is not HTTPS")
    if RIGHTS_MARKER.search(urlsplit(url).path):
        raise ProbeError("geo-restricted", f"{stage} points to a rights restriction")
    try:
        request = Request(url, headers={"User-Agent": "Turkiye-TV-Playlist/1.0"})
        with OPENER.open(request, timeout=7) as reply:
            if RIGHTS_MARKER.search(urlsplit(reply.url).path):
                raise ProbeError("geo-restricted", f"{stage} redirects to a rights restriction")
            return reply.read(limit), reply.url, reply.status
    except HTTPError as error:
        status = {
            401: "authentication-required",
            402: "payment-required",
            403: "access-denied",
            429: "rate-limited",
            451: "geo-restricted",
        }.get(error.code, "http-error")
        raise ProbeError(status, f"{stage} returned HTTP {error.code}", http=error.code) from error
    except (OSError, URLError) as error:
        raise ProbeError("network-error", f"{stage} could not be fetched ({type(error).__name__})") from error


def attributes(line):
    return {name: value.strip('"') for name, value in ATTRIBUTES.findall(line.partition(":")[2])}


def manifest(raw):
    if len(raw) > MANIFEST_LIMIT:
        raise ProbeError("invalid-manifest", "HLS manifest exceeds the size limit")
    try:
        lines = [line.strip() for line in raw.decode("utf-8-sig").splitlines() if line.strip()]
    except UnicodeError as error:
        raise ProbeError("invalid-manifest", "HLS manifest is not UTF-8") from error
    if not lines or lines[0] != "#EXTM3U":
        raise ProbeError("invalid-manifest", "Response is not an HLS manifest")
    variants, segments, audio = [], [], {}
    pending_variant = None
    pending_segment = False
    for line in lines[1:]:
        if line.startswith(("#EXT-X-KEY:", "#EXT-X-SESSION-KEY:")):
            if attributes(line).get("METHOD") != "NONE":
                raise ProbeError("encrypted-hls", "Encrypted HLS was not opened")
        if line == "#EXT-X-ENDLIST":
            raise ProbeError("not-live", "HLS media playlist is an ended broadcast or VOD")
        if line.startswith("#EXT-X-STREAM-INF:"):
            pending_variant = attributes(line)
        elif line.startswith("#EXT-X-MEDIA:"):
            track = attributes(line)
            if track.get("TYPE") == "AUDIO" and track.get("URI"):
                audio.setdefault(track.get("GROUP-ID"), []).append(track)
        elif line.startswith("#EXTINF:"):
            pending_segment = True
        elif not line.startswith("#"):
            if pending_variant is not None:
                variants.append((line, pending_variant))
                pending_variant = None
            elif pending_segment:
                segments.append(line)
                pending_segment = False
    if bool(variants) == bool(segments):
        raise ProbeError("invalid-manifest", "Expected HLS variants or complete live media segments")
    return variants, segments, audio


def rendition_score(variant):
    rendition = variant[1]
    resolution = rendition.get("RESOLUTION", "0x0").split("x")[-1]
    height = int(resolution) if resolution.isdecimal() else 0
    codecs = rendition.get("CODECS", "").lower()
    incompatible = bool(codecs) and not any(codec in codecs for codec in ("avc1", "avc3"))
    return incompatible or height > 1080, abs(height - 720)


def media_segment(base, segments):
    for segment in segments[-2:]:
        body, _, code = fetch(urljoin(base, segment), 4096, "media segment")
        if code not in (200, 206) or len(body) < 188:
            raise ProbeError("invalid-segment", "A media segment returned too few bytes", http=code)
        looks_like_error = body.lstrip().lower().startswith((b"<", b"{", b"#extm3u"))
        if looks_like_error:
            raise ProbeError("invalid-segment", "A media segment returned a document", http=code)
    return min(2, len(segments))


def inspect_hls(url):
    raw, final, code = fetch(url, MANIFEST_LIMIT + 1, "entry manifest")
    variants, segments, audio = manifest(raw)
    if segments:
        return url, {"manifest_http": code, "segments_checked": media_segment(final, segments)}
    failure = None
    for variant, tags in sorted(variants, key=rendition_score)[:3]:
        try:
            raw, media_url, media_code = fetch(urljoin(final, variant), MANIFEST_LIMIT + 1, "variant manifest")
            _, segments, _ = manifest(raw)
            if not segments:
                raise ProbeError("invalid-manifest", "Unsupported nested variant manifest")
            count = media_segment(media_url, segments)
            group = audio.get(tags.get("AUDIO"))
            if group:
                default = next((track for track in group if track.get("DEFAULT") == "YES"), group[0])
                raw, audio_url, _ = fetch(urljoin(final, default["URI"]), MANIFEST_LIMIT + 1, "audio manifest")
                _, audio_segments, _ = manifest(raw)
                if not audio_segments:
                    raise ProbeError("invalid-manifest", "Expected a media playlist for alternate audio")
                count += media_segment(audio_url, audio_segments)
            target = url if group else media_url
            return target, {"manifest_http": code, "variant_http": media_code, "segments_checked": count}
        except ProbeError as error:
            failure = error
            if error.status in {"geo-restricted", "encrypted-hls", "authentication-required", "payment-required"}:
                raise
    raise failure or ProbeError("invalid-manifest", "No usable HLS rendition")


FFMPEG_INPUT = [
    "-hide_banner", "-loglevel", "error", "-rw_timeout", "6500000",
    "-probesize", "2500000", "-analyzeduration", "3000000",
    "-protocol_whitelist", "https,tls,tcp", "-tls_verify", "1",
    "-live_start_index", "-1", "-fflags", "+genpts",
]


def ff(command, timeout, stage):
    try:
        result = subprocess.run(command, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as error:
        raise ProbeError(f"{stage}-timeout", f"{stage} exceeded {timeout} seconds") from error
    if result.returncode:
        raise ProbeError(f"{stage}-failed", f"{stage} exited with code {result.returncode}")
    return result


def choose_tracks(streams):
    videos = [
        stream for stream in streams
        if stream.get("codec_name") == "h264"
        and stream.get("pix_fmt") in ("yuv420p", "yuvj420p")
        and 0 < stream.get("height", 0) <= 1080
        and stream.get("width", 0) <= 1920
    ]
    audios = [
        stream for stream in streams
        if stream.get("codec_name") == "aac" and 0 < stream.get("channels", 0) <= 2
    ]
    if not videos or not audios:
        raise ProbeError("codec-incompatible", "No compatible H.264 (up to 1080p) and AAC mono/stereo pair")
    video = min(videos, key=lambda stream: abs(stream["height"] - 720))
    audio = min(audios, key=lambda stream: stream.get("profile") != "LC")
    return video, audio


def validate(url):
    metrics = {}
    try:
        target, hls_metrics = inspect_hls(url)
        metrics.update(hls_metrics)
        inspected = ff(["ffprobe", *FFMPEG_INPUT, "-show_streams", "-of", "json", target], 24, "ffprobe")
        video, audio = choose_tracks(json.loads(inspected.stdout).get("streams", []))
        metrics.update(
            video={key: video.get(key) for key in ("codec_name", "profile", "width", "height", "pix_fmt")},
            audio={key: audio.get(key) for key in ("codec_name", "profile", "channels", "sample_rate")},
        )
        played = ff([
            "ffmpeg", *FFMPEG_INPUT, "-loglevel", "info", "-nostdin",
            "-max_error_rate", "0.1", "-threads", "2", "-i", target,
            "-map", f"0:{video['index']}", "-map", f"0:{audio['index']}", "-t", "4",
            "-fps_mode", "passthrough", "-af", "ashowinfo", "-progress", "pipe:1", "-f", "null", "-",
        ], 28, "ffmpeg")
        progress = dict(line.split("=", 1) for line in played.stdout.decode().splitlines() if "=" in line)
        if int(progress.get("frame", "0")) < 20 or int(progress.get("out_time_us", "0")) < 3_000_000:
            raise ProbeError("ffmpeg-short-decode", "Decoded media did not reach the playback sample threshold")
        samples = sum(int(value) for value in re.findall(rb"nb_samples:(\d+)", played.stderr))
        if samples < 2 * int(audio.get("sample_rate") or 48000):
            raise ProbeError("ffmpeg-short-decode", "Decoded AAC did not reach two seconds of audio samples")
        return {
            "status": "validated", **metrics, "decoded_video_frames": int(progress["frame"]),
            "decoded_audio_samples": samples,
        }
    except ProbeError as error:
        metrics.update(error.metrics)
        return {"status": error.status, "detail": str(error), **metrics}
