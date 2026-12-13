"""Make docs/phone.png: what the human sees on a phone (noVNC view of the agent's browser). Dev helper, not shipped logic."""
import json, subprocess, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

here = Path(__file__).parent
st = json.loads(subprocess.run([sys.executable, str(here / "tapin.py"), "open", "https://github.com/login", "--no-tunnel"],
                               capture_output=True, text=True, check=True).stdout)
try:
    time.sleep(4)
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 520, "height": 1040}, device_scale_factor=2, is_mobile=True, has_touch=True)
        pg.goto(st["url"] + "&password=" + st["password"]); time.sleep(5)
        (here / "docs").mkdir(exist_ok=True); pg.screenshot(path=str(here / "docs/phone.png"))
        b.close()
    print("saved docs/phone.png")
finally:
    subprocess.run([sys.executable, str(here / "tapin.py"), "stop"], capture_output=True)
