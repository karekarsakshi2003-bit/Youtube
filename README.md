YouTube Video Splitter
Splits any YouTube video into fixed-length clips (15s–custom) and lets you download them individually or as a ZIP.

1. Install FFmpeg (required)
macOS: brew install ffmpeg
Ubuntu/Debian: sudo apt install ffmpeg
Windows: download from https://ffmpeg.org/download.html and add the bin folder to your PATH.
Verify with:

ffmpeg -version
2. Create a virtual environment
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
3. Install Python dependencies
pip install -r requirements.txt
4. Run the app
Open a terminal or command prompt in the project folder and activate the virtual environment if needed.

On Windows:

venv\Scripts\activate
python app.py
On macOS/Linux:

source venv/bin/activate
python app.py
Then open http://localhost:5000 in your browser.
