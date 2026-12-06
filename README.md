# AV Tools - Audio and Video

Download video or audio from almost any site, saved with its original title. Convert and trim your own files. A glass interface on GitHub Pages, with a small helper on your device doing the work, so links and files never leave it.

## How it works

- **Web app** (`web/`) is the interface, hosted on GitHub Pages.
- **Helper** (`helper/`) is a small program (yt-dlp + ffmpeg) that listens on `127.0.0.1` only. The page talks to it directly from your browser. It is paired with your browser by a private token and accepts requests only from your own Pages address.

## Features

- Video (MP4, MKV, WEBM) up to 4K, or audio only (MP3, M4A, OPUS, AAC, FLAC, WAV)
- Files named exactly as the title on the site, cover art and tags embedded
- Playlists and many links at once, with parallel downloads and retry
- Works from almost any link: yt-dlp first, then other YouTube clients, then the video or audio files found inside the page itself (direct files, HLS streams, og:video tags)
- Speed limit, subtitles, sign-in through your browser's cookies
- Convert and trim local files, make GIFs, extract audio
- Queue, searchable history, clipboard link detection
- Interactive depth: a 3D stage that follows your pointer, tilting glass cards, extruded type, a magnifying dock. Respects reduced motion
- Settings > Check for updates tells you when a newer yt-dlp exists

## Set it up (once)

1. Create a GitHub repository and push this folder to `main`.
2. In the repository open **Settings > Pages** and set **Source** to **GitHub Actions**.
3. Open the **Actions** tab. The `Build AV Tools` workflow runs on its own. When it finishes, your app is at `https://<you>.github.io/<repo>/` and the helper downloads are in **Releases**.

Every push to `main` rebuilds everything. A weekly run rebuilds with the newest yt-dlp so downloads keep working when sites change.

## Use it

1. Open your Pages address. It shows download links for the helper.
2. Run the helper. On first run it opens AV Tools already paired.
3. Paste a link, choose video or audio, press Download.

Files go to `Downloads/AV Tools` (`Video`, `Audio`, `Converted`). Change this in Settings.

## Notes

- Use Chrome, Edge, Brave or Firefox. Safari blocks pages from talking to a local helper. If Chrome asks to allow access to devices on your network, choose Allow.
- Windows may show SmartScreen for an unsigned app: **More info > Run anyway**. On macOS, right-click the helper and choose **Open** the first time.
- Download only what you have the right to save.

## Run from source

```bash
pip install -r helper/requirements.txt
AVTOOLS_UI_URL=http://localhost:8000/ python helper/avtools_helper.py
python -m http.server 8000 --directory web
```
