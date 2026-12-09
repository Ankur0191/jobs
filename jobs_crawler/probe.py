"""Read-only Chrome probe. No Supabase or production configuration."""
import json
import os
import time
import re
from concurrent.futures import ThreadPoolExecutor
from playwright.sync_api import sync_playwright
from .adapters.routes import ROUTES, discover, route, detail_config
from .adapters.board import enrich, portal_config
from .daily import prepare


def check(key):
    started = time.monotonic()
    result = dict(source=key, url=route(key)[0].split("?")[0], passes=[])
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.getenv("CRAWL_CHANNEL"), headless=True)
        page = browser.new_page(locale="en-US")
        previous = {}
        try:
            for attempt in range(2):
                report = {}
                result["passes"].append(report)
                current = {}
                # Large sites use bounded samples. Treat absent totals as unverified.
                limit = {"bureau_veritas":2,"sgs":2,"mistrasgroup":4,"applus_na":3}.get(key, 50)
                try:
                    for raw in discover(page, key, report, limit):
                        row, fp = prepare(raw)
                        current[row["job_url"]] = fp
                        if not previous and len(current)==1:
                            result["example"] = [row["title"][:100], row["job_url"][:250]]
                            example = row
                except Exception as exc:
                    report["error"] = str(exc).splitlines()[0][:130]
                    if not page.is_closed():
                        report["diagnostics"] = page.evaluate(r"""()=>({
                          text:document.body.innerText.slice(0,200),
                          buttons:[...document.querySelectorAll('button,a[role=button]')].filter(a=>a.offsetWidth>0 && /reject|accept|decline|cookie|deny|more|necessary|next/i.test(a.innerText)).slice(0,10).map(a=>a.innerText.slice(0,45))
                        })""")
                if not report.get("complete") and not attempt and not page.is_closed():
                    report["nav"] = page.evaluate(r"""()=>({
                       frames:[...document.querySelectorAll('iframe')].map(x=>x.src.split('?')[0]).slice(0,5),
                       anchors:[...document.links].filter(a=>a.offsetWidth && a.innerText.trim().length>9).slice(0,6).map(a=>[a.innerText.slice(0,40),a.href.split('?')[0].slice(0,110),a.className.toString().slice(0,55)]),
                       tail:document.body.innerText.slice(-350),
                       buttons:[...document.querySelectorAll('button')].filter(x=>x.offsetWidth).map(x=>x.innerText.trim().slice(0,40)).filter(Boolean).slice(-10)
                    })""")
                report["unique"] = len(current)
                if attempt:
                    report["unchanged"] = sum(previous.get(k)==v for k,v in current.items())
                if not current or report.get("http") in (403,429):
                    break
                if not attempt:
                    detail = browser.new_page(locale="en-US")
                    try:
                        enrich(detail,example,detail_config(key, portal_config(result["url"],{})))
                        description = example["description_raw"]
                        if len(description) < 100:
                            raise ValueError("Sample too short")
                        result["detail_chars"] = len(description)
                        result["detail_evidence"] = sorted(set(re.findall(
                            r"\b(?:responsibilities|qualifications|experience|requirements|duties|description|training|skills|education)\b",
                            description.lower())))
                    except Exception as exc:
                        result["detail_error"] = str(exc).splitlines()[0][:80]
                        result["detail_selectors"] = detail.evaluate("""()=>[...document.querySelectorAll('article,main,section,div')].filter(x=>x.offsetWidth && x.innerText?.length>350 && !x.closest('[id*=Cybot]')).slice(-7).map(x=>[x.id,x.className.toString().slice(0,70)])""")
                    finally:
                        detail.close()
                previous = current
        finally:
            browser.close()
            result["seconds"] = round(time.monotonic()-started,1)
            print("RESULT",json.dumps(result,ensure_ascii=False),flush=True)


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=4) as pool:
        sites = os.getenv("PROBE_SITES", "").split() or ROUTES
        list(pool.map(check, sites))
