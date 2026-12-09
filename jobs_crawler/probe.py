"""Public listing discovery diagnostics. No credentials or database client."""
import asyncio
import json
import os
import re
from urllib.parse import urlsplit
from playwright.async_api import async_playwright
from .registry import SITES

INSPECT = r"""() => ({
 text: document.body.innerText.replace(/\s+/g,' ').slice(0,480),
 links: [...document.links].map(a=>[a.innerText.trim().slice(0,80),a.href,a.className.toString().slice(0,60)]).filter(a=>/car[eé]|job|opportun|vacan|position|opening|recruit|employment|search|next|stellen|offer|join us|talent|apply|ofertas/i.test(a.slice(0,2).join(' '))),
 frames:[...document.querySelectorAll('iframe')].map(f=>f.src).filter(s=>/job|car[eé]|recruit|hire|vacan/i.test(s)),
 controls:[...document.querySelectorAll('button,[role=button],a[rel=next]')].map(a=>[a.innerText.slice(0,40),a.getAttribute('aria-label'),a.className.toString().slice(0,60)]).filter(a=>/more|next|search|vacanc|jobs|weiter/i.test(a.join(' '))).slice(0,8)
})"""


from .adapters.routes import ROUTES, route
from .adapters.board import canonical
from .daily import prepare
from time import monotonic

EXTRACT = r"""links => links.map(a=>{
 const parent=a.closest('tr,article,li,.job-card,.job-list-item,.ais-Hits-item') || a.parentElement.parentElement;
 const heading=parent.querySelector('h1,h2,h3,h4,.job-title,[data-automation-id=jobTitle]');
 return {job_url:a.href,title:((/^(view job|apply|view details)$/i.test(a.innerText.trim()) ? heading?.innerText : a.innerText) || a.getAttribute('aria-label') || a.textContent).trim().split('\n')[0],
 location:parent.querySelector('.location,.jobLocation,[itemprop=addressLocality]')?.innerText};
})"""


async def inspect(browser, key, pool):
    async with pool:
        ctx = await browser.new_context(locale="en-US")
        page = await ctx.new_page()
        start = monotonic()
        url, selector, more = route(key)
        result = dict(source=key, url=url.split("?")[0], passes=[], next=0)
        try:
            for iteration in range(2):
                response = await page.goto(url, wait_until="domcontentloaded", timeout=26000)
                result["http"] = response.status
                if not response.ok:
                    break
                for cookie in ["#CybotCookiebotDialogBodyButtonDecline", "#onetrust-reject-all-handler", "button:text-is('Reject All')"]:
                    if await page.locator(cookie).first.is_visible():
                        await page.locator(cookie).first.click(timeout=3000)
                links = page.locator(selector)
                try:
                    await links.first.wait_for(state="attached",timeout=9500)
                except Exception:
                    pass
                await page.wait_for_timeout(1600)
                if iteration == 0:
                    data = await page.evaluate(INSPECT)
                    data["links"] = data["links"][:3]
                    data["extra"] = await page.evaluate(r"""()=>({
                      counts:document.body.innerText.split('\n').filter(t=>/\d.*(jobs|position|result|vacanc|opportunit|of \d)|(?:results|jobs|vacancies).*\d/i.test(t)).slice(-6).map(s=>s.slice(0,100)),
                      nav:[...document.querySelectorAll('a,button')].filter(a=>/next|mehr|more|last page|^2$/i.test(a.innerText.trim()+' '+(a.title||'')+' '+(a.getAttribute('aria-label')||'')) || a.innerText.trim()==='2').slice(-8).map(a=>[a.outerHTML.slice(0,190)]),
                      sample:[...document.links].filter(a=>a.innerText.trim().length>16).slice(-12).map(a=>[a.innerText.slice(0,38),a.href.slice(0,120),a.className.toString().slice(0,55)]).slice(0,6)
                    })""")
                    if await links.count():
                        data["sample"] = (await links.first.evaluate("a=>a.parentElement.parentElement.outerHTML.slice(0,650)"))
                    print("PROBE",key,json.dumps(data,ensure_ascii=False))
                raw = await links.evaluate_all(EXTRACT)
                current = {}
                for item in raw:
                    if item.get("title"):
                        row, fingerprint = prepare(item)
                        current[row["job_url"]] = fingerprint
                result["passes"].append(len(current))
                if not current:
                    return
                if iteration:
                    result["unchanged"] = sum(first.get(k)==v for k,v in current.items())
                    return
                first = current
                result["example"] = [raw[0]["title"][:85], next(iter(first))[:220]]
                if more:
                    control = page.locator(more).first
                    try:
                        if await control.is_visible() and await control.is_enabled():
                            await control.click(timeout=4500)
                        elif key in ("intertek","mistrasgroup"):
                            await links.last.scroll_into_view_if_needed()
                            await page.evaluate("scrollTo(0,document.body.scrollHeight)")
                        else:
                            continue
                        await page.wait_for_function("([s,old])=>[...document.querySelectorAll(s)].some(a=>!old.includes(a.href))",
                            arg=[selector,[r["job_url"] for r in raw]],timeout=8500)
                        await page.wait_for_timeout(850)
                        second = await links.evaluate_all(EXTRACT)
                        result["next"] = len({canonical(x["job_url"]) for x in second if x["title"]} - first.keys())
                    except Exception as exc:
                        result["nav_error"] = str(exc).splitlines()[0][:100]
        except Exception as exc:
            result["error"] = str(exc).splitlines()[0][:120]
        finally:
            result["seconds"] = round(monotonic()-start,1)
            print("RESULT",json.dumps(result,ensure_ascii=False))
            await ctx.close()


async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.getenv("CRAWL_CHANNEL"), headless=True)
        pool = asyncio.Semaphore(4)
        await asyncio.gather(*(inspect(browser, key, pool) for key in ROUTES))
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
