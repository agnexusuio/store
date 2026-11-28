(function () {
  const cfg = window.APP_CONFIG;
  if (!cfg) return;

  const isHome = document.body.dataset.page === "home";
  const currentCat = document.body.dataset.category || "all";
  const homeHref = isHome ? "#" : "index.html";
  const waBase = `https://wa.me/${cfg.whatsapp}`;

  // Barra superior de anuncios
  const announcementHost = document.getElementById("appAnnouncement");
  if (announcementHost) {
    announcementHost.className = "announcement";
    announcementHost.innerHTML = cfg.announcements.map(text => `<span>${text}</span>`).join("");
  }

  // Header con buscador global
  const headerHost = document.getElementById("appHeader");
  if (headerHost) {
    headerHost.className = "header marketplace-header";
    const optionsOrder = ["all", "computers", "gaming-laptops", "phones", "tvs"];
    const optionsMarkup = optionsOrder
      .map(key => `<option value="${key}" ${key === currentCat ? "selected" : ""}>${cfg.categories[key].label}</option>`)
      .join("");

    headerHost.innerHTML = `
      <a class="brand logo-brand" href="${homeHref}">
        <img src="assets/logo.png" alt="${cfg.brandName} - ${cfg.tagline}" class="header-logo">
      </a>
      <div class="search-wrap">
        <label class="market-search" id="searchBox">
          <select id="headerCategory" aria-label="Categoría de búsqueda">${optionsMarkup}</select>
          <input id="searchInput" type="search" placeholder="Buscar marca, modelo o característica..." autocomplete="off">
          <button type="button" id="searchSubmit" aria-label="Buscar">⌕</button>
        </label>
        <div class="search-suggestions" id="searchSuggestions" role="listbox" aria-label="Productos encontrados"></div>
      </div>
      <div class="header-actions">
        <a class="whatsapp-btn" href="${waBase}" target="_blank" rel="noopener">WhatsApp</a>
      </div>
    `;
  }

  // Selector visual de categorías
  const catHost = document.getElementById("appCategorySelector");
  if (catHost) {
    catHost.className = "category-selector";
    if (isHome) catHost.id = "categorias";
    catHost.setAttribute("aria-labelledby", "categoryTitle");

    const cardsMarkup = cfg.categoryCards.map(card => `
      <a class="category-card ${card.id === currentCat ? "is-active" : ""}" href="${card.href}">
        <div class="category-card-copy">
          <span class="category-icon">${card.icon}</span>
          <h3>${card.title}</h3>
          <p>${card.description}</p>
          <span class="category-cta">${card.cta}</span>
        </div>
        <img src="${card.image}" alt="${card.alt}" loading="lazy">
      </a>
    `).join("");

    catHost.innerHTML = `
      <div class="category-selector-heading">
        <div class="eyebrow">Explora por categoría</div>
        <h2 id="categoryTitle">Tecnología elegida para tu estilo de vida</h2>
        <p>Encuentra rápidamente el equipo que necesitas.</p>
      </div>
      <div class="category-cards">${cardsMarkup}</div>
    `;
  }

  // Footer
  const footerHost = document.getElementById("appFooter");
  if (footerHost) {
    footerHost.className = "footer";
    footerHost.innerHTML = `
      <a class="brand logo-brand footer-logo" href="${homeHref}">
        <img src="assets/logo.png" alt="${cfg.brandName}" class="footer-logo-img">
      </a>
      <div class="footer-info">
        <a class="back-home" href="${homeHref}">Volver al inicio ↑</a>
        <p>&copy; 2026 ${cfg.brandName} | ${cfg.tagline}</p>
        <p>
          <a href="mailto:${cfg.email}">${cfg.email}</a> ·
          <a href="${waBase}" target="_blank" rel="noopener">WhatsApp: ${cfg.whatsappDisplay}</a>
        </p>
      </div>
    `;
  }
})();
