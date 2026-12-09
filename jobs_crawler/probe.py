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


async def inspect(browser, key, url, pool):
    async with pool:
        context = await browser.new_context(locale="en-US")
        page = await context.new_page()
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=24000)
            await page.wait_for_timeout(3500)
            data = await page.evaluate(INSPECT)
            links = data.pop("links")
            groups = {}
            for label, href, css in links:
                u = urlsplit(href)
                if u.scheme != "https":
                    continue
                path = re.sub(r"\d+", "#", u.path)
                group = (u.hostname, css, path.split("/")[1] if not css else "")
                groups.setdefault(group, []).append([label, href[:240], css])
            data["links"] = [[len(v), *v[0]] for v in sorted(groups.values(), key=len, reverse=True)[:16]]
            data["url"] = page.url[:250]
            data["status"] = response.status if response else None
            print("PROBE", key, json.dumps(data, ensure_ascii=False))
        except Exception as exc:
            print("PROBE", key, str(exc).splitlines()[0][:180])
        finally:
            await context.close()


async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.getenv("CRAWL_CHANNEL"), headless=True)
        pool = asyncio.Semaphore(4)
        await asyncio.gather(*(inspect(browser, key, cfg["start_url"], pool) for key, cfg in SITES.items()))
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
