#!/usr/bin/env python3
"""
Actualizador automático de catálogo para agnexusuio.store.
Ubicación esperada: scraper/actualizar_catalogo.py
Genera: js/catalog-data.js en la raíz del repositorio.
"""

from __future__ import annotations

import html
import json
import math
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-EC,es;q=0.9,en;q=0.8",
}

TIMEOUT = 25
DELAY_SECONDS = 0.6
SHOPIFY_DELAY_SECONDS = 2.0

PRICE_MARKUP = 1.00
IVA_RATE = 0.15
CASH_ADDON_USD = 80.0
ROUND_TO_TENS = True

EXCLUDED_KEYWORDS = re.compile(
    r"\b("
    r"kit\s+fotogr[aá]fico|funda|case|cargador|cable|aud[ií]fonos|mouse|teclado|"
    r"mochila|adaptador|tv\s*box|mi\s*box|chromecast|fire\s*tv|tv\s*stick|"
    r"barra\s+de\s+sonido|soundbar|soporte|rack|control\s+remoto|protector|"
    r"mica|vidrio\s+templado|parlante|teatro\s+en\s+casa"
    r")\b",
    re.IGNORECASE,
)

GAMING_KEYWORDS = re.compile(
    r"\b(rtx|gtx|nvidia|geforce|gaming|gamer|victus|loq|legion|rog|tuf|strix|zephyrus|nitro|predator|katana|cyborg|stealth|vector|omen|alienware|claw|aorus)\b",
    re.IGNORECASE,
)

RTX_NVIDIA_KEYWORDS = re.compile(r"\b(rtx|nvidia)\b", re.IGNORECASE)

IVA_EXCLUDE_RE = re.compile(
    r"(?<!\bno\s)\b(?:incluye\s+(?:el\s+)?i\.?v\.?a\.?|i\.?v\.?a\.?\s+incluido|con\s+i\.?v\.?a\.?)\b",
    re.IGNORECASE,
)
IVA_ADD_RE = re.compile(
    r"(?:\+\s*(?:15\s*%\s*(?:de\s+)?)?i\.?v\.?a\.?\b|"
    r"\b(?:m[aá]s|sin|no\s+incluye|excluye|antes\s+de|sumar?|agreg(?:a|ar)|a[ñn]adir)\s+"
    r"(?:el\s+)?(?:15\s*%\s*(?:de\s+)?)?i\.?v\.?a\.?\b)",
    re.IGNORECASE,
)


def adds_iva(text: str) -> bool:
    if not text or IVA_EXCLUDE_RE.search(text):
        return False
    return bool(IVA_ADD_RE.search(text))


def clean_text(value: str) -> str:
    unescaped = html.unescape(value or "")
    return re.sub(r"\s+", " ", unescaped.replace("\xa0", " ")).strip()


def parse_price(raw: Any) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if val > 0 else None

    text = clean_text(str(raw))
    match = re.search(r"(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)", text)
    if not match:
        return None

    num_str = match.group(1)
    if "," in num_str and "." in num_str:
        if num_str.rfind(",") > num_str.rfind("."):
            num_str = num_str.replace(".", "").replace(",", ".")
        else:
            num_str = num_str.replace(",", "")
    elif "," in num_str:
        parts = num_str.split(",")
        if len(parts[-1]) == 2:
            num_str = num_str.replace(",", ".")
        else:
            num_str = num_str.replace(",", "")

    try:
        val = float(num_str)
        return val if val > 0 else None
    except ValueError:
        return None


def parse_store_api_price(prices: dict[str, Any]) -> float | None:
    if not isinstance(prices, dict):
        return None
    raw_minor = prices.get("price") or prices.get("sale_price") or prices.get("regular_price")
    if raw_minor is None or raw_minor == "":
        return None
    try:
        minor_unit = int(prices.get("currency_minor_unit", 2))
        val = float(raw_minor) / (10 ** minor_unit)
        return val if val > 0 else None
    except (TypeError, ValueError):
        return parse_price(raw_minor)


def final_price(base_price: float, add_iva: bool = False) -> int | float:
    adjusted = base_price * (1.0 + IVA_RATE) if add_iva else base_price
    adjusted = adjusted * PRICE_MARKUP + CASH_ADDON_USD
    if ROUND_TO_TENS:
        return int(math.ceil(adjusted / 10.0) * 10)
    return round(adjusted, 2)


def is_valid_product(title: str) -> bool:
    return bool(title) and not bool(EXCLUDED_KEYWORDS.search(title))


