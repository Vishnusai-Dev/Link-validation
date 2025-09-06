from __future__ import annotations
import asyncio, re, time, random
from typing import List, Tuple, Optional, Dict, Callable
import httpx
from bs4 import BeautifulSoup
from tenacity import retry, wait_exponential, stop_after_attempt
from urllib.parse import urljoin, urlencode

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
}

def centrepoint_url(q: str) -> str:
    return f"https://www.centrepointstores.com/ae/en/search?q={q}"

def bfl_url(q: str) -> str:
    return f"https://www.brandsforless.com/en-ae/search?q={q}"

def namshi_url(q: str) -> str:
    return f"https://www.namshi.com/uae-en/search/?q={q}"

def shein_url(q: str) -> str:
    return f"https://www.shein.com/pdsearch/{q}/"

RETAILERS: List[Tuple[str, Callable[[str], str]]] = [
    ("Centrepoint", centrepoint_url),
    ("BrandsForLess", bfl_url),
    ("Namshi", namshi_url),
    ("SHEIN", shein_url),
]

def extract_first_result(soup: BeautifulSoup) -> Tuple[Optional[str], Optional[str]]:
    candidates: List[Tuple[str, str]] = []
    for a in soup.select("a[href]"):
        href = a.get("href") or ""
        text = a.get_text(strip=True) or ""
        if not href:
            continue
        if re.search(r"/product|/p/|/prod|/detail|/pd|/item", href, re.I) or len(href) > 40:
            if not re.search(r"(search|account|wishlist|cart|login|signup)", href, re.I):
                candidates.append((text, href))

    if not candidates:
        grid_anchor = soup.select_one(".product a[href], .prd a[href], .grid a[href], .product-card a[href]")
        if grid_anchor:
            return (grid_anchor.get_text(strip=True), grid_anchor.get("href"))
    return (candidates[0] if candidates else (None, None))

def absolutize(base: str, href: str) -> str:
    if href.startswith("http"):
        return href
    return urljoin(base, href)

@retry(wait=wait_exponential(multiplier=1, min=1, max=8), stop=stop_after_attempt(2))
async def fetch(client: httpx.AsyncClient, url: str) -> Optional[str]:
    r = await client.get(url, headers=HEADERS, timeout=30.0, follow_redirects=True)
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code} for {url}")
    return r.text

async def search_on_site(client: httpx.AsyncClient, source: str, builder, q: str) -> Dict:
    url = builder(q)
    try:
        html = await fetch(client, url)
        if not html:
            return {"source": source, "found": False, "product_name": None, "product_url": None, "match_type": "no_html"}

        soup = BeautifulSoup(html, "html.parser")
        name, href = extract_first_result(soup)

        if href:
            link = absolutize(url, href)
            zero_texts = ["0 results", "no products found", "did not match", "no results for"]
            page_text = soup.get_text(" ", strip=True).lower()
            if any(z in page_text for z in zero_texts) and "shein" not in source.lower():
                if not re.search(r"/product|/p/|/detail|/pd|/item", link, re.I):
                    return {"source": source, "found": False, "product_name": None, "product_url": None, "match_type": "0-results"}
            return {"source": source, "found": True, "product_name": name or "", "product_url": link, "match_type": "site_search"}
        else:
            return {"source": source, "found": False, "product_name": None, "product_url": None, "match_type": "no_link"}
    except Exception as e:
        return {"source": source, "found": False, "product_name": None, "product_url": None, "match_type": f"error:{e}"}

async def google_fallback(client: httpx.AsyncClient, q: str, domain: str, api_key: str, cx: str) -> Optional[Tuple[str, str]]:
    params = {
        "key": api_key,
        "cx": cx,
        "q": f'site:{domain} "{q}"',
        "num": 3,
        "safe": "off"
    }
    url = f"https://www.googleapis.com/customsearch/v1?{urlencode(params)}"
    try:
        data = (await client.get(url, timeout=30)).json()
        items = data.get("items") or []
        for it in items:
            title = it.get("title")
            link = it.get("link")
            if link:
                return (title or "", link)
    except Exception:
        return None
    return None

async def process_code(client: httpx.AsyncClient, code: str, use_google: bool, api_key: str, cx: str) -> List[Dict]:
    out = []
    for source, builder in RETAILERS:
        res = await search_on_site(client, source, builder, code)
        if not res["found"] and use_google and api_key and cx:
            domain_map = {
                "Centrepoint": "centrepointstores.com",
                "BrandsForLess": "brandsforless.com",
                "Namshi": "namshi.com",
                "SHEIN": "shein.com",
            }
            fallback = await google_fallback(client, code, domain_map[source], api_key, cx)
            if fallback:
                name, link = fallback
                res = {"source": source, "found": True, "product_name": name, "product_url": link, "match_type": "google_site"}
        out.append({"id": code, **res})
        time.sleep(0.1)
    return out

async def run_scan(codes: list[str], concurrency: int = 6, pause_low: float = 0.2, pause_high: float = 0.6,
                   use_google: bool = False, api_key: str = "", cx: str = "") -> List[Dict]:
    results: List[Dict] = []
    sem = asyncio.Semaphore(concurrency)
    async with httpx.AsyncClient() as client:
        async def bounded(one_code: str):
            async with sem:
                rows = await process_code(client, one_code, use_google, api_key, cx)
                results.extend(rows)
        tasks = []
        for c in codes:
            tasks.append(asyncio.create_task(bounded(c)))
            import random
            time.sleep(random.uniform(pause_low, pause_high))
        await asyncio.gather(*tasks)
    return results
