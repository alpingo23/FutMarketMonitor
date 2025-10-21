import re
import time
import random
import logging
from typing import Optional, Dict, Any
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse

try:
    import cloudscraper
    HAS_CLOUDSCRAPER = True
except ImportError:
    import requests
    HAS_CLOUDSCRAPER = False

from bs4 import BeautifulSoup

# --- Minimal logging setup (silent by default) ---
logger = logging.getLogger("futbin_market")
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    logger.addHandler(_h)
logger.setLevel(logging.WARNING)  # default: no output

def set_logging(level: str = "warning"):
    """Call set_logging('info' or 'debug') to see minimal logs."""
    level = level.lower()
    levels = {"critical": logging.CRITICAL, "error": logging.ERROR,
              "warning": logging.WARNING, "info": logging.INFO, "debug": logging.DEBUG}
    logger.setLevel(levels.get(level, logging.WARNING))

class WebSession:
    """Web session manager with rate limiting"""

    def __init__(self, user_agent: str = None, delay_range: tuple = (0.3, 0.9)):
        self.delay_range = delay_range

        if HAS_CLOUDSCRAPER:
            self.session = cloudscraper.create_scraper()
        else:
            self.session = requests.Session()

        # Headers
        default_ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/120.0.0.0 Safari/537.36")
        self.session.headers.update({
            'User-Agent': user_agent or default_ua,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1',
        })

        # Futbin specific - ensure PC platform
        for d in (".futbin.com", "www.futbin.com", "futbin.com"):
            self.session.cookies.set("platform", "pc", domain=d, path="/")

        self._last_request_time = 0.0

    def force_platform_pc(self, url: str) -> str:
        """Force URL to use PC platform"""
        try:
            parsed = urlparse(url)
            query_dict = dict(parse_qsl(parsed.query))
            query_dict["platform"] = "pc"
            new_query = urlencode(query_dict)
            return urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, new_query, parsed.fragment))
        except Exception:
            return url

    def fetch_url(self, url: str, retries: int = 3) -> str:
        """Fetch URL with retries and rate limiting"""
        url = self.force_platform_pc(url)

        last_exception = None
        backoff = 1.0

        for attempt in range(1, retries + 1):
            try:
                # Rate limiting
                elapsed = time.time() - self._last_request_time
                min_delay = self.delay_range[0]
                if elapsed < min_delay:
                    time.sleep(min_delay - elapsed)

                response = self.session.get(url, timeout=30)

                if response.status_code == 429:
                    raise requests.RequestException("Rate limited (429)")

                response.raise_for_status()

                # Random delay and mark last request
                time.sleep(random.uniform(*self.delay_range))
                self._last_request_time = time.time()

                logger.debug("GET %s (attempt %d): %s", url, attempt, response.status_code)
                return response.text

            except Exception as e:
                last_exception = e
                logger.debug("GET %s failed (attempt %d): %s", url, attempt, e)
                if attempt < retries:
                    time.sleep(backoff)
                    backoff *= 2

        raise last_exception

    def update_config(self, delay_range: tuple = None):
        """Update session configuration"""
        if delay_range:
            self.delay_range = delay_range

# Regex patterns
COIN_PATTERN = re.compile(r"[\d\.,]+[KM]?", re.IGNORECASE)

def parse_coins(text: str) -> int:
    """Parse coin value from text"""
    if not text:
        return 0

    text = text.upper().replace(",", "").strip()

    try:
        if text.endswith("K"):
            return int(float(text[:-1]) * 1000)
        elif text.endswith("M"):
            return int(float(text[:-1]) * 1_000_000)
        else:
            return int(float(text))
    except (ValueError, TypeError):
        return 0

def parse_player_name_from_url(url: str) -> str:
    """Extract player name from URL"""
    try:
        path_parts = urlparse(url).path.strip("/").split("/")
        player_idx = path_parts.index("player")
        player_slug = path_parts[player_idx + 2]
        player_name = player_slug.replace("-", " ")
        return " ".join(word.capitalize() for word in player_name.split())
    except (ValueError, IndexError):
        return "Unknown Player"

def parse_market_page(html: str, url: str) -> Optional[Dict[str, Any]]:
    """Parse futbin market page HTML (minimal logging)"""
    try:
        soup = BeautifulSoup(html, "html.parser")
        player_name = parse_player_name_from_url(url)

        # Inline lowest price (PC-first selectors)
        inline_selectors = [
            ".platform-pc-only div.price.inline-with-icon.lowest-price-1",
            ".platform-pc div.price.inline-with-icon.lowest-price-1",
            "div.price.inline-with-icon.lowest-price-1",
            "[data-platform='pc'] div.price.inline-with-icon.lowest-price-1"
        ]
        inline_lowest = 0
        for selector in inline_selectors:
            el = soup.select_one(selector)
            if el:
                match = COIN_PATTERN.search(el.get_text(" ", strip=True))
                if match:
                    inline_lowest = parse_coins(match.group(0))
                    break

        # Other prices
        wrapper_selectors = [
            ".platform-pc-only div.lowest-prices-wrapper div.lowest-price",
            ".platform-pc div.lowest-prices-wrapper div.lowest-price",
            "div.lowest-prices-wrapper div.lowest-price",
            "[data-platform='pc'] div.lowest-prices-wrapper div.lowest-price"
        ]
        other_prices = []
        for selector in wrapper_selectors:
            els = soup.select(selector)
            if els:
                for el in els:
                    match = COIN_PATTERN.search(el.get_text(" ", strip=True))
                    if match:
                        other_prices.append(parse_coins(match.group(0)))
                break

        # Recent sales (PC-first)
        sales_selectors = [
            ".platform-pc-only div.market-grid-latest-sale div.market-grid-latest-sales-row",
            ".platform-pc div.market-grid-latest-sale div.market-grid-latest-sales-row",
            "div.market-grid-latest-sale div.market-grid-latest-sales-row",
            "[data-platform='pc'] div.market-grid-latest-sale div.market-grid-latest-sales-row"
        ]
        sales_prices = []
        for selector in sales_selectors:
            rows = soup.select(selector)
            if rows:
                for row in rows:
                    el = row.select_one(".market-grid-sales-info")
                    if el:
                        match = COIN_PATTERN.search(el.get_text(" ", strip=True))
                        if match:
                            sales_prices.append(parse_coins(match.group(0)))
                break

        # Sales stats
        sales_min = min(sales_prices) if sales_prices else 0
        sales_max = max(sales_prices) if sales_prices else 0
        sales_avg = int(sum(sales_prices) / len(sales_prices)) if sales_prices else 0

        # One-line minimal info (only if level <= INFO)
        logger.info(
            "Parsed %s | inline=%s | next=%s | sales(n=%d, min=%s, avg=%s, max=%s)",
            player_name,
            inline_lowest or 0,
            (other_prices[:1] or [0])[0],
            len(sales_prices),
            sales_min, sales_avg, sales_max
        )

        # Result
        result = {
            "player": player_name,
            "inline_lowest": inline_lowest,
            "after_tax_inline": int(inline_lowest * 0.95),
            "sales_min": sales_min,
            "sales_avg": sales_avg,
            "sales_max": sales_max,
            "_url": url,
            "_raw_other_prices": other_prices[:4],
            "_raw_sales": sales_prices
        }

        # Next prices
        for i in range(4):
            result[f"next{i+1}"] = other_prices[i] if i < len(other_prices) else 0

        return result

    except Exception as e:
        # Keep exception noise minimal but useful
        logger.error("Failed to parse market page: %s", e)
        raise