def request_with_retry(
    session: requests.Session,
    url: str,
    retries: int = 2,
) -> requests.Response | None:
    for attempt in range(retries):
        try:
            resp = session.get(url, headers=HEADERS, timeout=TIMEOUT)
            if resp.status_code == 429:
                retry_after = resp.headers.get("Retry-After")
                raw_wait = float(retry_after) if retry_after and retry_after.isdigit() else 3.0 * (attempt + 1)
                wait = min(raw_wait, 10.0)
                print(f"[RATE LIMIT] 429 en {url}; esperando {wait:.1f}s...")
                time.sleep(wait)
                continue
            resp.raise_for_status()
            return resp
        except Exception as exc:
            if attempt == retries - 1 or (
                isinstance(exc, requests.HTTPError)
                and exc.response is not None
                and exc.response.status_code in (403, 404)
            ):
                print(f"[WARN] No se pudo obtener {url}: {exc}")
                return None
            time.sleep(1.5 * (attempt + 1))
    return None


def fetch_soup(session: requests.Session, url: str) -> BeautifulSoup | None:
    resp = request_with_retry(session, url)
    if not resp:
        return None
    return BeautifulSoup(resp.text, "html.parser")


def fetch_json(session: requests.Session, url: str) -> Any:
    resp = request_with_retry(session, url)
    if not resp:
        return None
    try:
        return resp.json()
    except Exception as exc:
        print(f"[WARN] JSON inválido en {url}: {exc}")
        return None


def extract_specs_from_html(html_fragment: str, fallback_title: str = "") -> str:
    if not html_fragment:
        return fallback_title
    soup = BeautifulSoup(html_fragment, "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")

    bullets = [clean_text(li.get_text(" ", strip=True)) for li in soup.select("li")]
    bullets = [b for b in bullets if 3 <= len(b) <= 180 and not b.endswith(":")]
    if bullets:
        return " · ".join(bullets[:6])

    lines: list[str] = []
    for block in soup.select("p, tr, div, h3, h4"):
        raw_text = block.get_text("\n", strip=True)
        for part in raw_text.splitlines():
            ln = clean_text(part)
            if 4 <= len(ln) <= 160 and not re.match(r"^(caracter[ií]sticas|especificaciones)\s*:?$", ln, re.I):
                if ln not in lines:
                    lines.append(ln)
            if len(lines) >= 6:
                break
        if len(lines) >= 6:
            break

    return " · ".join(lines) if lines else fallback_title


def assign_ids_and_badges(items: list[dict[str, Any]], id_prefix: str) -> list[dict[str, Any]]:
    items.sort(key=lambda x: x["price"])
    for idx, item in enumerate(items, start=1):
        item["id"] = f"{id_prefix}{idx}"
        item["badge"] = "#1 más económico" if idx == 1 else "Precio bajo"
    return items


def fetch_shopify_collection_items(
    session: requests.Session,
    base_url: str,
    collection_handle: str,
) -> list[dict[str, Any]]:
    raw_items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    page = 1

    while True:
        api_url = f"{base_url.rstrip('/')}/collections/{collection_handle}/products.json?limit=250&page={page}"
        data = fetch_json(session, api_url)
        if not isinstance(data, dict) or not data.get("products"):
            break

        for prod in data["products"]:
            variants = prod.get("variants") or []
            available_variants = [v for v in variants if v.get("available", True)]
            if not available_variants:
                continue
            chosen = available_variants[0]

            raw_price = parse_price(chosen.get("price"))
            if raw_price is None:
                continue

            title = clean_text(prod.get("title", ""))
            handle = prod.get("handle", "")
            prod_url = f"{base_url.rstrip('/')}/products/{handle}" if handle else base_url
            if prod_url in seen_urls or not is_valid_product(title):
                continue
            seen_urls.add(prod_url)

            images = prod.get("images") or []
            img_url = images[0].get("src", "") if images else ""
            body_html = prod.get("body_html", "") or ""
            specs = extract_specs_from_html(body_html, fallback_title=title)
            iva_text = f"{title} {chosen.get('title', '')} {body_html}"

            raw_items.append(
                {
                    "raw_price": raw_price,
                    "name": title,
                    "specs": specs,
                    "price": final_price(raw_price, add_iva=adds_iva(iva_text)),
                    "image": img_url,
                    "image_remote": img_url,
                    "url": prod_url,
                }
            )

        if len(data["products"]) < 250:
            break
        page += 1
        time.sleep(SHOPIFY_DELAY_SECONDS)

    return raw_items


