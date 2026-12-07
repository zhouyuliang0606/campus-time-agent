import asyncio
from playwright.async_api import async_playwright

BASE = "file:///D:/CampusTime/docs/intro-diagrams/cover.html"
OUT_PDF = r"D:/CampusTime/docs/intro-diagrams/out/cover.pdf"
OUT_PNG = r"D:/CampusTime/docs/intro-diagrams/out/cover.png"


async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        ctx = await browser.new_context(viewport={"width": 794, "height": 1123}, device_scale_factor=2)
        page = await ctx.new_page()
        await page.goto(BASE, wait_until="networkidle")
        await page.wait_for_timeout(500)
        await page.screenshot(path=OUT_PNG)
        await page.pdf(path=OUT_PDF, width="210mm", height="297mm",
                       print_background=True, margin={"top": "0", "right": "0", "bottom": "0", "left": "0"})
        print("cover pdf/png written")
        await browser.close()


asyncio.run(main())
