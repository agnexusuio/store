#!/usr/bin/env python3
"""
Actualizador automático de catálogo para agnexusuio.store.
Ubicación: scraper/actualizar_catalogo.py
Genera: js/catalog-data.js en la raíz del repositorio.
- Toma el precio más bajo de cada celular y le suma +$50.
- Toma las especificaciones de la variante base (más económica).
- Abre la página individual de cada celular (Mundotek / Alta Gama) y cruza con GSMArena
  para completar las 6 especificaciones: Pantalla, Almacenamiento, RAM, Batería, Cámara y Dimensiones.
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urljoin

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

GSMARENA_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.gsmarena.com/",
}

TIMEOUT = 25
DELAY_SECONDS = 0.45
GSMARENA_DELAY = 1.5

PRICE_MARKUP = 1.00
PHONE_EXTRA_MARKUP = 50.0  # +$50 para celulares
ROUND_TO_TENS = True

EXCLUDED_KEYWORDS = re.compile(
    r"\b(kit\s+fotogr[aá]fico|funda|case|cargador|cable|aud[ií]fonos|mouse|teclado|mochila|adaptador)\b",
    re.IGNORECASE,
)

GSMARENA_CACHE: dict[str, dict[str, str]] = {}


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").replace("\xa0", " ")).strip()


def parse_price(raw: Any) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if val > 0 else None

    text = clean_text(str(raw))
    # Captura números completos con o sin separadores de miles (ej: 1000.00, 1,000.00, 1.000,00)
    match = re.search(r"(\d[\d.,]*\d|\d+)", text)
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
        if len(parts[-1]) in (1, 2):
            num_str = num_str.replace(",", ".")
        else:
            num_str = num_str.replace(",", "")
    elif "." in num_str:
        parts = num_str.split(".")
        # Si tiene exactamente 3 dígitos después del punto (ej. 1.000), es separador de miles
        if len(parts) > 1 and all(len(p) == 3 for p in parts[1:]):
            num_str = num_str.replace(".", "")

    try:
        val = float(num_str)
        return val if val > 0 else None
    except ValueError:
        return None

def extract_lowest_woo_price(card: BeautifulSoup) -> float | None:
    """
    Obtiene el precio MÁS BAJO de una tarjeta WooCommerce:
    - Si hay precio en oferta (<ins>), toma el menor dentro de <ins>.
    - Si es un rango ($180,00 - $210,00), toma el menor de todos los montos ($180,00).
    """
    ins_amounts = card.select(".price ins .amount, .price ins bdi")
    if ins_amounts:
        vals = [parse_price(el.get_text(" ", strip=True)) for el in ins_amounts]
        valid = [v for v in vals if v is not None]
        if valid:
            return min(valid)

    # Excluir precios tachados (<del>) si existen
    price_container = card.select_one(".price")
    if not price_container:
        return None

    prices: list[float] = []
    for amt in price_container.select(".amount, bdi"):
        if amt.find_parent("del"):
            continue
        val = parse_price(amt.get_text(" ", strip=True))
        if val is not None:
            prices.append(val)

    return min(prices) if prices else None


def final_price(base_price: float, extra_fee: float = 0.0) -> int | float:
    adjusted = (base_price * PRICE_MARKUP) + extra_fee
    if ROUND_TO_TENS:
        return int(math.ceil(adjusted / 10.0) * 10)
    return round(adjusted, 2)


def is_valid_product(title: str, url: str = "") -> bool:
    combined = f"{title} {url}"
    return not bool(EXCLUDED_KEYWORDS.search(combined))


def fetch_soup(
    session: requests.Session,
    url: str,
    custom_headers: dict[str, str] | None = None,
) -> BeautifulSoup | None:
    try:
        resp = session.get(url, headers=custom_headers or HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
        return BeautifulSoup(resp.text, "html.parser")
    except Exception as exc:
        print(f"[WARN] No se pudo obtener {url}: {exc}")
        return None


def fetch_json(session: requests.Session, url: str) -> dict[str, Any] | None:
    try:
        resp = session.get(url, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        print(f"[WARN] No se pudo obtener JSON {url}: {exc}")
        return None


# ---------------------------------------------------------------------------
# EXTRACCIÓN DE CARACTERÍSTICAS DE CELULARES (TIENDA + GSMARENA)
# ---------------------------------------------------------------------------

def normalize_phone_query(title: str) -> str:
    q = clean_text(title)
    q = re.sub(r"^(celular|smartphone|tel[eé]fono)\s+", "", q, flags=re.IGNORECASE)
    q = re.split(
        r"\b(?:\d+\s*(?:gb|tb)|ram\b|rom\b|dual\s*sim|negro|blanco|azul|verde|gris|plata|dorado|morado|violeta|rosa|titanio|black|white|blue|green|gray|silver|gold)\b",
        q,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    q = re.sub(r"[()|/,-]+", " ", q)
    return clean_text(q)


def extract_lowest_ram_storage(text: str) -> tuple[str, str]:
    """
    Si un texto menciona varias capacidades (ej. '4GB / 8GB RAM' o '128GB / 256GB'),
    devuelve SIEMPRE la capacidad más baja para que corresponda al precio base.
    """
    # Pares tipo 4/128GB o 6/128 GB
    pairs = re.findall(r"\b(\d{1,2})\s*/\s*(\d{2,4})\s*GB\b", text, re.IGNORECASE)
    if pairs:
        lowest_pair = min(pairs, key=lambda p: (int(p[1]), int(p[0])))
        return f"{lowest_pair[0]} GB", f"{lowest_pair[1]} GB"

    ram_matches = [int(m) for m in re.findall(r"\b(\d{1,2})\s*GB\s*(?:de\s*)?RAM\b", text, re.IGNORECASE)]
    ram_val = f"{min(ram_matches)} GB" if ram_matches else ""

    all_mem = re.findall(r"\b(\d{1,4})\s*(GB|TB)\b", text, re.IGNORECASE)
    storage_candidates: list[int] = []
    ram_candidates: list[int] = []

    for num_s, unit_s in all_mem:
        num = int(num_s)
        gb_equiv = num * 1024 if unit_s.upper() == "TB" else num
        if gb_equiv >= 32:
            storage_candidates.append(gb_equiv)
        elif num in (2, 3, 4, 6, 8, 12, 16):
            ram_candidates.append(num)

    if not ram_val and ram_candidates:
        ram_val = f"{min(ram_candidates)} GB"

    storage_val = ""
    if storage_candidates:
        min_gb = min(storage_candidates)
        storage_val = f"{min_gb // 1024} TB" if min_gb >= 1024 else f"{min_gb} GB"

    return ram_val, storage_val


def scrape_phone_product_page(session: requests.Session, prod_url: str, title: str) -> dict[str, str]:
    """
    Abre la página individual del celular en Mundotek o Alta Gama Store
    y extrae sus características desde la descripción, lista o tabla de atributos.
    """
    ram_t, storage_t = extract_lowest_ram_storage(title)
    specs = {
        "Pantalla": "",
        "Almacenamiento": storage_t,
        "RAM": ram_t,
        "Batería": "",
        "Cámara": "",
        "Dimensiones": "",
    }

    time.sleep(DELAY_SECONDS)
    soup = fetch_soup(session, prod_url)
    if not soup:
        return specs

    # Revisar etiquetas y bloques de descripción corta, pestaña descripción y tabla WooCommerce
    blocks = soup.select(
        ".woocommerce-product-details__short-description, "
        "#tab-description, "
        ".woocommerce-Tabs-panel--description, "
        "table.woocommerce-product-attributes tr, "
        ".elementor-widget-text-editor"
    )

    lines: list[str] = []
    for blk in blocks:
        for li_or_p in blk.select("li, p, tr"):
            txt = clean_text(li_or_p.get_text(" ", strip=True))
            if txt and txt not in lines:
                lines.append(txt)

    full_text = " | ".join(lines) if lines else clean_text(soup.get_text(" ", strip=True))

    # 1. Buscar pares clave: valor explícitos en las líneas de la página
    for line in lines:
        low = line.lower()
        if not specs["Pantalla"] and any(k in low for k in ("pantalla", "display")):
            val = re.sub(r"^[^:]+:\s*", "", line).strip()
            if 3 <= len(val) <= 75:
                specs["Pantalla"] = val

        if any(k in low for k in ("almacenamiento", "memoria interna", "rom")):
            _, low_st = extract_lowest_ram_storage(line)
            if low_st:
                specs["Almacenamiento"] = low_st
            elif not specs["Almacenamiento"]:
                val = re.sub(r"^[^:]+:\s*", "", line).strip()
                if 2 <= len(val) <= 45:
                    specs["Almacenamiento"] = val

        if "ram" in low:
            low_rm, _ = extract_lowest_ram_storage(line)
            if low_rm:
                specs["RAM"] = low_rm
            elif not specs["RAM"]:
                val = re.sub(r"^[^:]+:\s*", "", line).strip()
                if 2 <= len(val) <= 35:
                    specs["RAM"] = val

        if not specs["Batería"] and any(k in low for k in ("batería", "bateria", "mah")):
            m_bat = re.search(r"(\d(?:[.,]\d{3}|\d{3,4})\s*mAh)", line, re.IGNORECASE)
            if m_bat:
                specs["Batería"] = m_bat.group(1).replace(".", "")

        if not specs["Cámara"] and any(k in low for k in ("cámara principal", "cámara trasera", "cámara:", "camara:", "cámara")):
            if "frontal" not in low and "selfie" not in low:
                m_cam = re.findall(r"\d+(?:\.\d+)?\s*MP", line, re.IGNORECASE)
                if m_cam:
                    specs["Cámara"] = " + ".join(m_cam[:3])

        if not specs["Dimensiones"] and "dimension" in low:
            m_dim = re.search(r"(\d+(?:\.\d+)?\s*x\s*\d+(?:\.\d+)?\s*x\s*\d+(?:\.\d+)?\s*mm)", line, re.IGNORECASE)
            if m_dim:
                specs["Dimensiones"] = m_dim.group(1)

    # 2. Búsqueda por patrones en todo el texto si algún campo siguió vacío
    if not specs["Pantalla"]:
        m = re.search(r"(\d\.\d{1,2}\s*(?:pulgadas|[\"″])(?:\s*(?:AMOLED|OLED|IPS|LCD|HD\+|FHD\+))?)", full_text, re.IGNORECASE)
        if m:
            specs["Pantalla"] = m.group(1)

    if not specs["Almacenamiento"] or not specs["RAM"]:
        r_fb, s_fb = extract_lowest_ram_storage(full_text)
        if not specs["RAM"] and r_fb:
            specs["RAM"] = r_fb
        if not specs["Almacenamiento"] and s_fb:
            specs["Almacenamiento"] = s_fb

    if not specs["Batería"]:
        m = re.search(r"(\d(?:[.,]\d{3}|\d{3,4})\s*mAh)", full_text, re.IGNORECASE)
        if m:
            specs["Batería"] = m.group(1).replace(".", "")

    if not specs["Cámara"]:
        m = re.search(r"(\d{2,3}\s*MP)", full_text, re.IGNORECASE)
        if m:
            specs["Cámara"] = m.group(1)

    if not specs["Dimensiones"]:
        m = re.search(r"(\d{2,3}(?:\.\d+)?\s*x\s*\d{2,3}(?:\.\d+)?\s*x\s*\d{1,2}(?:\.\d+)?\s*mm)", full_text, re.IGNORECASE)
        if m:
            specs["Dimensiones"] = m.group(1)

    return specs


def parse_gsmarena_spec_table(soup: BeautifulSoup) -> dict[str, str]:
    """Extrae las 6 especificaciones de GSMArena tomando la variante BASE (más baja)."""
    def spec_text(data_spec: str) -> str:
        el = soup.select_one(f"[data-spec='{data_spec}']")
        return clean_text(el.get_text(" ", strip=True)) if el else ""

    # 1. Pantalla
    disp_size = spec_text("displaysize")
    disp_type = spec_text("displaytype")
    size_short = disp_size.split(",")[0].strip() if disp_size else ""
    type_short = disp_type.split(",")[0].strip() if disp_type else ""
    pantalla = " · ".join(p for p in [size_short, type_short] if p) or disp_size or disp_type

    # 2 y 3. Almacenamiento y RAM (variante más baja)
    internal_raw = spec_text("internalmemory")
    almacenamiento = ""
    ram = ""

    if internal_raw:
        combos = re.findall(r"(\d+)\s*(GB|TB)\s+(\d+)\s*GB\s*RAM", internal_raw, re.IGNORECASE)
        if combos:
            # Ordenar por almacenamiento ascendente y luego RAM ascendente
            lowest = min(
                combos,
                key=lambda c: (int(c[0]) * (1024 if c[1].upper() == "TB" else 1), int(c[2])),
            )
            almacenamiento = f"{lowest[0]} {lowest[1].upper()}"
            ram = f"{lowest[2]} GB"
        else:
            r_low, s_low = extract_lowest_ram_storage(internal_raw)
            almacenamiento = s_low or internal_raw.split(",")[0].strip()
            ram = r_low

    # 4. Batería
    bat_raw = spec_text("batsize")
    bat_match = re.search(r"(\d{3,5}\s*mAh)", bat_raw, re.IGNORECASE)
    bateria = bat_match.group(1) if bat_match else (bat_raw.split(",")[0].strip() if bat_raw else "")

    # 5. Cámara
    cam_raw = spec_text("cam1modules")
    if cam_raw:
        mp_list = re.findall(r"\d+(?:\.\d+)?\s*MP", cam_raw, re.IGNORECASE)
        camara = " + ".join(mp_list[:3]) if mp_list else cam_raw.split(",")[0].strip()
    else:
        camara = ""

    # 6. Dimensiones
    dim_raw = spec_text("dimensions")
    dim_match = re.search(r"(\d+(?:\.\d+)?\s*x\s*\d+(?:\.\d+)?\s*x\s*\d+(?:\.\d+)?\s*mm)", dim_raw, re.IGNORECASE)
    dimensiones = dim_match.group(1) if dim_match else (dim_raw.split("(")[0].strip() if dim_raw else "")

    return {
        "Pantalla": pantalla,
        "Almacenamiento": almacenamiento,
        "RAM": ram,
        "Batería": bateria,
        "Cámara": camara,
        "Dimensiones": dimensiones,
    }


def fetch_gsmarena_specs(session: requests.Session, phone_title: str) -> dict[str, str]:
    query = normalize_phone_query(phone_title)
    cache_key = query.lower()
    if not query:
        return {}
    if cache_key in GSMARENA_CACHE:
        return GSMARENA_CACHE[cache_key]

    search_url = f"https://www.gsmarena.com/res.php3?sSearch={quote_plus(query)}"
    time.sleep(GSMARENA_DELAY)
    search_soup = fetch_soup(session, search_url, custom_headers=GSMARENA_HEADERS)
    if not search_soup:
        GSMARENA_CACHE[cache_key] = {}
        return {}

    first_link = search_soup.select_one("div.makers ul li a[href$='.php']")
    if not first_link:
        short_q = " ".join(query.split()[:3])
        if short_q and short_q.lower() != cache_key:
            time.sleep(GSMARENA_DELAY)
            search_soup = fetch_soup(
                session,
                f"https://www.gsmarena.com/res.php3?sSearch={quote_plus(short_q)}",
                custom_headers=GSMARENA_HEADERS,
            )
            if search_soup:
                first_link = search_soup.select_one("div.makers ul li a[href$='.php']")

    if not first_link:
        GSMARENA_CACHE[cache_key] = {}
        return {}

    device_url = urljoin("https://www.gsmarena.com/", first_link.get("href", ""))
    time.sleep(GSMARENA_DELAY)
    device_soup = fetch_soup(session, device_url, custom_headers=GSMARENA_HEADERS)
    if not device_soup:
        GSMARENA_CACHE[cache_key] = {}
        return {}

    parsed = parse_gsmarena_spec_table(device_soup)
    GSMARENA_CACHE[cache_key] = parsed
    return parsed

def build_phone_specs_string(
    session: requests.Session,
    title: str,
    prod_url: str,
    previous_by_url: dict[str, dict[str, Any]],
) -> str:
    """
    Garantiza SIEMPRE las 6 especificaciones clave en cada celular:
    Pantalla, Almacenamiento, RAM, Batería, Cámara y Dimensiones.
    """
    store_specs = scrape_phone_product_page(session, prod_url, title)
    gsm_specs = fetch_gsmarena_specs(session, title)

    ordered_keys = ["Pantalla", "Almacenamiento", "RAM", "Batería", "Cámara", "Dimensiones"]
    merged: dict[str, str] = {}

    for key in ordered_keys:
        if key in ("Almacenamiento", "RAM") and store_specs.get(key):
            merged[key] = store_specs[key]
        else:
            merged[key] = gsm_specs.get(key) or store_specs.get(key) or "Consultar detalle"

    return " · ".join(f"{k}: {merged[k]}" for k in ordered_keys)
    """
    1. Abre la página individual del celular en la tienda (Mundotek / Alta Gama) y saca sus fichas.
    2. Consulta GSMArena para completar o enriquecer las 6 especificaciones clave
       (especialmente Dimensiones y Pantalla detallada), manteniendo la capacidad más baja.
    """
    store_specs = scrape_phone_product_page(session, prod_url, title)
    gsm_specs = fetch_gsmarena_specs(session, title)

    merged: dict[str, str] = {}
    ordered_keys = ["Pantalla", "Almacenamiento", "RAM", "Batería", "Cámara", "Dimensiones"]

    for key in ordered_keys:
        # Para Almacenamiento y RAM priorizar el dato de la tienda/título base si existe
        if key in ("Almacenamiento", "RAM") and store_specs.get(key):
            merged[key] = store_specs[key]
        else:
            merged[key] = gsm_specs.get(key) or store_specs.get(key) or ""

    parts = [f"{k}: {merged[k]}" for k in ordered_keys if merged.get(k)]

    if len(parts) < 6 and prod_url in previous_by_url:
        prev_specs = str(previous_by_url[prod_url].get("specs", ""))
        if prev_specs.count(":") > len(parts):
            return prev_specs

    return " · ".join(parts) if parts else title


# ---------------------------------------------------------------------------
# SCRAPERS DE PROVEEDORES
# ---------------------------------------------------------------------------

def extract_specs_from_html(html_fragment: str, fallback_title: str = "") -> str:
    if not html_fragment:
        return fallback_title
    soup = BeautifulSoup(html_fragment, "html.parser")
    bullets = [clean_text(li.get_text(" ", strip=True)) for li in soup.select("li")]
    bullets = [b for b in bullets if 3 <= len(b) <= 180]
    if bullets:
        return " · ".join(bullets[:6])

    lines = [
        clean_text(p.get_text(" ", strip=True))
        for p in soup.select("p, tr, div")
    ]
    lines = [ln for ln in lines if 4 <= len(ln) <= 160]
    dedup: list[str] = []
    for ln in lines:
        if ln not in dedup:
            dedup.append(ln)
        if len(dedup) >= 6:
            break
    return " · ".join(dedup) if dedup else fallback_title


def scrape_shopify_collection(
    session: requests.Session,
    base_url: str,
    collection_handle: str,
    source_tag: str,
    id_prefix: str,
    start_index: int = 1,
    max_price: float | None = None,
    min_price: float | None = None,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    page = 1

    while True:
        api_url = f"{base_url.rstrip('/')}/collections/{collection_handle}/products.json?limit=250&page={page}"
        data = fetch_json(session, api_url)
        if not data or not data.get("products"):
            break

        for prod in data["products"]:
            variants = prod.get("variants") or []
            available_variants = [v for v in variants if v.get("available", True)]
            chosen = available_variants[0] if available_variants else (variants[0] if variants else None)
            if not chosen:
                continue

            raw_price = parse_price(chosen.get("price"))
            if raw_price is None:
                continue
            if min_price is not None and raw_price < min_price:
                continue
            if max_price is not None and raw_price > max_price:
                continue

            title = clean_text(prod.get("title", ""))
            handle = prod.get("handle", "")
            prod_url = f"{base_url.rstrip('/')}/products/{handle}" if handle else base_url
            if prod_url in seen_urls or not is_valid_product(title, prod_url):
                continue
            seen_urls.add(prod_url)

            images = prod.get("images") or []
            img_url = images[0].get("src", "") if images else ""
            specs = extract_specs_from_html(prod.get("body_html", ""), fallback_title=title)

            results.append(
                {
                    "id": "",
                    "source": source_tag,
                    "name": title,
                    "specs": specs,
                    "price": final_price(raw_price, extra_fee=0.0),
                    "image": img_url,
                    "image_remote": img_url,
                    "url": prod_url,
                    "badge": "Precio bajo",
                }
            )

        if len(data["products"]) < 250:
            break
        page += 1
        time.sleep(DELAY_SECONDS)

    results.sort(key=lambda x: x["price"])
    for idx, item in enumerate(results, start=start_index):
        item["id"] = f"{id_prefix}{idx}"
    if results and start_index == 1:
        results[0]["badge"] = "#1 más económico"

    return results


def scrape_woocommerce_category(
    session: requests.Session,
    category_urls: list[str],
    source_tag: str,
    id_prefix: str,
    max_pages: int = 8,
    max_price: float | None = None,
    extra_fee: float = 0.0,
    enrich_phone_specs: bool = False,
    previous_by_url: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    seen_urls: set[str] = set()
    items: list[dict[str, Any]] = []
    prev_map = previous_by_url or {}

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

                if not link_el or not title_el:
                    continue

                prod_url = urljoin(page_url, link_el.get("href", "").strip())
                if not prod_url or prod_url in seen_urls:
                    continue

                title = clean_text(title_el.get_text(" ", strip=True))
                if not is_valid_product(title, prod_url):
                    continue

                # Toma SIEMPRE el precio más bajo (oferta o inicio de rango)
                raw_price = extract_lowest_woo_price(card)
                if raw_price is None:
                    continue
                if max_price is not None and raw_price > max_price:
                    continue

                seen_urls.add(prod_url)
                new_in_page += 1

                img_el = card.select_one("img")
                img_url = ""
                if img_el:
                    img_url = (
                        img_el.get("data-src")
                        or img_el.get("data-lazy-src")
                        or img_el.get("src")
                        or ""
                    )
                    img_url = urljoin(page_url, img_url)

                if enrich_phone_specs:
                    print(f"  -> Abriendo página y ficha técnica: {title} (${raw_price} + ${extra_fee})")
                    specs_text = build_phone_specs_string(session, title, prod_url, prev_map)
                else:
                    specs_text = title

                items.append(
                    {
                        "id": "",
                        "source": source_tag,
                        "name": title,
                        "specs": specs_text,
                        "price": final_price(raw_price, extra_fee=extra_fee),
                        "image": img_url,
                        "image_remote": img_url,
                        "url": prod_url,
                        "badge": "Precio bajo",
                    }
                )

            if new_in_page == 0:
                break
            time.sleep(DELAY_SECONDS)

    items.sort(key=lambda x: x["price"])
    for idx, item in enumerate(items, start=1):
        item["id"] = f"{id_prefix}{idx}"
    if items:
        items[0]["badge"] = "#1 más económico"

    return items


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
            if not is_valid_product(title, prod_url):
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
                    "price": final_price(raw_price, extra_fee=0.0),
                    "image": img_url,
                    "image_remote": img_url,
                    "url": prod_url,
                    "badge": "Precio bajo",
                }
            )

    items.sort(key=lambda x: x["price"])
    for idx, item in enumerate(items, start=1):
        item["id"] = f"p{idx}"
    if items:
        items[0]["badge"] = "#1 más económico"

    return items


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
    text = f"{product.get('name', '')} {product.get('specs', '')}".lower()
    return bool(
        re.search(
            r"\b(rtx|gtx|gaming|gamer|victus|loq|legion|rog|tuf|nitro|predator|katana|cyborg|stealth|omen|alienware|claw)\b",
            text,
        )
    )


def main() -> None:
    script_dir = Path(__file__).resolve().parent
    repo_root = script_dir.parent if script_dir.name == "scraper" else script_dir

    output_path = repo_root / "js" / "catalog-data.js"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    existing_products = load_existing_catalog(output_path)
    previous_by_url = {p["url"]: p for p in existing_products if p.get("url")}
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

    # 2. Planeta Digital - Laptops estándar (<= $750 y no gaming)
    pd_standard_raw = scrape_shopify_collection(
        session,
        base_url="https://planetadigitalec.com",
        collection_handle="laptops",
        source_tag="planeta-digital",
        id_prefix="pd",
        start_index=1,
        max_price=750.0,
    )
    pd_standard = [p for p in pd_standard_raw if not is_gaming_laptop(p)]
    for idx, item in enumerate(pd_standard, start=1):
        item["id"] = f"pd{idx}"
    if pd_standard:
        pd_standard[0]["badge"] = "#1 más económico"

    # 3. Planeta Digital - Laptops Gamers
    pd_gamer = scrape_shopify_collection(
        session,
        base_url="https://planetadigitalec.com",
        collection_handle="laptops-gamers",
        source_tag="planeta-gamer",
        id_prefix="pd",
        start_index=len(pd_standard) + 1,
    )
    if not pd_gamer:
        all_pd = scrape_shopify_collection(
            session,
            base_url="https://planetadigitalec.com",
            collection_handle="laptops",
            source_tag="planeta-gamer",
            id_prefix="pd",
            start_index=len(pd_standard) + 1,
        )
        pd_gamer = [p for p in all_pd if is_gaming_laptop(p)]
        for idx, item in enumerate(pd_gamer, start=len(pd_standard) + 1):
            item["id"] = f"pd{idx}"

   # 4. Mundotek Celulares (precio más bajo + $50 + ficha de página + GSMArena)
    mundotek_phones = scrape_woocommerce_category(
        session,
        category_urls=[
            "https://mundotek.com.ec/product-category/telefonos-al-mejor-precio/?orderby=price",
            "https://mundotek.com.ec/categoria-producto/celulares/",
        ],
        source_tag="mundotek",
        id_prefix="m",
        max_price=700.0,
        extra_fee=PHONE_EXTRA_MARKUP,
        enrich_phone_specs=True,
        previous_by_url=previous_by_url,
    )

    # 5. Alta Gama Store Celulares (precio más bajo + $50 + ficha de página + GSMArena)
    altagama_phones = scrape_woocommerce_category(
        session,
        category_urls=["https://altagamastore.ec/categoria-producto/celulares/"],
        source_tag="alta-gama",
        id_prefix="ag",
        max_price=700.0,
        extra_fee=PHONE_EXTRA_MARKUP,
        enrich_phone_specs=True,
        previous_by_url=previous_by_url,
    )

    # 6. Mundotek Televisores
    mundotek_tvs = scrape_woocommerce_category(
        session,
        category_urls=[
            "https://mundotek.com.ec/categoria-producto/televisores/",
            "https://mundotek.com.ec/categoria-producto/tv/",
        ],
        source_tag="mundotek-tv",
        id_prefix="t",
        max_price=700.0,
        extra_fee=0.0,
        enrich_phone_specs=False,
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
