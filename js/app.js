(function () {
  const cfg = window.APP_CONFIG;
  const products = Array.isArray(window.catalogProducts) ? window.catalogProducts : [];
  const isHome = document.body.dataset.page === "home";

  const searchInput = document.getElementById("searchInput");
  const searchSubmit = document.getElementById("searchSubmit");
  const headerCategory = document.getElementById("headerCategory");
  const suggestions = document.getElementById("searchSuggestions");
  const grid = document.getElementById("productGrid");
  const resultCount = document.getElementById("resultCount");
  const emptyState = document.getElementById("emptyState");
  const sortSelect = document.getElementById("sortSelect");
  const priceFilter = document.getElementById("priceFilter");

  let selectedCategory = document.body.dataset.category || "all";

  const categoryPages = {
    all: "computadoras.html",
    computers: "computadoras.html",
    phones: "celulares.html",
    tvs: "televisores.html",
    "gaming-laptops": "laptops-gamers.html"
  };

  const money = value =>
    `$${Number(value).toLocaleString("en-US", {
      minimumFractionDigits: Number.isInteger(value) ? 0 : 2,
      maximumFractionDigits: 2
    })}`;

  const cardPrice = product =>
    Math.round(Number(product.price) * cfg.cardFeeMultiplier * 100) / 100;

  const escapeHtml = value =>
    String(value).replace(/[&<>"']/g, ch => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;"
    }[ch]));

  const genericSpecs = /^(consulta disponibilidad|cotizaci[oó]n por whatsapp|precio final|equipo tecnol[oó]gico|rendimiento confiable|smartphone|smart tv|imagen de alta definici[oó]n|computadora|celular|televisor)$/i;
  const genericSpecLabels = /^(marca|modelo|categor[ií]a|tipo de producto|disponibilidad)\s*:/i;
  const specSplitRegex = new RegExp("\\s*(?:·|\\||;|\\r?\\n|(?<!\\d),)\\s*");

  const normalizeSpec = value =>
    String(value)
      .replace(/\s+/g, " ")
      .replace(/\s*:\s*/g, ": ")
      .trim()
      .replace(/^[|;,. -]+|[|;,. -]+$/g, "");

  const specificSpecs = product =>
    String(product.specs || "")
      .split(specSplitRegex)
      .map(normalizeSpec)
      .filter((spec, index, all) => {
        if (!spec || genericSpecs.test(spec) || genericSpecLabels.test(spec)) return false;
        const key = spec.toLowerCase().replace(/\W/g, "");
        return all.findIndex(item => item.toLowerCase().replace(/\W/g, "") === key) === index;
      })
      .slice(0, 6);

  const isGamingProduct = p =>
    p.source === "planeta-gamer" ||
    (p.source === "planeta-digital" &&
      /\b(rtx|gtx|nvidia|gaming|gamer|victus|loq|legion|rog|tuf|nitro|predator|katana|cyborg|stealth|omen|alienware|claw)\b/i.test(
        p.name
      ));

  const getSources = category =>
    (cfg.categories[category] || cfg.categories.all).sources;

  function matchesCategory(product, catKey) {
    if (catKey === "gaming-laptops") {
      return isGamingProduct(product);
    }
    const sources = getSources(catKey);
    return sources.includes(product.source);
  }

  function formatProductTitle(name) {
    const acronyms = {
      acer: "Acer", amd: "AMD", android: "Android", asus: "ASUS", dell: "Dell", env: "ENV",
      freedos: "FreeDOS", fhd: "FHD", google: "Google", hd: "HD", ideapad: "IdeaPad",
      hp: "HP", huawei: "Huawei", infinix: "Infinix", indurama: "Indurama",
      lenovo: "Lenovo", lg: "LG", logic: "Logic", lpddr5: "LPDDR5",
      miniled: "MiniLED", msi: "MSI", nvme: "NVMe", nvidia: "NVIDIA", oled: "OLED",
      oppo: "OPPO", philips: "Philips", qled: "QLED", rca: "RCA",
      rtx: "RTX", samsung: "Samsung", ssd: "SSD", ram: "RAM", vivobook: "VivoBook",
      tcl: "TCL", tecno: "Tecno", tv: "TV", tizen: "Tizen", uhd: "UHD",
      vidaa: "VIDAA", webos: "webOS"
    };

    const cleaned = String(name)
      .replace(/\u00a0/g, " ")
      .replace(/\s+/g, " ")
      .replace(/\s+([,.)])/g, "$1")
      .replace(/,(\S)/g, ", $1")
      .replace(/(\d+(?:[.,]\d+)?)\s*pulg(?:adas?)?/gi, "$1 pulgadas")
      .trim();

    const titleCase = cleaned
      .toLocaleLowerCase("es")
      .replace(/(^|[\s(/-])([a-záéíóúñ])/g, (_, prefix, letter) => prefix + letter.toLocaleUpperCase("es"));

    return titleCase
      .replace(/\b[\wáéíóúñ]+\b/gi, word => acronyms[word.toLowerCase()] || word)
      .replace(/\b(\d+)\s*(gb|tb)\b/gi, (_, size, unit) => `${size} ${unit.toUpperCase()}`)
      .replace(/\b(\d+)(\.\d+)?\s*(hz)\b/gi, (_, size, decimal = "", unit) => `${size}${decimal} ${unit.toUpperCase()}`)
      .replace(/\b(i[3579])\b/gi, value => value.toLowerCase())
      .replace(/\b(\d+)(hs|hx|va|th|u|w)\b/gi, (_, model, suffix) => `${model}${suffix.toUpperCase()}`)
      .replace(/\b(4k|5g|wifi|wi-fi)\b/gi, value => value.toUpperCase().replace("WI-FI", "Wi-Fi").replace("WIFI", "Wi-Fi"));
  }

  function brandModel(name) {
    return String(name)
      .replace(/^cod\.?\s*[\w:-]+\s*/i, "")
      .replace(/^(laptop|computadora|computador|televisor(?:\s+inteligente)?|smart\s+tv|tv)\s+/i, "")
      .replace(/^kit\s+(?:fotográfico|fotografico)(?:\s+del?)?\s+/i, "")
      .replace(/^kit\s+/i, "")
      .split(/\s+(?:\/|\|)\s+/, 1)[0]
      .split(/\s+(?=(?:intel|amd|ryzen|core\s+i\d|celeron|pentium|apple\s+m\d|snapdragon|mediatek|ram\b|\d+\s*(?:gb|tb|ssd|nvme|pulgadas?|["″])))/i, 1)[0]
      .replace(/\s+\$[\d.,]+.*$/i, "")
      .replace(/\s+(?:w11|windows\s+\d+|freedos|sin\s+sistema|android|google\s+tv|smart\s+tv).*$/i, "")
      .replace(/\s{2,}/g, " ")
      .trim();
  }

  function televisionTitle(product) {
    const rawDetails = `${product.name} ${product.specs} ${product.url}`
      .replace(/\u00a0/g, " ")
      .replace(/%e2%80%b3/gi, " pulgadas");
    const fullBase = formatProductTitle(
      brandModel(product.name)
        .replace(/%e2%80%b3/gi, " pulgadas")
        .replace(/\s+(?:smart\s+)?tv$/i, "")
        .replace(/\s+televisor$/i, "")
    );
    const shortBase = fullBase.replace(/\s+\d{2,3}(?:[.,]\d)?[\s-]*(?:pulg(?:adas?)?|["″»]).*$/i, "").trim();
    const base = shortBase || fullBase;
    const titleDetails = [];

    const size =
      rawDetails.match(/\b(\d{2,3}(?:[.,]\d)?)[\s-]*(?:pulg(?:adas?)?|["″»])/i) ||
      rawDetails.match(/\bRCA[-\s]+(\d{2,3})\s+HDRC\b/i);
    if (size) titleDetails.push(`${size[1].replace(",", ".")} pulgadas`);

    const panel = rawDetails.match(/\b(mini[\s-]?led|qd[\s-]?mini[\s-]?led|qled|oled|nano\s*cell|nanocell|led)\b/i);
    const resolution = rawDetails.match(/\b(4k|uhd|fhd|full\s+hd|hd)\b/i);
    if (panel || resolution) {
      const panelName = panel
        ? formatProductTitle(panel[0].replace(/mini[\s-]?led/i, "MiniLED").replace(/nano\s*cell|nanocell/i, "NanoCell"))
        : "";
      const resolutionName = resolution ? formatProductTitle(resolution[0]) : "";
      const display =
        panelName && resolutionName
          ? panelName.toLowerCase() === "led"
            ? resolutionName
            : `${panelName} ${resolutionName}`
          : panelName || resolutionName;
      if (display && !titleDetails.some(d => d.toLowerCase() === display.toLowerCase())) {
        titleDetails.push(display);
      }
    }

    const platform = rawDetails.match(/\b(google\s+tv|android(?:\s+\d+)?|tizen|vidaa|webos)\b/i);
    if (platform) {
      titleDetails.push(/android/i.test(platform[0]) ? "Android TV" : formatProductTitle(platform[0]));
    }

    const added = titleDetails.filter(d => !base.toLowerCase().includes(d.toLowerCase()));
    return added.length ? `${base} — ${added.join(" · ")}` : base;
  }

  const displayName = product =>
    product.source === "mundotek-tv"
      ? televisionTitle(product)
      : formatProductTitle(isGamingProduct(product) ? product.name : brandModel(product.name));

  function whatsappUrl(product) {
    const msg = `Hola ${cfg.brandName}, deseo cotizar el producto: ${displayName(product)}. Precio final: ${money(product.price)}.`;
    return `https://wa.me/${cfg.whatsapp}?text=${encodeURIComponent(msg)}`;
  }

  function productArt(product) {
    const rawRemote = String(product.image_remote || "").trim();
    const rawImage = String(product.image || "").trim();
    const remoteImage = escapeHtml(rawRemote || rawImage);
    const localImage = escapeHtml(rawImage || rawRemote);
    const alt = escapeHtml(displayName(product));
    if (!localImage) {
      return `<span class="image-fallback">${alt}</span>`;
    }
    return `
      <img class="product-photo" src="${localImage}" alt="${alt}" loading="lazy"
           onerror="if(this.dataset.fallback||!this.dataset.remote||this.dataset.remote===this.getAttribute('src')){this.classList.add('image-error');this.closest('.product-image').querySelector('.image-fallback').hidden=false}else{this.dataset.fallback='1';this.src=this.dataset.remote}"
           data-remote="${remoteImage}">
      <span class="image-fallback" hidden>${alt}</span>
    `;
  }

  function productCard(product) {
    const specsMarkup = specificSpecs(product)
      .map(spec => `<li>${escapeHtml(spec)}</li>`)
      .join("");
    const featuredClass = product.badge === "#1 más económico" ? "featured" : "";

    return `
      <article class="product-card ${featuredClass}">
        <div class="product-image">${productArt(product)}</div>
        <h3>${escapeHtml(displayName(product))}</h3>
        <ul class="specs" aria-label="Características principales">${specsMarkup}</ul>
        <div class="price-options">
          <div class="price-option card-price">
            <strong>Tarjeta de crédito</strong>
            <b>${money(cardPrice(product))}</b>
          </div>
          <div class="price-option direct-price">
            <strong>Efectivo/Transferencia</strong>
            <b>${money(product.price)}</b>
          </div>
        </div>
        <a class="quote-btn quote-full" href="${whatsappUrl(product)}" target="_blank" rel="noopener">
          Cotizar este producto
        </a>
      </article>
    `;
  }

  function updateCategoryHeader(catKey) {
    const meta = cfg.categories[catKey] || cfg.categories.all;
    const catalogTitle = document.getElementById("catalogTitle");
    const heroEyebrow = document.getElementById("heroEyebrow");
    const heroTitle = document.getElementById("heroTitle");
    const heroSubtitle = document.getElementById("heroSubtitle");
    const taxNote = document.getElementById("taxNote");

    if (catalogTitle) catalogTitle.textContent = meta.title;
    if (heroEyebrow) heroEyebrow.textContent = meta.heroEyebrow;
    if (heroTitle) heroTitle.textContent = meta.heroTitle;
    if (heroSubtitle) heroSubtitle.textContent = meta.heroSubtitle;
    if (taxNote) taxNote.textContent = meta.taxNote;
  }

  function renderProducts() {
    if (!grid) return;
    const query = (searchInput?.value || "").toLowerCase().trim();
    const sort = sortSelect?.value || "price";
    const priceRange = priceFilter?.value || "all";
    const [minPrice, maxPrice] =
      priceRange === "all"
        ? [0, Infinity]
        : priceRange === "601-plus"
        ? [601, Infinity]
        : priceRange.split("-").map(Number);

    const visible = products
      .filter(p =>
        matchesCategory(p, selectedCategory) &&
        p.price >= minPrice &&
        p.price <= maxPrice &&
        `${displayName(p)} ${p.name} ${p.specs}`.toLowerCase().includes(query)
      )
      .sort((a, b) => (sort === "popular" ? a.id.localeCompare(b.id, undefined, { numeric: true }) : a.price - b.price));

    grid.innerHTML = visible.map(productCard).join("");
    if (resultCount) resultCount.textContent = `${visible.length} resultados`;
    if (emptyState) emptyState.style.display = visible.length ? "none" : "block";
  }

  function renderSearchSuggestions() {
    if (!suggestions || !searchInput) return;
    const query = searchInput.value.toLowerCase().trim();
    if (!query) {
      suggestions.innerHTML = "";
      suggestions.classList.remove("is-visible");
      return;
    }

    const matches = products
      .filter(p =>
        matchesCategory(p, selectedCategory) &&
        `${displayName(p)} ${p.name} ${p.specs}`.toLowerCase().includes(query)
      )
      .slice(0, 8);

    suggestions.innerHTML = matches.length
      ? matches
          .map(
            p => `
            <button type="button" class="search-suggestion" data-product-id="${escapeHtml(p.id)}" data-product-source="${escapeHtml(p.source)}">
              <span>${escapeHtml(displayName(p))}</span>
              <strong>${money(p.price)}</strong>
            </button>`
          )
          .join("")
      : `<div class="search-no-results">No encontramos ese producto</div>`;

    suggestions.classList.add("is-visible");
  }

  function targetPageForProduct(product) {
    if (isGamingProduct(product)) return "laptops-gamers.html";
    if (product.source === "pinsoft" || product.source === "planeta-digital") return "computadoras.html";
    if (product.source === "mundotek" || product.source === "alta-gama") return "celulares.html";
    if (product.source === "mundotek-tv") return "televisores.html";
    return "computadoras.html";
  }

  if (searchInput) {
    searchInput.addEventListener("input", () => {
      renderProducts();
      renderSearchSuggestions();
    });

    searchInput.addEventListener("keydown", e => {
      if (e.key === "Enter") {
        e.preventDefault();
        searchSubmit?.click();
      }
    });
  }

  searchSubmit?.addEventListener("click", () => {
    const q = (searchInput?.value || "").trim();
    if (isHome) {
      const dest = categoryPages[selectedCategory] || "computadoras.html";
      const params = new URLSearchParams();
      if (q) params.set("q", q);
      if (selectedCategory === "all") params.set("cat", "all");
      const qs = params.toString();
      window.location.href = qs ? `${dest}?${qs}` : dest;
      return;
    }
    document.getElementById("catalogo")?.scrollIntoView({ behavior: "smooth", block: "start" });
  });

  suggestions?.addEventListener("click", event => {
    const option = event.target.closest("[data-product-id]");
    if (!option) return;
    const product = products.find(
      item => item.id === option.dataset.productId && item.source === option.dataset.productSource
    );
    if (!product) return;

    const name = displayName(product);
    if (isHome) {
      const dest = targetPageForProduct(product);
      window.location.href = `${dest}?q=${encodeURIComponent(name)}`;
      return;
    }

    searchInput.value = name;
    suggestions.classList.remove("is-visible");
    renderProducts();
    document.getElementById("catalogo")?.scrollIntoView({ behavior: "smooth", block: "start" });
  });

  headerCategory?.addEventListener("change", event => {
    selectedCategory = event.target.value;
    if (!isHome) {
      updateCategoryHeader(selectedCategory);
      renderProducts();
    }
    renderSearchSuggestions();
  });

  sortSelect?.addEventListener("change", renderProducts);
  priceFilter?.addEventListener("change", renderProducts);

  document.addEventListener("click", event => {
    if (!event.target.closest(".search-wrap")) {
      suggestions?.classList.remove("is-visible");
    }
  });

  const params = new URLSearchParams(window.location.search);
  const urlCat = params.get("cat");
  const urlQuery = params.get("q");

  if (urlCat && cfg.categories[urlCat]) {
    selectedCategory = urlCat;
    if (headerCategory) headerCategory.value = selectedCategory;
  }
  if (urlQuery && searchInput) {
    searchInput.value = urlQuery;
  }

  if (!isHome) {
    updateCategoryHeader(selectedCategory);
    renderProducts();
  }
})();