def scrape_woocommerce_store_api(
    session: requests.Session,
    base_url: str,
    category_id: int,
    source_tag: str,
    id_prefix: str,
    max_price: float | None = None,
    max_pages: int = 10,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for page in range(1, max_pages + 1):
        api_url = (
            f"{base_url.rstrip('/')}/wp-json/wc/store/v1/products"
            f"?category={category_id}&per_page=100&page={page}"
        )
        data = fetch_json(session, api_url)
        if not isinstance(data, list) or not data:
            break

        for prod in data:
            if prod.get("is_in_stock") is False:
                continue

            raw_price = parse_store_api_price(prod.get("prices") or {})
            if raw_price is None:
                continue
            if max_price is not None and raw_price > max_price:
                continue

            title = clean_text(prod.get("name", ""))
            prod_url = (prod.get("permalink") or "").strip()
            if not prod_url or prod_url in seen_urls or not is_valid_product(title):
                continue
            seen_urls.add(prod_url)

            images = prod.get("images") or []
            img_url = images[0].get("src", "") if images else ""
            desc_html = prod.get("short_description") or prod.get("description") or ""
            specs = extract_specs_from_html(desc_html, fallback_title=title)
            iva_text = f"{title} {prod.get('price_html', '')} {desc_html} {prod.get('description', '')}"

            items.append(
                {
                    "id": "",
                    "source": source_tag,
                    "name": title,
                    "specs": specs,
                    "price": final_price(raw_price, add_iva=adds_iva(iva_text)),
                    "image": img_url,
                    "image_remote": img_url,
                    "url": prod_url,
                    "badge": "Precio bajo",
                }
            )

        if len(data) < 100:
            break
        time.sleep(DELAY_SECONDS)

    return assign_ids_and_badges(items, id_prefix)


def scrape_woocommerce_category(
    session: requests.Session,
    category_urls: list[str],
    source_tag: str,
    id_prefix: str,
    max_pages: int = 8,
    max_price: float | None = None,
) -> list[dict[str, Any]]:
    seen_urls: set[str] = set()
    items: list[dict[str, Any]] = []

    for base_cat_url in category_urls:
        for page in range(1, max_pages + 1):
            page_url = (
                base_cat_url
                if page == 1
                else f"{base_cat_url.rstrip('/')}/page/{page}/"
            )
            soup = fetch_soup(session, page_url)
            if not soup:
                break

            cards = soup.select("ul.products li.product, .products .product")
            if not cards:
                break

            new_in_page = 0
            for card in cards:
                link_el = card.select_one("a.woocommerce-LoopProduct-link, a[href*='/producto/']")
                title_el = card.select_one(".woocommerce-loop-product__title, h2, h3")
                price_el = card.select_one(".price ins .amount, .price .amount, .price bdi")
                img_el = card.select_one("img")

                if not link_el or not title_el or not price_el:
                    continue

                prod_url = urljoin(page_url, link_el.get("href", "").strip())
                if not prod_url or prod_url in seen_urls:
                    continue

                title = clean_text(title_el.get_text(" ", strip=True))
                if not is_valid_product(title):
                    continue

                raw_price = parse_price(price_el.get_text(" ", strip=True))
                if raw_price is None:
                    continue
                if max_price is not None and raw_price > max_price:
                    continue

                seen_urls.add(prod_url)
                new_in_page += 1

                img_url = ""
                if img_el:
                    img_url = (
                        img_el.get("data-src")
                        or img_el.get("data-lazy-src")
                        or img_el.get("src")
                        or ""
                    )
                    img_url = urljoin(page_url, img_url)

                items.append(
                    {
                        "id": "",
                        "source": source_tag,
                        "name": title,
                        "specs": title,
                        "price": final_price(raw_price, add_iva=adds_iva(card.get_text(" ", strip=True))),
                        "image": img_url,
                        "image_remote": img_url,
                        "url": prod_url,
                        "badge": "Precio bajo",
                    }
                )

            if new_in_page == 0:
                break
            time.sleep(DELAY_SECONDS)

    return assign_ids_and_badges(items, id_prefix)


def scrape_pinsoft(
    session: requests.Session,
    urls: list[str],
    max_price: float = 700.0,
) -> list[dict[str, Any]]:
    seen_urls: set[str] = set()
    items: list[dict[str, Any]] = []

    for list_url in urls:
        soup = fetch_soup(session, list_url)
        if not soup:
            continue

        for card in soup.select(".product-thumb, .product-layout, .product-item, .item-product, .product"):
            link_el = card.select_one("a[href*='/p-']") or card.select_one("a[href]")
            title_el = card.select_one("h4 a, .caption a, .product-title, h3, h4")
            price_el = card.select_one(".price-new, .price, [class*='price']")
            img_el = card.select_one("img")

            if not link_el or not title_el or not price_el:
                continue

            prod_url = urljoin(list_url, link_el.get("href", "").strip())
            if prod_url in seen_urls:
                continue

            title = clean_text(title_el.get_text(" ", strip=True))
            if not is_valid_product(title):
                continue

            raw_price = parse_price(price_el.get_text(" ", strip=True))
            if raw_price is None or raw_price > max_price:
                continue

            seen_urls.add(prod_url)
            img_url = ""
            if img_el:
                raw_img = img_el.get("data-src") or img_el.get("src") or ""
                img_url = urljoin(list_url, raw_img)

            items.append(
                {
                    "id": "",
                    "source": "pinsoft",
                    "name": title,
                    "specs": title,
                    "price": final_price(raw_price, add_iva=adds_iva(card.get_text(" ", strip=True))),
                    "image": img_url,
                    "image_remote": img_url,
                    "url": prod_url,
                    "badge": "Precio bajo",
                }
            )

    return assign_ids_and_badges(items, "p")


def load_existing_catalog(output_path: Path) -> list[dict[str, Any]]:
    if not output_path.exists():
        return []
    raw = output_path.read_text(encoding="utf-8")
    start = raw.find("[")
    end = raw.rfind("]")
    if start == -1 or end == -1:
        return []
    try:
        return json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return []


def is_gaming_laptop(product: dict[str, Any]) -> bool:
    text = f"{product.get('name', '')} {product.get('specs', '')}"
    return bool(GAMING_KEYWORDS.search(text))


def build_planeta_item(raw: dict[str, Any], source_tag: str) -> dict[str, Any]:
    return {
        "id": "",
        "source": source_tag,
        "name": raw["name"],
        "specs": raw["specs"],
        "price": raw["price"],
        "image": raw["image"],
        "image_remote": raw["image_remote"],
        "url": raw["url"],
        "badge": "Precio bajo",
    }


def load_original_prices(json_path: Path) -> dict[str, tuple[float, bool]]:
    if not json_path.exists():
        return {}
    try:
        entries = json.loads(json_path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    mapping: dict[str, tuple[float, bool]] = {}
    for entry in entries:
        url = str(entry.get("url_origen") or "").strip()
        base = parse_price(entry.get("precio_original"))
        if url and base is not None:
            text = f"{entry.get('nombre', '')} {' '.join(entry.get('caracteristicas') or [])}"
            mapping[url] = (base, adds_iva(text))
    return mapping


def normalize_fallback_items(
    items: list[dict[str, Any]],
    repo_root: Path,
    original_prices: dict[str, tuple[float, bool]] | None = None,
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for item in items:
        copy = dict(item)
        img = str(copy.get("image") or "").strip()
        remote = str(copy.get("image_remote") or "").strip()
        if img and not img.startswith("http") and not (repo_root / img).exists() and remote:
            copy["image"] = remote
        url = str(copy.get("url") or "").strip()
        if original_prices and url in original_prices:
            base, needs_iva = original_prices[url]
            copy["price"] = final_price(base, add_iva=needs_iva)
        normalized.append(copy)
    return normalized


def main() -> None:
    script_dir = Path(__file__).resolve().parent
    repo_root = script_dir.parent if script_dir.name == "scraper" else script_dir

    output_path = repo_root / "js" / "catalog-data.js"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    existing_products = load_existing_catalog(output_path)
    original_prices = load_original_prices(script_dir / "productos.json")
    session = requests.Session()

    # 1. Pinsoft (Laptops oficina / estudio)
    pinsoft_items = scrape_pinsoft(
        session,
        urls=[
            "https://www.pinsoft.ec/portatiles/c-34",
            "https://www.pinsoft.ec/portatiles/c-34.html",
            "https://www.pinsoft.ec/laptops/c-34.html",
        ],
        max_price=700.0,
    )

    # 2. Planeta Digital - Laptops estándar (<= $750 y no gaming) + Laptops Gamers (RTX/NVIDIA)
    pd_laptops_raw = fetch_shopify_collection_items(
        session,
        base_url="https://planetadigitalec.com",
        collection_handle="laptops",
    )
    pd_standard = assign_ids_and_badges(
        [
            build_planeta_item(item, "planeta-digital")
            for item in pd_laptops_raw
            if item["raw_price"] <= 750.0 and not is_gaming_laptop(item)
        ],
        "pd",
    )

    rtx_items = [
        build_planeta_item(item, "planeta-gamer")
        for item in pd_laptops_raw
        if RTX_NVIDIA_KEYWORDS.search(item["name"])
    ]
    if len(rtx_items) < 10:
        time.sleep(SHOPIFY_DELAY_SECONDS)
        pd_gamer_raw = fetch_shopify_collection_items(
            session,
            base_url="https://planetadigitalec.com",
            collection_handle="gaming-laptops",
        )
        gamer_pool = pd_gamer_raw or pd_laptops_raw
        rtx_items = [
            build_planeta_item(item, "planeta-gamer")
            for item in gamer_pool
            if RTX_NVIDIA_KEYWORDS.search(item["name"])
        ]
        if not rtx_items:
            rtx_items = [
                build_planeta_item(item, "planeta-gamer")
                for item in gamer_pool
                if is_gaming_laptop(item)
            ]
    rtx_items.sort(key=lambda x: x["price"])
    pd_gamer = assign_ids_and_badges(rtx_items[:60], "pg")

    # 3. Mundotek Celulares (WooCommerce Store API + respaldo HTML)
    mundotek_phones = scrape_woocommerce_store_api(
        session,
        base_url="https://mundotek.com.ec",
        category_id=49,
        source_tag="mundotek",
        id_prefix="m",
        max_price=700.0,
    )
    if not mundotek_phones:
        mundotek_phones = scrape_woocommerce_category(
            session,
            category_urls=["https://mundotek.com.ec/product-category/telefonos-al-mejor-precio/"],
            source_tag="mundotek",
            id_prefix="m",
            max_price=700.0,
        )

    # 4. Alta Gama Store Celulares (WooCommerce Store API + respaldo HTML)
    altagama_phones = scrape_woocommerce_store_api(
        session,
        base_url="https://altagamastore.ec",
        category_id=34,
        source_tag="alta-gama",
        id_prefix="ag",
        max_price=700.0,
    )
    if not altagama_phones:
        altagama_phones = scrape_woocommerce_category(
            session,
            category_urls=["https://altagamastore.ec/categoria-producto/telefonos/"],
            source_tag="alta-gama",
            id_prefix="ag",
            max_price=700.0,
        )

    # 5. Mundotek Televisores (WooCommerce Store API + respaldo HTML)
    mundotek_tvs = scrape_woocommerce_store_api(
        session,
        base_url="https://mundotek.com.ec",
        category_id=52,
        source_tag="mundotek-tv",
        id_prefix="t",
        max_price=700.0,
    )
    if not mundotek_tvs:
        mundotek_tvs = scrape_woocommerce_category(
            session,
            category_urls=[
                "https://mundotek.com.ec/product-category/mejores-televisores-calidad-precio/",
                "https://mundotek.com.ec/categoria-producto/televisores/",
            ],
            source_tag="mundotek-tv",
            id_prefix="t",
            max_price=700.0,
        )

    by_source_new = {
        "pinsoft": pinsoft_items,
        "planeta-digital": pd_standard,
        "planeta-gamer": pd_gamer,
        "mundotek": mundotek_phones,
        "alta-gama": altagama_phones,
        "mundotek-tv": mundotek_tvs,
    }

    final_catalog: list[dict[str, Any]] = []
    for source_key, scraped_list in by_source_new.items():
        if scraped_list:
            print(f"[OK] {source_key}: {len(scraped_list)} productos actualizados.")
            final_catalog.extend(scraped_list)
        else:
            previous = [p for p in existing_products if p.get("source") == source_key]
            if source_key == "planeta-gamer" and not previous:
                previous = [
                    {**p, "source": "planeta-gamer"}
                    for p in existing_products
                    if p.get("source") == "planeta-digital" and is_gaming_laptop(p)
                ]
            previous = normalize_fallback_items(previous, repo_root, original_prices)
            print(f"[FALLBACK] {source_key}: manteniendo {len(previous)} productos previos.")
            final_catalog.extend(previous)

    if not final_catalog:
        raise RuntimeError("No se obtuvieron productos y no existe respaldo previo.")

    js_output = (
        "window.catalogProducts = "
        + json.dumps(final_catalog, ensure_ascii=False, indent=2)
        + ";\n"
    )
    output_path.write_text(js_output, encoding="utf-8")
    print(f"[DONE] Guardado {output_path} con {len(final_catalog)} productos totales.")


if __name__ == "__main__":
    main()
