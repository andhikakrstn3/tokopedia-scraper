# Tokopedia Product Scraper

Web scraper for extracting product listings from Tokopedia search results.

## Features

- Scrapes product details: name, price, original price, discount, rating, sold count, store name, location, URL
- **Handles pagination** via "Muat Lebih Banyak" (load more) button clicks
- **Error handling** with retry logic (3 retries) and random delays
- **Anti-detection** measures (Firefox engine, custom user agent, session warmup, random delays)
- Deduplication of products across loads
- CSV output

## Setup

```bash
# Create virtual environment (Python 3.12 recommended)
python3.12 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Install browser (first time only)
playwright install firefox
```

## Usage

```bash
source venv/bin/activate

# Default: scrape "Mesin Cuci", click load more 5 times
python scraper.py

# Custom keyword
python scraper.py --keyword "Laptop Gaming"

# Click load more 10 times (more products)
python scraper.py --loads 10

# Custom output file
python scraper.py --output mesin_cuci.csv

# Show browser window (useful for debugging/CAPTCHA)
python scraper.py --headless false

# Full example
python scraper.py --keyword "Mesin Cuci" --loads 5 --output mesin_cuci.csv --headless false
```

## Output

CSV file with columns:

| Column | Description |
|--------|-------------|
| name | Product name |
| price | Listed/sale price (e.g., "Rp1.500.000") |
| original_price | Original price before discount (if any) |
| discount | Discount percentage (e.g., "40%") |
| rating | Product rating (e.g., "4.9") |
| sold | Number of items sold (e.g., "100+ terjual") |
| store_name | Seller/store name |
| store_location | Store city/location |
| url | Direct product URL |

## How It Works

1. **Session warmup** - Visits Tokopedia homepage to establish cookies
2. **Initial load** - Navigates to search page, scrolls to trigger lazy loading (~80-100 products)
3. **Load more** - Clicks "Muat Lebih Banyak" button repeatedly to load additional products (~60-120 per click)
4. **Extraction** - Uses JavaScript evaluation to parse product data from the DOM
5. **Deduplication** - Removes duplicate products by name
6. **CSV export** - Saves all unique products to CSV

## Technical Notes

- Uses **Playwright with Firefox** for browser automation (better anti-detection than Chromium)
- Tokopedia uses hashed CSS class names, so extraction relies on text content patterns and DOM structure rather than class selectors
- Random delays (1-4s) between actions to mimic human behavior
- Session warmup via homepage visit helps avoid bot detection
- Products are extracted via `page.evaluate()` JavaScript for reliability

## Limitations

- Tokopedia may update their DOM structure, requiring extraction logic updates
- CAPTCHA may appear during aggressive scraping — use `--headless false` to solve manually
- "Muat Lebih Banyak" button may not always appear (depends on category/search results)
