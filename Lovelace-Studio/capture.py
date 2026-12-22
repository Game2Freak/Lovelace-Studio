"""Optional desktop helper; run locally, never on a public server.

Uses an ephemeral Playwright browser, normal interactive HA sign-in, and
read-only dashboard navigation. No login secret or browser storage is saved.
"""
import argparse
import json
import time
import re
from pathlib import Path
from urllib.parse import urlsplit, urljoin

PROFILES = {"iphone": {"width":390,"height":844}, "desktop":{"width":1920,"height":1080}}
PATH = re.compile(r"^/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+$")
SENSITIVE = re.compile(r"camera|security|people|person|map|location", re.I)
MASK_SELECTORS = (
    "ha-camera-stream", "hui-picture-entity-card", "hui-picture-glance-card",
    "hui-map-card", "ha-map", "advanced-camera-card", "frigate-card",
    "llmvision-card", "surveillance-card", "hui-person-entity-card",
)

def validated_url(raw):
    u = urlsplit(raw.strip())
    if u.scheme not in ("http","https") or not u.hostname or u.username or u.password:
        raise ValueError("Enter your normal Home Assistant HTTP(S) URL, without credentials.")
    if u.query or u.fragment or u.path not in ("", "/"):
        raise ValueError("Enter the base Home Assistant URL, without a dashboard path.")
    return u.scheme + "://" + u.netloc

def plan_pages(raw, include_sensitive=False):
    pages = []
    for row in raw.get("pages", [])[:100]:
        if not isinstance(row, dict) or not PATH.fullmatch(str(row.get("path",""))):
            continue
        title = str(row.get("title",row["path"]))
        if not include_sensitive and (row.get("sensitive") or SENSITIVE.search(title+" "+row["path"])):
            continue
        pages.append((row["path"],title))
    return pages

def same_origin(a,b):
    x,y = urlsplit(a), urlsplit(b)
    return (x.scheme,x.hostname,x.port)==(y.scheme,y.hostname,y.port)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan",type=Path,default=Path("capture-plan.json"))
    parser.add_argument("--output",type=Path,default=Path("lovelace-screenshots"))
    parser.add_argument("--include-sensitive",action="store_true",help="Include potentially private pages. Review before sharing.")
    args=parser.parse_args()
    try:
        from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
    except ImportError:
        raise SystemExit("Install Playwright first: python -m pip install playwright")
    pages = plan_pages(json.loads(args.plan.read_text()),args.include_sensitive)
    if not pages: raise SystemExit("No eligible dashboard views in the capture plan.")
    base = validated_url(input("Home Assistant base URL (e.g. http://homeassistant.local:8123): "))
    args.output.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=False, chromium_sandbox=True)
        context=browser.new_context(viewport=PROFILES["desktop"],color_scheme="dark")
        page=context.new_page()
        page.goto(base,wait_until="domcontentloaded")
        print("Sign into your Home Assistant in the browser window. Do not enter credentials in this terminal.")
        input("Once your dashboard is visible, press Enter here to start capture… ")
        if not same_origin(page.url,base):
            raise SystemExit("Login has not returned to the Home Assistant URL.")
        if page.locator("home-assistant").count()==0:
            raise SystemExit("Home Assistant dashboard not detected; sign in and rerun.")
        taken=0
        for profile, viewport in PROFILES.items():
            page.set_viewport_size(viewport)
            for index,(path,title) in enumerate(pages,1):
                print(f"{profile}: {title}")
                try:
                    page.goto(urljoin(base,path),wait_until="domcontentloaded",timeout=30000)
                    page.locator("home-assistant").wait_for(timeout=20000)
                    if not same_origin(page.url,base) or urlsplit(page.url).path.rstrip("/") != path.rstrip("/"):
                        print("  Skipped: unexpected navigation.");continue
                    # Wait briefly for asynchronous dashboard rendering, not for
                    # network-idle (camera and websocket requests may be continuous).
                    page.wait_for_timeout(2500)
                    name = re.sub(r"[^A-Za-z0-9_-]","-",title)[:60] or "view"
                    filename = args.output / f"{profile}-{index:02d}-{name}.jpg"
                    page.screenshot(path=str(filename), full_page=True, type="jpeg", quality=80,
                                    animations="disabled",mask=[page.locator(sel) for sel in MASK_SELECTORS],mask_color="#131a25",timeout=20000)
                    taken+=1
                except (PWTimeout, OSError) as exc:
                    print("  Skipped: dashboard did not render in time or file could not be saved.")
        context.close()
        browser.close()
    print(f"Saved {taken} images in {args.output.resolve()}. Review every screenshot before attaching it in Lovelace Studio.")
    print("Note: some Home Assistant layouts scroll inside custom containers; full-page capture may only show the viewport. Take manual subpage screenshots where needed.")

if __name__=="__main__":
    main()
