# Türkiye TV playlist for SS IPTV

Add [the GitHub Pages M3U](https://demirocak1.github.io/turkiye-tv-playlist/turkiye-tv.m3u) in **Settings → Content → External playlists**. If the Pages link is unavailable, the [raw GitHub M3U](https://raw.githubusercontent.com/Demirocak1/turkiye-tv-playlist/main/public/turkiye-tv.m3u) serves the same file. [SS IPTV import guide](https://ss-iptv.com/en/users/documents/how-to-upload-playlist)

The playlist uses UTF-8, HTTPS HLS and Turkish group names. Playback was tested from a Dutch internet connection with FFmpeg. Toshiba VIDAA playback remains unverified.

## Channel health

- [Latest scheduled report](https://demirocak1.github.io/turkiye-tv-playlist/) and [JSON](https://demirocak1.github.io/turkiye-tv-playlist/health.json)
- [Netherlands baseline](https://demirocak1.github.io/turkiye-tv-playlist/health-nl.html) and [JSON](https://demirocak1.github.io/turkiye-tv-playlist/health-nl.json)
- [GitHub Actions runs](https://github.com/Demirocak1/turkiye-tv-playlist/actions/workflows/maintain.yml)

Each candidate in [the channel catalogue](channels.json) has a public source reference. The supplied V3 file is used locally to prioritize exact, approved URLs. The report records whether each V3 URL remained in use. A V3 channel can also be retained using a different verified official link.

The validator retrieves the entry manifest, a compatible advertised rendition where applicable, and recent media segments. FFprobe verifies H.264 and AAC, and FFmpeg must decode video frames and AAC samples. The checks reject ended streams, encrypted HLS, expiring top-level URLs and HTTP responses that lack playable media. Some rights slates decode normally, so the catalogue also records known broadcaster restrictions. Public website and app-only channels remain listed in the health report even when there is no suitable direct stream. CNN Türk and Acunmedya channels are excluded.

TV4, TRT 2, Beyaz TV and Tivi6 have feature-film blocks. Cine1 offers films alongside its general programming and has shown intermittent stream startup in testing. Beyaz TV, TV4 and 360 TV prefer a validated 1080p stream when available. TRT 1 uses a direct 720p rendition, with the original adaptive V3 stream and a lower resolution available as fallbacks. [TV4 cinema](https://www.tv4.com.tr/yasam/turk-sinemasi--823) · [TRT 2 schedule](https://www.trt2.com.tr/yayin-akisi) · [Beyaz TV schedule](https://www.beyaztv.com.tr/yayin-akisi) · [Cine1](https://www.cine1.com.tr/)

NOW and Show TV offer official browser players with expiring playback URLs. The ATV website selects ATV Avrupa for Dutch viewers, and the official YouTube livestream tested from the Netherlands displayed ATV Avrupa branding. beIN SPORTS Haber offers free live coverage on YouTube. The premium beIN SPORTS match channels require a subscription in the Netherlands. Tivibu Spor and Yaay carry the Turkish 2. Lig and 3. Lig under the current TFF agreement. [NOW](https://www.nowtv.com.tr/canli-yayin) · [Show TV](https://www.showtv.com.tr/canli-yayin/) · [beIN SPORTS Haber](https://beinsports.com.tr/canli-yayin) · [Digiturk Play Netherlands](https://digiturk.de/en/play/niederlande) · [TFF rights announcement](https://www.tff.org/default.aspx?ftxtID=50398&pageID=285)

## Automatic maintenance

The workflow runs every six hours at minute 23 UTC and can also be started manually. It tests the curated official candidates, switches to a playable fallback that has passed a Netherlands check, and retains the last known working URL when fresh validation cannot confirm a replacement. It publishes only playlist and health files through free GitHub Pages on a standard public GitHub Actions runner. GitHub does not provide a Dutch egress guarantee for the scheduled job. The Netherlands baseline has its own timestamp, and the health report shows streams that the runner could not reconfirm. [GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages) · [GitHub Actions billing](https://docs.github.com/en/actions/concepts/billing-and-usage)

Local validation requires Python 3.10+ and FFmpeg/FFprobe on PATH. Use the Netherlands flag only on a verified Dutch internet connection.

~~~sh
python -m unittest discover -s tests -v
python -m iptv.maintain --netherlands
python -m iptv.maintain --netherlands --v3 /path/to/local-v3.m3u
~~~

Before adding another stream, confirm its provenance from the broadcaster or authorized distributor and record the evidence in the catalogue. GitHub Actions can test a new candidate immediately, but it becomes eligible for publication after it passes the Netherlands check.
