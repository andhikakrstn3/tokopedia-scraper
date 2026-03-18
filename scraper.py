"""
Tokopedia Product Scraper - Kategori Mesin Cuci
================================================
Scrapes product listings from Tokopedia search results.
Extracts: product name, price, rating, sold count, store name, store location, and product URL.
Outputs results to CSV.

Usage:
    python scraper.py                          # Default: scrape "Mesin Cuci", 5 loads
    python scraper.py --keyword "Laptop"       # Custom keyword
    python scraper.py --loads 10               # Click "Muat Lebih Banyak" 10 times
    python scraper.py --output hasil.csv       # Custom output file
    python scraper.py --headless false         # Show browser (for debugging)
"""

import argparse
import csv
import logging
import random
import time
from dataclasses import dataclass, fields
from pathlib import Path
from urllib.parse import quote_plus

from playwright.sync_api import (
    Browser,
    Page,
    Playwright,
    TimeoutError as PlaywrightTimeout,
    sync_playwright,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

BASE_URL = "https://www.tokopedia.com"
SEARCH_URL = f"{BASE_URL}/search"
MAX_RETRIES = 3
SCROLL_PAUSE = 1.5


@dataclass
class Product:
    name: str
    price: str
    original_price: str
    discount: str
    rating: str
    sold: str
    store_name: str
    store_location: str
    url: str


# JavaScript to extract products from the DOM.
# Tokopedia uses hashed CSS class names, so we parse text content structurally.
EXTRACT_JS = """
() => {
    const products = [];
    const seen = new Set();

    const allLinks = document.querySelectorAll('a[href*="tokopedia.com/"], a[href^="/"]');

    for (const link of allLinks) {
        const href = link.getAttribute('href') || '';
        if (!href || seen.has(href)) continue;
        if (href.includes('/search') || href.includes('/discovery')
            || href.includes('/promo') || href === '/'
            || href.includes('/category') || href.includes('/p/')
            || href.includes('/help') || href.includes('/blog')) continue;

        const text = link.innerText || '';
        if (!text.includes('Rp')) continue;

        seen.add(href);

        const lines = text.split('\\n').map(l => l.trim()).filter(l => l);
        if (lines.length < 2) continue;

        let name = '';
        let price = '';
        let originalPrice = '';
        let discount = '';
        let rating = '';
        let sold = '';
        let storeName = '';
        let storeLocation = '';

        for (let i = 0; i < lines.length; i++) {
            const line = lines[i];
            if (!price && /^Rp[\\d.]/.test(line)) { price = line; continue; }
            if (price && !originalPrice && /^Rp[\\d.]/.test(line)) { originalPrice = line; continue; }
            if (/^\\d+%$/.test(line)) { discount = line; continue; }
            if (!rating && /^\\d\\.\\d$/.test(line)) { rating = line; continue; }
            if (!sold && line.toLowerCase().includes('terjual')) { sold = line; continue; }
        }

        // Name: first meaningful line before the price
        for (const line of lines) {
            if (/^Rp/.test(line) || /^\\d+%$/.test(line) || /^AD$/i.test(line)) break;
            if (line.length > 5) { name = line; break; }
        }

        // Store info: lines after rating/sold
        const ratingIdx = lines.findIndex(l => /^\\d\\.\\d$/.test(l));
        const soldIdx = lines.findIndex(l => l.toLowerCase().includes('terjual'));
        const afterIdx = Math.max(ratingIdx, soldIdx);
        if (afterIdx >= 0) {
            const remaining = lines.slice(afterIdx + 1).filter(l =>
                !l.includes('Rp') && !/^\\d+%$/.test(l) && !/^\\d\\.\\d$/.test(l)
                && !l.toLowerCase().includes('terjual')
                && !l.toLowerCase().includes('bonus')
                && !l.toLowerCase().includes('hemat')
                && l.length > 1
            );
            if (remaining.length >= 2) {
                storeName = remaining[0];
                storeLocation = remaining[1];
            } else if (remaining.length === 1) {
                storeName = remaining[0];
            }
        }

        if (name && price) {
            const fullUrl = href.startsWith('http') ? href : 'https://www.tokopedia.com' + href;
            products.push({
                name, price, originalPrice, discount,
                rating, sold, storeName, storeLocation,
                url: fullUrl
            });
        }
    }
    return products;
}
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Tokopedia Product Scraper")
    parser.add_argument(
        "--keyword", type=str, default="Mesin Cuci", help="Search keyword"
    )
    parser.add_argument(
        "--loads",
        type=int,
        default=5,
        help='How many times to click "Muat Lebih Banyak" (load more)',
    )
    parser.add_argument(
        "--output", type=str, default="products.csv", help="Output CSV filename"
    )
    parser.add_argument(
        "--headless",
        type=str,
        default="true",
        choices=["true", "false"],
        help="Run browser in headless mode",
    )
    return parser.parse_args()


def random_delay(min_s: float = 1.0, max_s: float = 3.0) -> None:
    time.sleep(random.uniform(min_s, max_s))


def scroll_to_bottom(page: Page) -> None:
    """Incrementally scroll to trigger lazy-loaded content."""
    prev_height = 0
    for _ in range(30):
        page.evaluate("window.scrollBy(0, 800)")
        time.sleep(SCROLL_PAUSE)
        curr_height = page.evaluate("document.body.scrollHeight")
        if curr_height == prev_height:
            break
        prev_height = curr_height


def extract_products(page: Page) -> list[Product]:
    """Extract product data using JavaScript evaluation."""
    raw = page.evaluate(EXTRACT_JS)
    return [
        Product(
            name=item.get("name", ""),
            price=item.get("price", ""),
            original_price=item.get("originalPrice", ""),
            discount=item.get("discount", ""),
            rating=item.get("rating", ""),
            sold=item.get("sold", ""),
            store_name=item.get("storeName", ""),
            store_location=item.get("storeLocation", ""),
            url=item.get("url", ""),
        )
        for item in raw
    ]


def click_load_more(page: Page) -> bool:
    """Click the 'Muat Lebih Banyak' button to load more products.

    Returns True if the button was found and clicked, False otherwise.
    """
    try:
        # Scroll to the bottom first to make the button visible
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        random_delay(1.0, 2.0)

        # Find the "Muat Lebih Banyak" button by text content
        btn = page.get_by_text("Muat Lebih Banyak", exact=True)
        if btn.is_visible(timeout=5000):
            btn.scroll_into_view_if_needed()
            random_delay(0.5, 1.0)
            btn.click()
            # Wait for new content to load
            page.wait_for_load_state("networkidle", timeout=30000)
            random_delay(2.0, 3.0)
            # Scroll down to trigger lazy loading of new products
            scroll_to_bottom(page)
            return True
    except PlaywrightTimeout:
        log.warning('"Muat Lebih Banyak" button not found or timed out')
    except Exception as e:
        log.warning(f"Failed to click load more: {e}")
    return False


def scrape_all(page: Page, keyword: str, load_more_clicks: int) -> list[Product]:
    """Scrape products by loading initial page then clicking 'Muat Lebih Banyak'.

    Tokopedia uses a "load more" button instead of traditional pagination.
    Each click loads ~60-80 more products onto the same page.
    """
    encoded_kw = quote_plus(keyword)
    url = f"{SEARCH_URL}?q={encoded_kw}"

    # Load initial search page with retries
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            log.info(f"Loading search page (attempt {attempt}): {url}")
            page.goto(url, wait_until="networkidle", timeout=60000)
            random_delay(2.0, 3.0)
            scroll_to_bottom(page)
            random_delay(1.0, 2.0)
            break
        except PlaywrightTimeout:
            log.warning(f"Timeout on attempt {attempt}")
            if attempt < MAX_RETRIES:
                time.sleep(attempt * 3)
        except Exception as e:
            log.warning(f"Error on attempt {attempt}: {e}")
            if attempt < MAX_RETRIES:
                time.sleep(attempt * 3)
    else:
        log.error("Failed to load search page after all retries")
        return []

    # Extract initial products
    products = extract_products(page)
    log.info(f"Initial load: {len(products)} products")

    # Click "Muat Lebih Banyak" to load more products
    for click_num in range(1, load_more_clicks + 1):
        prev_count = len(extract_products(page))
        log.info(f'Clicking "Muat Lebih Banyak" ({click_num}/{load_more_clicks})...')

        if not click_load_more(page):
            log.info("No more products to load (button not available)")
            break

        curr_count = len(extract_products(page))
        new_products = curr_count - prev_count
        log.info(f"Loaded {new_products} new products (total on page: {curr_count})")

        if new_products == 0:
            log.info("No new products loaded, stopping")
            break

    # Final extraction of all products on page
    all_raw = extract_products(page)

    # Deduplicate by product name
    seen: set[str] = set()
    unique: list[Product] = []
    for p in all_raw:
        if p.name not in seen:
            seen.add(p.name)
            unique.append(p)

    log.info(f"Total extracted: {len(all_raw)}, unique: {len(unique)}")
    return unique


def save_to_csv(products: list[Product], filepath: str) -> None:
    """Save products to CSV file."""
    if not products:
        log.warning("No products to save")
        return

    fieldnames = [f.name for f in fields(Product)]
    path = Path(filepath)

    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for p in products:
            writer.writerow(
                {
                    "name": p.name,
                    "price": p.price,
                    "original_price": p.original_price,
                    "discount": p.discount,
                    "rating": p.rating,
                    "sold": p.sold,
                    "store_name": p.store_name,
                    "store_location": p.store_location,
                    "url": p.url,
                }
            )

    log.info(f"Saved {len(products)} products to {path.resolve()}")


def create_browser(pw: Playwright, headless: bool) -> Browser:
    """Launch browser with anti-detection settings."""
    return pw.firefox.launch(headless=headless)


def create_page(browser: Browser) -> Page:
    """Create a new page with realistic browser context."""
    context = browser.new_context(
        viewport={"width": 1366, "height": 768},
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:134.0) "
            "Gecko/20100101 Firefox/134.0"
        ),
        locale="id-ID",
        timezone_id="Asia/Jakarta",
    )
    return context.new_page()


def warmup_session(page: Page) -> None:
    """Visit homepage first to establish cookies and session."""
    try:
        log.info("Warming up session via homepage...")
        page.goto(BASE_URL, wait_until="domcontentloaded", timeout=30000)
        random_delay(2.0, 4.0)
    except Exception as e:
        log.warning(f"Homepage warmup failed: {e}")


def main() -> None:
    args = parse_args()
    keyword = args.keyword
    load_more_clicks = args.loads
    output_file = args.output
    headless = args.headless == "true"

    log.info(f"Scraping Tokopedia for '{keyword}' (load more: {load_more_clicks}x)")
    log.info(f"Headless: {headless} | Output: {output_file}")

    with sync_playwright() as pw:
        browser = create_browser(pw, headless)
        page = create_page(browser)

        try:
            warmup_session(page)
            products = scrape_all(page, keyword, load_more_clicks)
        finally:
            browser.close()

    save_to_csv(products, output_file)
    log.info(f"Done! Total: {len(products)} unique products")


if __name__ == "__main__":
    main()
