# YouTube Video Splitter

Splits any YouTube video into fixed-length clips (15s–custom) and lets you
download them individually or as a ZIP.

## 1. Install FFmpeg (required)

- **macOS:** `brew install ffmpeg`
- **Ubuntu/Debian:** `sudo apt install ffmpeg`
- **Windows:** download from https://ffmpeg.org/download.html and add the
  `bin` folder to your PATH.

Verify with:
```
ffmpeg -version
```

## 2. Create a virtual environment

```
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
```

## 3. Install Python dependencies

```
pip install -r requirements.txt
```

## 4. Run the app

Open a terminal or command prompt in the project folder and activate the virtual environment if needed.

On Windows:

```
venv\Scripts\activate
python app.py
```

On macOS/Linux:

```
source venv/bin/activate
python app.py
```

Then open **http://localhost:5000** in your browser.

## Notes

- The downloaded source video is deleted automatically once splitting is
  complete — only the clips remain on disk.
- Splitting uses `ffmpeg -c copy` (stream copy) for speed; if that fails for
  a given clip (e.g. keyframe alignment), it automatically falls back to a
  re-encode for that clip only.
- Only use this tool on videos you have the right to download and split
  (your own content, Creative Commons videos, or content whose license
  permits it). Respect YouTube's Terms of Service and copyright law.


& .\venv\bin\Activate.ps1      
$env:Path += ";C:\Users\Sakshi\Downloads\Tools\Tools\ffmpeg-8.1.2-essentials_build\bin"
python project\app.py