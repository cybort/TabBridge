"""Start an isolated Firefox profile for opt-in WebDriver BiDi input."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

def launch():
    candidates = [shutil.which("firefox"), "/Applications/Firefox.app/Contents/MacOS/firefox",
                  *[str(Path(os.environ.get(folder,"/"))/"Mozilla Firefox/firefox.exe")
                    for folder in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]]
    exe = sys.argv[1] if len(sys.argv)>1 else next((str(p) for p in candidates if p and Path(p).is_file()),None)
    if not exe:
        sys.exit("Usage: python start-firefox.py <absolute path to Firefox>")
    profile = Path.home()/".tabbridge"/"firefox-profile"
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    subprocess.run([exe,"-no-remote","-profile",str(profile),"--remote-debugging-port=9222"],check=True)

if __name__=="__main__":
    launch()
