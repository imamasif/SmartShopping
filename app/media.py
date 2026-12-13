"""Product media library (real web images & product videos) plus safe source-page OpenGraph media extractor."""

from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

# Curated high-resolution real web product photography & showcase video previews per seeded SKU
SEED_PRODUCT_MEDIA: dict[str, dict[str, Any]] = {
    "SS-PAM-SW4-150": {
        "image_url": "https://images.unsplash.com/photo-1519689680058-324335c77eba?auto=format&fit=crop&w=900&q=85",
        "gallery_images": [
            "https://images.unsplash.com/photo-1519689680058-324335c77eba?auto=format&fit=crop&w=900&q=85",
            "https://images.unsplash.com/photo-1555252333-9f8e92e65df9?auto=format&fit=crop&w=900&q=85",
            "https://images.unsplash.com/photo-1515488042361-ee00e0ddd4e4?auto=format&fit=crop&w=900&q=85",
        ],
        "video_url": "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4",
        "highlights": [
            "Up to 100% leakproof protection with Blowout Barrier back waistband",
            "BreatheFree Liner wicks wetness away for healthy newborn & toddler skin",
            "Super Economy 150-count box — over 3 weeks of daily supply",
            "Hypoallergenic & free of parabens and latex",
        ],
        "rating": 4.9,
        "review_count": 1482,
        "featured_section": "Baby & Family",
    },
    "SS-PAM-WIP-720": {
        "image_url": "https://images.unsplash.com/photo-1584515933487-779824d29309?auto=format&fit=crop&w=900&q=85",
        "gallery_images": [
            "https://images.unsplash.com/photo-1584515933487-779824d29309?auto=format&fit=crop&w=900&q=85",
            "https://images.unsplash.com/photo-1555252333-9f8e92e65df9?auto=format&fit=crop&w=900&q=85",
        ],
        "video_url": "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4",
        "highlights": [
            "Water-based formula clinically proven gentler than cotton & water",
            "10 pop-top flip packs (720 total thick wipes) keep moisture locked in",
            "0% alcohol, fragrance, parabens, phenoxyethanol & dyes",
        ],
        "rating": 4.8,
        "review_count": 964,
        "featured_section": "Baby & Family",
    },
    "SS-DEW-20V-DRL": {
        "image_url": "https://images.unsplash.com/photo-1504148455328-c376907d081c?auto=format&fit=crop&w=900&q=85",
        "gallery_images": [
            "https://images.unsplash.com/photo-1504148455328-c376907d081c?auto=format&fit=crop&w=900&q=85",
            "https://images.unsplash.com/photo-1572981779307-38b8cabb2407?auto=format&fit=crop&w=900&q=85",
            "https://images.unsplash.com/photo-1581147036324-c1c7d85e7f48?auto=format&fit=crop&w=900&q=85",
        ],
        "video_url": "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4",
        "highlights": [
            "High-efficiency brushless motor delivers 340 UWO of pro torque",
            "Includes 2x 20V MAX Lithium-Ion batteries, fast charger & contractor bag",
            "Compact 7.5-inch front-to-back design fits tight cabinetry spaces",
            "2-speed transmission (0–450 / 0–1,650 RPM) + LED work light",
        ],
        "rating": 4.9,
        "review_count": 2310,
        "featured_section": "Home & Tools Spotlight",
    },
    "SS-TID-POD-112": {
        "image_url": "https://images.unsplash.com/photo-1582735689369-4fe89db7114c?auto=format&fit=crop&w=900&q=85",
        "gallery_images": [
            "https://images.unsplash.com/photo-1582735689369-4fe89db7114c?auto=format&fit=crop&w=900&q=85",
            "https://images.unsplash.com/photo-1545173168-9f1947eebb7f?auto=format&fit=crop&w=900&q=85",
        ],
        "video_url": "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4",
        "highlights": [
            "3-in-1 concentrated detergent, stain remover & colour protector",
            "Dissolves completely even in cold-water HE wash cycles",
            "Bulk 112-load value tub in crisp Spring Meadow scent",
        ],
        "rating": 4.7,
        "review_count": 1820,
        "featured_section": "Daily Essentials",
    },
    "SS-LAV-ESP-1KG": {
        "image_url": "https://images.unsplash.com/photo-1514432324607-a09d9b4aefdd?auto=format&fit=crop&w=900&q=85",
        "gallery_images": [
            "https://images.unsplash.com/photo-1514432324607-a09d9b4aefdd?auto=format&fit=crop&w=900&q=85",
            "https://images.unsplash.com/photo-1447933601403-0c6688de566e?auto=format&fit=crop&w=900&q=85",
        ],
        "video_url": "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4",
        "highlights": [
            "Authentic Italian medium-roast Arabica & Robusta whole beans (1 kg)",
            "Velvety golden crema with tasting notes of hazelnut & brown sugar",
            "Ideal for espresso machines, super-automatics & moka pots",
        ],
        "rating": 4.8,
        "review_count": 3120,
        "featured_section": "Featured Deals",
    },
    "SS-CER-CLN-473": {
        "image_url": "https://images.unsplash.com/photo-1556228720-195a672e8a03?auto=format&fit=crop&w=900&q=85",
        "gallery_images": [
            "https://images.unsplash.com/photo-1556228720-195a672e8a03?auto=format&fit=crop&w=900&q=85",
            "https://images.unsplash.com/photo-1571781926291-c477ebfd024b?auto=format&fit=crop&w=900&q=85",
        ],
        "video_url": "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4",
        "highlights": [
            "Value 2-Pack (2 x 473 mL) dermatologist-developed foaming facial cleanser",
            "3 essential ceramides, hyaluronic acid & soothing niacinamide",
            "Fragrance-free, non-comedogenic & non-drying daily formula",
        ],
        "rating": 4.8,
        "review_count": 2740,
        "featured_section": "Trending Now",
    },
    "SS-NIN-AIR-5QT": {
        "image_url": "https://images.unsplash.com/photo-1585515320310-259814833e62?auto=format&fit=crop&w=900&q=85",
        "gallery_images": [
            "https://images.unsplash.com/photo-1585515320310-259814833e62?auto=format&fit=crop&w=900&q=85",
            "https://images.unsplash.com/photo-1556910103-1c02745aae4d?auto=format&fit=crop&w=900&q=85",
        ],
        "video_url": "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4",
        "highlights": [
            "Air Crisp Technology hits 400°F for golden crunch with up to 75% less fat",
            "Spacious 5-Quart family basket fits 4 lbs of fries or 5 lbs of wings",
            "4-in-1 programs: Air Fry, Roast, Reheat & Dehydrate — dishwasher safe",
        ],
        "rating": 4.9,
        "review_count": 4195,
        "featured_section": "Featured Deals",
    },
    "SS-LEV-511-JNS": {
        "image_url": "https://images.unsplash.com/photo-1542272604-787c3835535d?auto=format&fit=crop&w=900&q=85",
        "gallery_images": [
            "https://images.unsplash.com/photo-1542272604-787c3835535d?auto=format&fit=crop&w=900&q=85",
            "https://images.unsplash.com/photo-1473966968600-fa801b869a1a?auto=format&fit=crop&w=900&q=85",
        ],
        "video_url": "",
        "highlights": [
            "Modern slim fit with Levi's Flex stretch comfort denim",
            "Classic 5-pocket styling with reinforced stitching",
        ],
        "rating": 4.6,
        "review_count": 890,
        "featured_section": "Trending Now",
    },
    "SS-DYK-LED-BULB": {
        "image_url": "https://images.unsplash.com/photo-1558002038-1055907df827?auto=format&fit=crop&w=900&q=85",
        "gallery_images": [
            "https://images.unsplash.com/photo-1558002038-1055907df827?auto=format&fit=crop&w=900&q=85",
            "https://images.unsplash.com/photo-1507473885765-e6ed057f782c?auto=format&fit=crop&w=900&q=85",
        ],
        "video_url": "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4",
        "highlights": [
            "16 million colours + tunable warm-to-cool white presets",
            "Works seamlessly with Alexa, Google Home & Apple HomeKit",
        ],
        "rating": 4.8,
        "review_count": 1540,
        "featured_section": "Home & Tools Spotlight",
    },
    "SS-BMT-TRL-24PK": {
        "image_url": "https://images.unsplash.com/photo-1583947215259-38e31be8751f?auto=format&fit=crop&w=900&q=85",
        "gallery_images": [
            "https://images.unsplash.com/photo-1583947215259-38e31be8751f?auto=format&fit=crop&w=900&q=85",
        ],
        "video_url": "",
        "highlights": [
            "12 Triple Rolls equal to 36 regular rolls for fewer roll changes",
            "2X more absorbent Select-A-Size quilted sheets",
        ],
        "rating": 4.8,
        "review_count": 2215,
        "featured_section": "Daily Essentials",
    },
    "SS-NTR-OLV-2L": {
        "image_url": "https://images.unsplash.com/photo-1474979266404-7eaacbcd87c5?auto=format&fit=crop&w=900&q=85",
        "gallery_images": [
            "https://images.unsplash.com/photo-1474979266404-7eaacbcd87c5?auto=format&fit=crop&w=900&q=85",
        ],
        "video_url": "",
        "highlights": [
            "100% first cold-pressed organic extra virgin olive oil (2 x 1L)",
            "Dark glass bottles preserve polyphenols and fresh aroma",
        ],
        "rating": 4.9,
        "review_count": 1680,
        "featured_section": "Daily Essentials",
    },
    "SS-CHP-HDY-FLC": {
        "image_url": "https://images.unsplash.com/photo-1556821840-3a63f95609a7?auto=format&fit=crop&w=900&q=85",
        "gallery_images": [
            "https://images.unsplash.com/photo-1556821840-3a63f95609a7?auto=format&fit=crop&w=900&q=85",
        ],
        "video_url": "",
        "highlights": [
            "Plush midweight 9 oz cotton-poly fleece resists pilling & shrinkage",
            "Double-needle stitching with iconic embroidered C logo",
        ],
        "rating": 4.7,
        "review_count": 1125,
        "featured_section": "Trending Now",
    },
}

