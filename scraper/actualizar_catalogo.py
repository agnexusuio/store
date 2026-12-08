#!/usr/bin/env python3
"""
Actualizador automático de catálogo para agnexusuio.store.
Ubicación: scraper/actualizar_catalogo.py
Genera: js/catalog-data.js en la raíz del repositorio.

Reglas de precios (Contado / Efectivo / Transferencia):
- Celulares (Mundotek y Alta Gama Store): precio más bajo + $50
- Portátiles Pinsoft: (precio * 1.15 IVA) + $80
- Portátiles y Laptops Gaming PlanetaDigitalEC: precio + $80
- Televisores Mundotek: precio más bajo + $80

Jerarquía de 6 especificaciones técnicas por tarjeta:
- Prioridad 1: Página del producto en la tienda (Pinsoft, PlanetaDigitalEC, Mundotek, Alta Gama).
- Prioridad 2 (solo campos faltantes):
    * Laptops / Gaming -> https://laptopmedia.com/es/specs/
    * Televisores      -> https://www.displayspecifications.com/es
    * Celulares        -> https://www.gsmarena.com/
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

SPEC_SITE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
}

TIMEOUT = 25
DELAY_SECONDS = 0.45
EXTERNAL_SPEC_DELAY = 1.4

# Reglas exactas de precios por proveedor
PHONE_TAX_MULTIPLIER = 1.00
PHONE_EXTRA_MARKUP = 50.0          # Celulares (Mundotek y Alta Gama): +$50

PINSOFT_TAX_MULTIPLIER = 1.15      # Pinsoft: +15% IVA
PINSOFT_EXTRA_MARKUP = 80.0        # Pinsoft: +$80

PLANETA_TAX_MULTIPLIER = 1.00      # PlanetaDigitalEC: sin IVA extra
PLANETA_EXTRA_MARKUP = 80.0        # PlanetaDigitalEC (Portátiles y Gaming): +$80

TV_TAX_MULTIPLIER = 1.00           # Televisores Mundotek: sin IVA extra
TV_EXTRA_MARKUP = 80.0             # Televisores Mundotek: +$80

ROUND_TO_TENS = True

EXCLUDED_KEYWORDS = re.compile(
    r"\b("
    r"kit\s+fotogr[aá]fico|funda|case|cargador|cable|aud[ií]fonos|mouse|teclado|mochila|adaptador|"
    r"trizad[oa]|rot[oa]|quebrad[oa]|golpead[oa]|dañad[oa]|danad[oa]|"
    r"usad[oa]|seminuev[oa]|reacondicionad[oa]|refurbished|open\s*box|exhibici[oó]n"
    r")\b",
    re.IGNORECASE,
)

PROMO_NOISE = re.compile(
    r"("
    r"especificaciones\s*t[eé]cnicas|somos\s+tienda\s+f[ií]sica|enviamos\s+r[aá]pido|"
    r"tenemos\s+m[aá]s\s+laptop|nuestro\s+local\s+est[aá]|sector\s+la\s+carolina|"
    r"quito\s+sector|garant[ií]a\s+1\s+mes|env[ií]os\s+a\s+todo\s+el\s+pa[ií]s|"
    r"pregunta\s+por\s+disponibilidad|cont[aá]ctanos|whatsapp|precio\s+en\s+efectivo|"
    r"aceptamos\s+todas\s+las\s+tarjetas|horarios\s+de\s+atenci[oó]n"
    r")",
    re.IGNORECASE,
)

SPEC_CACHE: dict[str, dict[str, str]] = {}


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").replace("\xa0", " ")).strip()


def parse_price(raw: Any) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if val > 0 else None

    text = clean_text(str(raw))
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
        if len(parts) > 1 and all(len(p) == 3 for p in parts[1:]):
            num_str = num_str.replace(".", "")

    try:
        val = float(num_str)
        return val if val > 0 else None
    except ValueError:
        return None


def extract_lowest_woo_price(card: BeautifulSoup) -> float | None:
    ins_amounts = card.select(".price ins .amount, .price ins bdi")
    if ins_amounts:
        vals = [parse_price(el.get_text(" ", strip=True)) for el in ins_amounts]
        valid = [v for v in vals if v is not None]
        if valid:
            return min(valid)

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


def final_price(base_price: float, multiplier: float = 1.0, extra_fee: float = 0.0) -> int | float:
    adjusted = (base_price * multiplier) + extra_fee
    if ROUND_TO_TENS:
        return int(math.ceil(adjusted / 10.0) * 10)
    return round(adjusted, 2)


def is_valid_product(title: str, url: str = "", extra_text: str = "") -> bool:
    combined = f"{title} {url} {extra_text}"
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


def format_six_specs(ordered_keys: list[str], data: dict[str, str]) -> str:
    """Garantiza exactamente 6 tarjetas técnicas en formato 'Clave: Valor'."""
    items = [f"{k}: {clean_text(data.get(k) or 'Estándar de fábrica')}" for k in ordered_keys[:6]]
    return " · ".join(items)


# ---------------------------------------------------------------------------
# 1. CELULARES -> Prioridad 1: Página producto | Prioridad 2: GSMArena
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
    """Prioridad 1: Extrae todas las fichas posibles desde la página del producto en la tienda."""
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

    blocks = soup.select(
        ".woocommerce-product-details__short-description, "
        "#tab-description, "
        ".woocommerce-Tabs-panel--description, "
        "table.woocommerce-product-attributes tr, "
        ".elementor-widget-text-editor"
    )
    lines: list[str] = []
    for blk in blocks:
        for el in blk.select("li, p, tr"):
            txt = clean_text(el.get_text(" ", strip=True))
            if txt and txt not in lines:
                lines.append(txt)

    full_text = " | ".join(lines) if lines else clean_text(soup.get_text(" ", strip=True))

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
        if "ram" in low:
            low_rm, _ = extract_lowest_ram_storage(line)
            if low_rm:
                specs["RAM"] = low_rm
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

    if not specs["Pantalla"]:
        m = re.search(r"(\d\.\d{1,2}\s*(?:pulgadas|[\"″])(?:\s*(?:AMOLED|OLED|IPS|LCD|HD\+|FHD\+))?)", full_text, re.IGNORECASE)
        if m:
            specs["Pantalla"] = m.group(1)
    if not specs["Almacenamiento"] or not specs["RAM"]:
        r_fb, s_fb = extract_lowest_ram_storage(full_text)
        specs["RAM"] = specs["RAM"] or r_fb
        specs["Almacenamiento"] = specs["Almacenamiento"] or s_fb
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


def fetch_gsmarena_specs(session: requests.Session, phone_title: str) -> dict[str, str]:
    """Prioridad 2: Completa desde GSMArena solo los campos que no estaban en la tienda."""
    query = normalize_phone_query(phone_title)
    cache_key = f"gsm:{query.lower()}"
    if not query:
        return {}
    if cache_key in SPEC_CACHE:
        return SPEC_CACHE[cache_key]

    headers = {**SPEC_SITE_HEADERS, "Referer": "https://www.gsmarena.com/"}
    time.sleep(EXTERNAL_SPEC_DELAY)
    search_soup = fetch_soup(
        session,
        f"https://www.gsmarena.com/res.php3?sSearch={quote_plus(query)}",
        custom_headers=headers,
    )
    first_link = search_soup.select_one("div.makers ul li a[href$='.php']") if search_soup else None
    if not first_link:
        short_q = " ".join(query.split()[:3])
        if short_q and short_q.lower() != query.lower():
            time.sleep(EXTERNAL_SPEC_DELAY)
            search_soup = fetch_soup(
                session,
                f"https://www.gsmarena.com/res.php3?sSearch={quote_plus(short_q)}",
                custom_headers=headers,
            )
            first_link = search_soup.select_one("div.makers ul li a[href$='.php']") if search_soup else None

    if not first_link:
        SPEC_CACHE[cache_key] = {}
        return {}

    device_url = urljoin("https://www.gsmarena.com/", first_link.get("href", ""))
    time.sleep(EXTERNAL_SPEC_DELAY)
    soup = fetch_soup(session, device_url, custom_headers=headers)
    if not soup:
        SPEC_CACHE[cache_key] = {}
        return {}

    def spec_text(data_spec: str) -> str:
        el = soup.select_one(f"[data-spec='{data_spec}']")
        return clean_text(el.get_text(" ", strip=True)) if el else ""

    disp_size = spec_text("displaysize").split(",")[0].strip()
    disp_type = spec_text("displaytype").split(",")[0].strip()
    pantalla = " · ".join(p for p in [disp_size, disp_type] if p)

    internal_raw = spec_text("internalmemory")
    almacenamiento = ""
    ram = ""
    combos = re.findall(r"(\d+)\s*(GB|TB)\s+(\d+)\s*GB\s*RAM", internal_raw, re.IGNORECASE)
    if combos:
        lowest = min(combos, key=lambda c: (int(c[0]) * (1024 if c[1].upper() == "TB" else 1), int(c[2])))
        almacenamiento = f"{lowest[0]} {lowest[1].upper()}"
        ram = f"{lowest[2]} GB"
    elif internal_raw:
        ram, almacenamiento = extract_lowest_ram_storage(internal_raw)

    bat_match = re.search(r"(\d{3,5}\s*mAh)", spec_text("batsize"), re.IGNORECASE)
    bateria = bat_match.group(1) if bat_match else ""

    cam_raw = spec_text("cam1modules")
    mp_list = re.findall(r"\d+(?:\.\d+)?\s*MP", cam_raw, re.IGNORECASE)
    camara = " + ".join(mp_list[:3]) if mp_list else (cam_raw.split(",")[0].strip() if cam_raw else "")

    dim_match = re.search(r"(\d+(?:\.\d+)?\s*x\s*\d+(?:\.\d+)?\s*x\s*\d+(?:\.\d+)?\s*mm)", spec_text("dimensions"), re.IGNORECASE)
    dimensiones = dim_match.group(1) if dim_match else ""

    parsed = {
        "Pantalla": pantalla,
        "Almacenamiento": almacenamiento,
        "RAM": ram,
        "Batería": bateria,
        "Cámara": camara,
        "Dimensiones": dimensiones,
    }
    SPEC_CACHE[cache_key] = parsed
    return parsed


def build_phone_specs_string(session: requests.Session, title: str, prod_url: str) -> str:
    keys = ["Pantalla", "Almacenamiento", "RAM", "Batería", "Cámara", "Dimensiones"]
    # Prioridad 1: Página del producto
    merged = scrape_phone_product_page(session, prod_url, title)

    # Prioridad 2: GSMArena solo si falta al menos una especificación
    if not all(merged.get(k) for k in keys):
        gsm_specs = fetch_gsmarena_specs(session, title)
        for k in keys:
            if not merged.get(k) and gsm_specs.get(k):
                merged[k] = gsm_specs[k]

    return format_six_specs(keys, merged)


# ---------------------------------------------------------------------------
# 2. LAPTOPS -> Prioridad 1: Página producto | Prioridad 2: LaptopMedia
# ---------------------------------------------------------------------------

def normalize_laptop_query(title: str) -> str:
    q = clean_text(title)
    q = re.sub(r"^(laptop|port[aá]til|notebook|computador[a]?)\s+", "", q, flags=re.IGNORECASE)
    q = re.split(
        r"\b(?:\d+\s*gb|\d+\s*tb|ssd\b|hdd\b|ram\b|freedos\b|windows\b|win\s*11|15\.6|14\.0|16\.0|fhd\b|ips\b|core\s*i\d|ryzen\s*\d|ultra\s*\d|rtx\s*\d+|gtx\s*\d+)\b",
        q,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    q = re.sub(r"[()|/,-]+", " ", q)
    return clean_text(q)


def extract_laptop_specs_from_text(text: str) -> dict[str, str]:
    specs = {
        "Procesador": "",
        "Gráficos": "",
        "RAM": "",
        "Almacenamiento": "",
        "Pantalla": "",
        "Peso / Batería": "",
    }
    clean = clean_text(text)

    m_cpu = re.search(
        r"((?:Intel\s+Core\s+(?:Ultra\s+\d|i[3579])[-\sA-Z0-9]*|AMD\s+Ryzen\s+[3579]\s*[0-9A-Z-]+|Intel\s+(?:Celeron|Pentium|N\d{3})[-\sA-Z0-9]*|Apple\s+M[1-4](?:\s+(?:Pro|Max))?))",
        clean,
        re.IGNORECASE,
    )
    if m_cpu:
        specs["Procesador"] = clean_text(m_cpu.group(1))

    m_gpu = re.search(
        r"((?:NVIDIA\s+)?(?:GeForce\s+)?(?:RTX|GTX)\s*\d{4}(?:\s*Ti|\s*Super)?(?:\s*\d+\s*GB)?|AMD\s+Radeon(?:\s+Graphics|\s+\d+M)?|Intel\s+(?:Iris\s+Xe|Arc|UHD)(?:\s+Graphics)?)",
        clean,
        re.IGNORECASE,
    )
    if m_gpu:
        specs["Gráficos"] = clean_text(m_gpu.group(1))

    m_ram = re.search(r"(\d{1,3}\s*GB\s*(?:DDR[45]X?\s*)?(?:RAM)?)", clean, re.IGNORECASE)
    if m_ram and int(re.search(r"\d+", m_ram.group(1)).group()) <= 64:
        specs["RAM"] = clean_text(m_ram.group(1))

    m_ssd = re.search(r"((?:128|256|512)\s*GB\s*(?:SSD|NVMe|M\.2)?|[124]\s*TB\s*(?:SSD|NVMe|M\.2)?)", clean, re.IGNORECASE)
    if m_ssd:
        specs["Almacenamiento"] = clean_text(m_ssd.group(1))

    m_scr = re.search(r"(\d{2}(?:\.\d)?\s*(?:\"|pulgadas)\s*(?:FHD|QHD|WUXGA|UHD|HD|OLED|IPS)?(?:\s*\d{2,3}\s*Hz)?)", clean, re.IGNORECASE)
    if m_scr:
        specs["Pantalla"] = clean_text(m_scr.group(1))

    m_bat = re.search(r"(\d+(?:\.\d+)?\s*kg|\d{2,3}\s*Wh)", clean, re.IGNORECASE)
    if m_bat:
        specs["Peso / Batería"] = clean_text(m_bat.group(1))

    return specs


def scrape_laptop_product_page(session: requests.Session, prod_url: str, title: str, initial_text: str = "") -> dict[str, str]:
    """Prioridad 1: Extrae especificaciones desde el texto/página del producto en la tienda."""
    combined = f"{title} {initial_text}".strip()
    if len(initial_text) < 40 and prod_url:
        time.sleep(DELAY_SECONDS)
        soup = fetch_soup(session, prod_url)
        if soup:
            lines = [
                clean_text(el.get_text(" ", strip=True))
                for el in soup.select("li, p, tr, td")
                if not PROMO_NOISE.search(el.get_text(" ", strip=True))
            ]
            combined = f"{title} {' '.join(lines)}"

    return extract_laptop_specs_from_text(combined)


def fetch_laptopmedia_specs(session: requests.Session, laptop_title: str) -> dict[str, str]:
    """Prioridad 2: Completa desde LaptopMedia solo los campos que no estaban en la tienda."""
    query = normalize_laptop_query(laptop_title)
    cache_key = f"lm:{query.lower()}"
    if not query:
        return {}
    if cache_key in SPEC_CACHE:
        return SPEC_CACHE[cache_key]

    headers = {**SPEC_SITE_HEADERS, "Referer": "https://laptopmedia.com/es/specs/"}
    time.sleep(EXTERNAL_SPEC_DELAY)
    search_soup = fetch_soup(
        session,
        f"https://laptopmedia.com/es/specs/?s={quote_plus(query)}",
        custom_headers=headers,
    )
    if not search_soup:
        SPEC_CACHE[cache_key] = {}
        return {}

    first_link = (
        search_soup.select_one("a[href*='laptopmedia.com/es/laptop-specs/']")
        or search_soup.select_one("a[href*='/laptop-specs/']")
        or search_soup.select_one("article h2 a, .post-title a, h3 a")
    )
    if not first_link:
        SPEC_CACHE[cache_key] = {}
        return {}

    spec_url = urljoin("https://laptopmedia.com/es/specs/", first_link.get("href", ""))
    time.sleep(EXTERNAL_SPEC_DELAY)
    soup = fetch_soup(session, spec_url, custom_headers=headers)
    if not soup:
        SPEC_CACHE[cache_key] = {}
        return {}

    raw_map: dict[str, str] = {}
    for row in soup.select("tr, .spec-row, li"):
        cols = row.select("th, td, span, strong")
        if len(cols) >= 2:
            k = clean_text(cols[0].get_text(" ", strip=True)).lower()
            v = clean_text(cols[1].get_text(" ", strip=True))
            if v and len(v) <= 90:
                raw_map[k] = v

    parsed = {
        "Procesador": "",
        "Gráficos": "",
        "RAM": "",
        "Almacenamiento": "",
        "Pantalla": "",
        "Peso / Batería": "",
    }
    for k, v in raw_map.items():
        if not parsed["Procesador"] and any(w in k for w in ("cpu", "procesador")):
            parsed["Procesador"] = v
        elif not parsed["Gráficos"] and any(w in k for w in ("gpu", "gráficos", "graficos", "tarjeta")):
            parsed["Gráficos"] = v
        elif not parsed["RAM"] and ("ram" in k or "memoria" in k):
            parsed["RAM"] = v
        elif not parsed["Almacenamiento"] and any(w in k for w in ("almacenamiento", "ssd", "disco")):
            parsed["Almacenamiento"] = v
        elif not parsed["Pantalla"] and any(w in k for w in ("pantalla", "display")):
            parsed["Pantalla"] = v
        elif not parsed["Peso / Batería"] and any(w in k for w in ("peso", "batería", "bateria")):
            parsed["Peso / Batería"] = v

    SPEC_CACHE[cache_key] = parsed
    return parsed


def build_laptop_specs_string(
    session: requests.Session,
    title: str,
    prod_url: str,
    local_text: str = "",
) -> str:
    keys = ["Procesador", "Gráficos", "RAM", "Almacenamiento", "Pantalla", "Peso / Batería"]
    # Prioridad 1: Página del producto
    merged = scrape_laptop_product_page(session, prod_url, title, local_text)

    # Prioridad 2: LaptopMedia solo para los campos que quedaron vacíos
    if not all(merged.get(k) for k in keys):
        lm_specs = fetch_laptopmedia_specs(session, title)
        for k in keys:
            if not merged.get(k) and lm_specs.get(k):
                merged[k] = lm_specs[k]

    return format_six_specs(keys, merged)


# ---------------------------------------------------------------------------
# 3. TELEVISORES -> Prioridad 1: Página producto | Prioridad 2: DisplaySpecifications
# ---------------------------------------------------------------------------

def normalize_tv_query(title: str) -> str:
    q = clean_text(title)
    q = re.sub(r"^(televisor|smart\s*tv|tv)\s+", "", q, flags=re.IGNORECASE)
    q = re.sub(r"\b\d{2}\s*(?:pulgadas|\")\b", "", q, flags=re.IGNORECASE)
    q = re.sub(r"[()|/,-]+", " ", q)
    return clean_text(q)


def extract_tv_specs_from_text(text: str) -> dict[str, str]:
    specs = {
        "Pantalla": "",
        "Resolución": "",
        "Panel / Tasa": "",
        "HDR": "",
        "Audio": "",
        "Conectividad": "",
    }
    clean = clean_text(text)

    m_size = re.search(r"(\d{2,3}\s*(?:pulgadas|\"))", clean, re.IGNORECASE)
    if m_size:
        specs["Pantalla"] = m_size.group(1)

    m_res = re.search(r"(4K\s*UHD|3840\s*x\s*2160|Full\s*HD|1920\s*x\s*1080|HD\s*Ready|1366\s*x\s*768|8K)", clean, re.IGNORECASE)
    if m_res:
        specs["Resolución"] = m_res.group(1)

    m_panel = re.search(r"((?:QLED|OLED|Mini\s*LED|NanoCell|LED)(?:\s*\d{2,3}\s*Hz)?)", clean, re.IGNORECASE)
    if m_panel:
        specs["Panel / Tasa"] = m_panel.group(1)

    m_hdr = re.search(r"(Dolby\s*Vision|HDR10\+|HDR10|HLG|HDR)", clean, re.IGNORECASE)
    if m_hdr:
        specs["HDR"] = m_hdr.group(1)

    m_aud = re.search(r"(Dolby\s*Atmos|Dolby\s*Audio|\d{2}\s*W)", clean, re.IGNORECASE)
    if m_aud:
        specs["Audio"] = m_aud.group(1)

    if re.search(r"hdmi|wifi|bluetooth", clean, re.IGNORECASE):
        specs["Conectividad"] = "HDMI · USB · Wi-Fi · Bluetooth"

    return specs


def fetch_displayspecifications_specs(session: requests.Session, tv_title: str) -> dict[str, str]:
    """Prioridad 2: Completa desde DisplaySpecifications solo los campos faltantes."""
    query = normalize_tv_query(tv_title)
    cache_key = f"ds:{query.lower()}"
    if not query:
        return {}
    if cache_key in SPEC_CACHE:
        return SPEC_CACHE[cache_key]

    headers = {**SPEC_SITE_HEADERS, "Referer": "https://www.displayspecifications.com/es"}
    time.sleep(EXTERNAL_SPEC_DELAY)
    search_soup = fetch_soup(
        session,
        f"https://www.displayspecifications.com/es/model-search/{quote_plus(query)}",
        custom_headers=headers,
    )
    if not search_soup:
        SPEC_CACHE[cache_key] = {}
        return {}

    first_link = search_soup.select_one("a[href*='/es/model/']")
    if not first_link:
        SPEC_CACHE[cache_key] = {}
        return {}

    tv_url = urljoin("https://www.displayspecifications.com", first_link.get("href", ""))
    time.sleep(EXTERNAL_SPEC_DELAY)
    soup = fetch_soup(session, tv_url, custom_headers=headers)
    if not soup:
        SPEC_CACHE[cache_key] = {}
        return {}

    raw_map: dict[str, str] = {}
    for row in soup.select("table.model-information-table tr"):
        tds = row.select("td")
        if len(tds) >= 2:
            k = clean_text(tds[0].get_text(" ", strip=True)).lower()
            v = clean_text(tds[1].get_text(" ", strip=True))
            if v and len(v) <= 95:
                raw_map[k] = v

    parsed = {
        "Pantalla": "",
        "Resolución": "",
        "Panel / Tasa": "",
        "HDR": "",
        "Audio": "",
        "Conectividad": "",
    }
    for k, v in raw_map.items():
        if not parsed["Pantalla"] and ("diagonal" in k or "tamaño" in k):
            parsed["Pantalla"] = v
        elif not parsed["Resolución"] and "resolución" in k:
            parsed["Resolución"] = v
        elif not parsed["Panel / Tasa"] and any(w in k for w in ("tipo de panel", "frecuencia", "actualización")):
            parsed["Panel / Tasa"] = v
        elif not parsed["HDR"] and "hdr" in k:
            parsed["HDR"] = v
        elif not parsed["Audio"] and any(w in k for w in ("altavoces", "sonido", "audio")):
            parsed["Audio"] = v
        elif not parsed["Conectividad"] and any(w in k for w in ("conectividad", "hdmi")):
            parsed["Conectividad"] = v

    SPEC_CACHE[cache_key] = parsed
    return parsed


def build_tv_specs_string(session: requests.Session, title: str, prod_url: str) -> str:
    keys = ["Pantalla", "Resolución", "Panel / Tasa", "HDR", "Audio", "Conectividad"]
    # Prioridad 1: Página del producto
    time.sleep(DELAY_SECONDS)
    page_soup = fetch_soup(session, prod_url)
    page_text = clean_text(page_soup.get_text(" ", strip=True)) if page_soup else ""
    merged = extract_tv_specs_from_text(f"{title} {page_text}")

    # Prioridad 2: DisplaySpecifications solo si falta algún campo
    if not all(merged.get(k) for k in keys):
        ds_specs = fetch_displayspecifications_specs(session, title)
        for k in keys:
            if not merged.get(k) and ds_specs.get(k):
                merged[k] = ds_specs[k]

    return format_six_specs(keys, merged)


# ---------------------------------------------------------------------------
# SCRAPERS DE PROVEEDORES
# ---------------------------------------------------------------------------

def clean_html_text_without_promo(html_fragment: str) -> str:
    if not html_fragment:
        return ""
    soup = BeautifulSoup(html_fragment, "html.parser")
    lines = []
    for el in soup.select("li, p, tr"):
        txt = clean_text(el.get_text(" ", strip=True))
        if txt and not PROMO_NOISE.search(txt):
            lines.append(txt)
    return " · ".join(lines)


def scrape_shopify_collection(
    session: requests.Session,
    base_url: str,
    collection_handle: str,
    source_tag: str,
    id_prefix: str,
    start_index: int = 1,
    max_price: float | None = None,
    min_price: float | None = None,
    tax_multiplier: float = 1.0,
    extra_fee: float = 0.0,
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
            body_html = prod.get("body_html", "") or ""
            handle = prod.get("handle", "")
            prod_url = f"{base_url.rstrip('/')}/products/{handle}" if handle else base_url

            if prod_url in seen_urls or not is_valid_product(title, prod_url, body_html):
                continue
            seen_urls.add(prod_url)

            images = prod.get("images") or []
            img_url = images[0].get("src", "") if images else ""
            clean_body = clean_html_text_without_promo(body_html)

            print(f"  -> Laptop ({source_tag}): {title} | Pri.1 Tienda -> Pri.2 LaptopMedia")
            specs = build_laptop_specs_string(session, title, prod_url, clean_body)

            results.append(
                {
                    "id": "",
                    "source": source_tag,
                    "name": title,
                    "specs": specs,
                    "price": final_price(raw_price, multiplier=tax_multiplier, extra_fee=extra_fee),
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
    category_type: str,  # "phone" | "tv"
    max_pages: int = 8,
    max_price: float | None = None,
    tax_multiplier: float = 1.0,
    extra_fee: float = 0.0,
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

                if not link_el or not title_el:
                    continue

                prod_url = urljoin(page_url, link_el.get("href", "").strip())
                if not prod_url or prod_url in seen_urls:
                    continue

                title = clean_text(title_el.get_text(" ", strip=True))
                if not is_valid_product(title, prod_url):
                    continue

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

                if category_type == "phone":
                    print(f"  -> Celular ({source_tag}): {title} | Pri.1 Tienda -> Pri.2 GSMArena")
                    specs_text = build_phone_specs_string(session, title, prod_url)
                else:
                    print(f"  -> TV ({source_tag}): {title} | Pri.1 Tienda -> Pri.2 DisplaySpecifications")
                    specs_text = build_tv_specs_string(session, title, prod_url)

                items.append(
                    {
                        "id": "",
                        "source": source_tag,
                        "name": title,
                        "specs": specs_text,
                        "price": final_price(raw_price, multiplier=tax_multiplier, extra_fee=extra_fee),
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
    tax_multiplier: float = 1.15,
    extra_fee: float = 80.0,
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

            print(f"  -> Laptop (pinsoft): {title} | Pri.1 Tienda -> Pri.2 LaptopMedia")
            specs_text = build_laptop_specs_string(session, title, prod_url, "")

            items.append(
                {
                    "id": "",
                    "source": "pinsoft",
                    "name": title,
                    "specs": specs_text,
                    "price": final_price(raw_price, multiplier=tax_multiplier, extra_fee=extra_fee),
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
    session = requests.Session()

    # 1. Pinsoft - Portátiles (+15% IVA + $80) -> Pri.1 Tienda | Pri.2 LaptopMedia
    pinsoft_items = scrape_pinsoft(
        session,
        urls=[
            "https://www.pinsoft.ec/portatiles/c-34",
            "https://www.pinsoft.ec/portatiles/c-34.html",
            "https://www.pinsoft.ec/laptops/c-34.html",
        ],
        max_price=700.0,
        tax_multiplier=PINSOFT_TAX_MULTIPLIER,
        extra_fee=PINSOFT_EXTRA_MARKUP,
    )

    # 2. PlanetaDigitalEC - Portátiles estándar (+$80) -> Pri.1 Tienda | Pri.2 LaptopMedia
    pd_standard_raw = scrape_shopify_collection(
        session,
        base_url="https://planetadigitalec.com",
        collection_handle="laptops",
        source_tag="planeta-digital",
        id_prefix="pd",
        start_index=1,
        max_price=750.0,
        tax_multiplier=PLANETA_TAX_MULTIPLIER,
        extra_fee=PLANETA_EXTRA_MARKUP,
    )
    pd_standard = [p for p in pd_standard_raw if not is_gaming_laptop(p)]
    for idx, item in enumerate(pd_standard, start=1):
        item["id"] = f"pd{idx}"
    if pd_standard:
        pd_standard[0]["badge"] = "#1 más económico"

    # 3. PlanetaDigitalEC - Laptops Gaming (+$80) -> Pri.1 Tienda | Pri.2 LaptopMedia
    pd_gamer = scrape_shopify_collection(
        session,
        base_url="https://planetadigitalec.com",
        collection_handle="laptops-gamers",
        source_tag="planeta-gamer",
        id_prefix="pd",
        start_index=len(pd_standard) + 1,
        tax_multiplier=PLANETA_TAX_MULTIPLIER,
        extra_fee=PLANETA_EXTRA_MARKUP,
    )
    if not pd_gamer:
        all_pd = scrape_shopify_collection(
            session,
            base_url="https://planetadigitalec.com",
            collection_handle="laptops",
            source_tag="planeta-gamer",
            id_prefix="pd",
            start_index=len(pd_standard) + 1,
            tax_multiplier=PLANETA_TAX_MULTIPLIER,
            extra_fee=PLANETA_EXTRA_MARKUP,
        )
        pd_gamer = [p for p in all_pd if is_gaming_laptop(p)]
        for idx, item in enumerate(pd_gamer, start=len(pd_standard) + 1):
            item["id"] = f"pd{idx}"

    # 4. Mundotek - Celulares (+$50) -> Pri.1 Tienda | Pri.2 GSMArena
    mundotek_phones = scrape_woocommerce_category(
        session,
        category_urls=[
            "https://mundotek.com.ec/product-category/telefonos-al-mejor-precio/?orderby=price",
            "https://mundotek.com.ec/categoria-producto/celulares/",
        ],
        source_tag="mundotek",
        id_prefix="m",
        category_type="phone",
        max_price=700.0,
        tax_multiplier=PHONE_TAX_MULTIPLIER,
        extra_fee=PHONE_EXTRA_MARKUP,
    )

    # 5. Alta Gama Store - Celulares (+$50) -> Pri.1 Tienda | Pri.2 GSMArena
    altagama_phones = scrape_woocommerce_category(
        session,
        category_urls=["https://altagamastore.ec/categoria-producto/celulares/"],
        source_tag="alta-gama",
        id_prefix="ag",
        category_type="phone",
        max_price=700.0,
        tax_multiplier=PHONE_TAX_MULTIPLIER,
        extra_fee=PHONE_EXTRA_MARKUP,
    )

    # 6. Mundotek - Televisores (+$80) -> Pri.1 Tienda | Pri.2 DisplaySpecifications
    mundotek_tvs = scrape_woocommerce_category(
        session,
        category_urls=[
            "https://mundotek.com.ec/categoria-producto/televisores/",
            "https://mundotek.com.ec/categoria-producto/tv/",
        ],
        source_tag="mundotek-tv",
        id_prefix="t",
        category_type="tv",
        max_price=700.0,
        tax_multiplier=TV_TAX_MULTIPLIER,
        extra_fee=TV_EXTRA_MARKUP,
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