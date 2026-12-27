# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Measures each preview's height at desktop and phone width and takes one picture of each, all pages at once."""

import asyncio
import json
import sys
from pathlib import Path

from playwright.async_api import async_playwright

OUT = Path(sys.argv[1])
SHOTS = OUT / "shots"
SHOTS.mkdir(exist_ok=True)


async def one(browser, file):
    page = await browser.new_page(viewport={"width": 1280, "height": 400})
    await page.goto(file.as_uri(), wait_until="networkidle")
    await page.evaluate("document.fonts.ready")
    height = await page.evaluate("document.documentElement.scrollHeight")
    fonts = await page.evaluate(
        "[...document.fonts].filter(f => f.status === 'loaded').length"
    )
    await page.set_viewport_size({"width": 1280, "height": max(height, 640)})
    await page.screenshot(path=SHOTS / f"{file.stem}.png")
    await page.set_viewport_size({"width": 390, "height": 844})
    wide = await page.evaluate("document.documentElement.scrollWidth")
    await page.close()
    return file.stem, height, wide, fonts


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        results = await asyncio.gather(
            *(one(browser, f) for f in sorted((OUT / "preview").glob("*.html")))
        )
        await browser.close()
    for name, height, wide, fonts in results:
        print(
            f"{name:14} height {height:5}  phone width {wide} {'OVERFLOWS' if wide > 390 else 'ok'}  fonts {fonts}"
        )
    (OUT / "heights.json").write_text(json.dumps({r[0]: r[1] for r in results}))


asyncio.run(main())
