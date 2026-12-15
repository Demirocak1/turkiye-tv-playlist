# Türkiye TV playlist for SS IPTV

Add [the GitHub Pages M3U](https://demirocak1.github.io/turkiye-tv-playlist/turkiye-tv.m3u) in **Settings → Content → External playlists**. If the Pages link is unavailable, the [raw GitHub M3U](https://raw.githubusercontent.com/Demirocak1/turkiye-tv-playlist/main/public/turkiye-tv.m3u) serves the same file. [SS IPTV import guide](https://ss-iptv.com/en/users/documents/how-to-upload-playlist)

The playlist uses UTF-8, HTTPS HLS and Turkish group names. Playback was tested from a Dutch internet connection with FFmpeg. Toshiba VIDAA playback remains unverified.

## Channel health

- [Latest scheduled report](https://demirocak1.github.io/turkiye-tv-playlist/) and [JSON](https://demirocak1.github.io/turkiye-tv-playlist/health.json)
- [Netherlands baseline](https://demirocak1.github.io/turkiye-tv-playlist/health-nl.html) and [JSON](https://demirocak1.github.io/turkiye-tv-playlist/health-nl.json)
- [GitHub Actions runs](https://github.com/Demirocak1/turkiye-tv-playlist/actions/workflows/maintain.yml)

Each candidate in [the channel catalogue](channels.json) has a public source reference. The supplied V3 file is used locally to prioritize exact, approved URLs. The report records whether each V3 URL remained in use. A V3 channel can also be retained using a different verified official link.

The validator retrieves the entry manifest, a compatible advertised rendition where applicable, and recent media segments. FFprobe verifies H.264 and AAC, and FFmpeg must decode video frames and AAC samples. The checks reject ended streams, encrypted HLS, expiring top-level URLs and HTTP responses that lack playable media. Some rights slates decode normally, so the catalogue also records known broadcaster restrictions. Public website and app-only channels remain listed in the health report even when there is no suitable direct stream. CNN Türk and Acunmedya channels are excluded.

Bi Kanal covers selected Turkish lower-league football and entertainment. TV4 has dedicated film blocks. Sıfır TV and the TFF offer selected events through their official platform accounts. beIN Sports Haber directs viewers to its official YouTube stream, and Tivibu offers selected matches through Tivibu GO. Availability can vary from match to match. [Bi Kanal](https://www.bikanal.com/hakkimizda) · [TV4 cinema](https://www.tv4.com.tr/yasam/turk-sinemasi--823) · [Sıfır TV](https://www.altinordu.org.tr/haber/5371/ELAZIGSPOR-MACIMIZ-SIFIR-TV-YOUTUBEDE) · [beIN](https://beinsports.com.tr/haber/bein-sportsun-dijital-evreni-genisliyor) · [Tivibu](https://www.tivibu.com.tr/tff-ikinci-lig)

## Automatic maintenance

The workflow runs every six hours at minute 23 UTC and can also be started manually. It tests the curated official candidates, switches to a playable fallback that has passed a Netherlands check, and retains the last known working URL when fresh validation cannot confirm a replacement. It publishes only playlist and health files through free GitHub Pages on a standard public GitHub Actions runner. GitHub does not provide a Dutch egress guarantee for the scheduled job. The Netherlands baseline has its own timestamp, and the health report shows streams that the runner could not reconfirm. [GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages) · [GitHub Actions billing](https://docs.github.com/en/actions/concepts/billing-and-usage)

Local validation requires Python 3.10+ and FFmpeg/FFprobe on PATH. Use the Netherlands flag only on a verified Dutch internet connection.

~~~sh
python -m unittest discover -s tests -v
python -m iptv.maintain --netherlands
python -m iptv.maintain --netherlands --v3 /path/to/local-v3.m3u
~~~

Before adding another stream, confirm its provenance from the broadcaster or authorized distributor and record the evidence in the catalogue. GitHub Actions can test a new candidate immediately, but it becomes eligible for publication after it passes the Netherlands check.