DEFAULT_FALLBACK_IMAGE = "https://images.unsplash.com/photo-1523275335684-37898b6baf30?auto=format&fit=crop&w=900&q=85"


def _extract_meta(page_html: str, prop_names: tuple[str, ...]) -> list[str]:
    found: list[str] = []
    for prop in prop_names:
        patterns = [
            rf'<meta[^>]+(?:property|name)=["\']{re.escape(prop)}["\'][^>]+content=["\']([^"\']+)["\']',
            rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']{re.escape(prop)}["\']',
        ]
        for pat in patterns:
            for match in re.findall(pat, page_html, flags=re.IGNORECASE):
                val = html.unescape(match.strip())
                if val and val not in found:
                    found.append(val)
    return found


def extract_media_from_source_url(url: str) -> dict[str, Any]:
    """Fetch OpenGraph / HTML product image & video metadata from a public retailer URL safely."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Please provide a valid http:// or https:// product URL.")

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml",
    }
    try:
        with httpx.Client(timeout=8.0, follow_redirects=True) as client:
            resp = client.get(url.strip(), headers=headers)
            resp.raise_for_status()
            text = resp.text[:350_000]
    except Exception as exc:
        return {
            "source_url": url,
            "fetched": False,
            "message": f"Could not fetch live page directly ({type(exc).__name__}). Paste direct image/video URLs manually below.",
            "title": "",
            "description": "",
            "image_url": "",
            "gallery_images": [],
            "video_url": "",
        }

    images = [
        urljoin(url, img)
        for img in _extract_meta(text, ("og:image", "og:image:secure_url", "twitter:image"))
    ]
    videos = [
        urljoin(url, vid)
        for vid in _extract_meta(text, ("og:video", "og:video:secure_url", "og:video:url", "twitter:player:stream"))
    ]
    # Also detect direct <video><source src="...">
    for m in re.findall(r'<source[^>]+src=["\']([^"\']+\.(?:mp4|webm)[^"\']*)["\']', text, flags=re.IGNORECASE):
        full = urljoin(url, html.unescape(m))
        if full not in videos:
            videos.append(full)

    titles = _extract_meta(text, ("og:title", "twitter:title"))
    descs = _extract_meta(text, ("og:description", "description"))

    return {
        "source_url": url,
        "fetched": True,
        "message": f"Extracted {len(images)} image(s) and {len(videos)} video(s) from source page.",
        "title": titles[0] if titles else "",
        "description": descs[0] if descs else "",
        "image_url": images[0] if images else "",
        "gallery_images": images[:6],
        "video_url": videos[0] if videos else "",
    }
