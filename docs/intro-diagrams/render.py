import asyncio
import os
from playwright.async_api import async_playwright

BASE = "file:///D:/CampusTime/docs/intro-diagrams/index.html"
OUT = r"D:/CampusTime/docs/intro-diagrams/out"
IDS = ["overview", "pipeline", "agent", "flows", "guardrails", "collab"]


async def main():
    os.makedirs(OUT, exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        ctx = await browser.new_context(viewport={"width": 1400, "height": 1000}, device_scale_factor=2)
        page = await ctx.new_page()
        await page.goto(BASE, wait_until="networkidle")
        await page.wait_for_timeout(800)
        for name in IDS:
            el = page.locator(f"#{name}")
            path = os.path.join(OUT, name + ".png")
            await el.screenshot(path=path)
            box = await el.bounding_box()
            print(name, int(box["width"]), int(box["height"]), os.path.getsize(path) // 1024, "KB")
        await browser.close()


asyncio.run(main())
