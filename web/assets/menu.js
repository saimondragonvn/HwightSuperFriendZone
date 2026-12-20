"use strict";

(function () {
  const state = {
    branch: "",
    category: "all",
    q: "",
    inStockOnly: false,
    sort: "default",
    brand: {
      name: "MK Shop",
      tagline: "Uy Tín Tạo Nên Thương Hiệu",
      discord_invite_url: "",
      order_channel_url: "",
      ticket_hint: "Mở Ticket trong Discord để đặt hàng nhanh",
    },
    branches: [],
    activeBranch: null,
    categories: [],
    categoryCounts: {},
    stats: { total: 0, in_stock: 0, filtered: 0 },
    allProducts: [],
    activeProduct: null,
    loading: false,
  };

  const els = {
    brandName: document.getElementById("brandName"),
    brandSub: document.getElementById("brandSub"),
    branchWrap: document.getElementById("branchWrap"),
    branchSelect: document.getElementById("branchSelect"),
    searchInput: document.getElementById("searchInput"),
    searchClear: document.getElementById("searchClear"),
    headerCta: document.getElementById("headerCta"),
    heroTitle: document.getElementById("heroTitle"),
    heroDesc: document.getElementById("heroDesc"),
    ticketHintPill: document.getElementById("ticketHintPill"),
    statTotal: document.getElementById("statTotal"),
    statInStock: document.getElementById("statInStock"),
    statWarranty: document.getElementById("statWarranty"),
    categoryPills: document.getElementById("categoryPills"),
    inStockOnly: document.getElementById("inStockOnly"),
    sortSelect: document.getElementById("sortSelect"),
    resultsCount: document.getElementById("resultsCount"),
    resetFiltersBtn: document.getElementById("resetFiltersBtn"),
    productGrid: document.getElementById("productGrid"),
    emptyState: document.getElementById("emptyState"),
    emptyResetBtn: document.getElementById("emptyResetBtn"),
    errorState: document.getElementById("errorState"),
    errorDesc: document.getElementById("errorDesc"),
    retryBtn: document.getElementById("retryBtn"),
    footerBrand: document.getElementById("footerBrand"),
    footerTagline: document.getElementById("footerTagline"),
    modalBackdrop: document.getElementById("modalBackdrop"),
    modalCloseBtn: document.getElementById("modalCloseBtn"),
    modalMetaBadges: document.getElementById("modalMetaBadges"),
    modalMediaWrap: document.getElementById("modalMediaWrap"),
    modalTitle: document.getElementById("modalTitle"),
    modalPrice: document.getElementById("modalPrice"),
    modalPriceSub: document.getElementById("modalPriceSub"),
    modalDesc: document.getElementById("modalDesc"),
    modalSpecs: document.getElementById("modalSpecs"),
    modalTemplate: document.getElementById("modalTemplate"),
    copyInlineBtn: document.getElementById("copyInlineBtn"),
    modalCopyBtn: document.getElementById("modalCopyBtn"),
    modalDiscordBtn: document.getElementById("modalDiscordBtn"),
    toastStack: document.getElementById("toastStack"),
  };

  function safeUrl(url) {
    const raw = String(url || "").trim();
    return raw.startsWith("http://") || raw.startsWith("https://") ? raw : "";
  }

  function stripAccents(str) {
    return String(str || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/đ/g, "d")
      .replace(/Đ/g, "D")
      .toLowerCase()
      .trim();
  }

  function fmtVnd(amount) {
    const n = Number(amount) || 0;
    if (n <= 0) return "";
    return n.toLocaleString("vi-VN") + "đ";
  }

  function showToast(msg, isError) {
    const t = document.createElement("div");
    t.className = "toast" + (isError ? " err" : "");
    t.textContent = msg;
    els.toastStack.appendChild(t);
    setTimeout(() => {
      t.remove();
    }, 3000);
  }

  async function copyToClipboard(text) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        showToast("Đã copy mẫu đặt Ticket! Dán vào Discord để đặt hàng.");
        return;
      }
    } catch (_) {
      // Fallback below
    }
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      showToast("Đã copy mẫu đặt Ticket!");
    } catch (_) {
      showToast("Không thể tự động copy, vui lòng chọn và sao chép thủ công.", true);
    }
  }

  function detectInitialBranch() {
    const m = window.location.pathname.match(/^\/menu\/([^/]+)/i);
    if (m && m[1]) return decodeURIComponent(m[1]).trim();
    const params = new URLSearchParams(window.location.search);
    return (params.get("branch") || "").trim();
  }

  function resolveDiscordOrderUrl() {
    return (
      safeUrl(state.brand.order_channel_url) ||
      safeUrl(state.brand.discord_invite_url) ||
      safeUrl(state.activeBranch && state.activeBranch.order_channel_url) ||
      safeUrl(state.activeBranch && state.activeBranch.discord_invite_url) ||
      ""
    );
  }

  function categoryVisual(category) {
    const low = stripAccents(category);
    if (low.includes("discord") || low.includes("nitro") || low.includes("boost")) {
      return {
        cls: "cat-discord",
        svg: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 12a1 1 0 1 0 0 .01"/><path d="M15 12a1 1 0 1 0 0 .01"/><path d="M7.5 7.5c3.5-1 5.5-1 9 0"/><path d="M7 16.5c3.5 1 6.5 1 10 0"/><path d="M15.5 17c0 1 1.5 3 2 3 1.5 0 2.833-1.667 3.5-3 .667-1.667.5-5.833-1.5-11.5-1.457-1.015-3-1.34-4.5-1.5l-1 2.5"/><path d="M8.5 17c0 1-1.356 3-1.832 3-1.429 0-2.698-1.667-3.333-3-.635-1.667-.476-5.833 1.428-11.5C6.151 4.485 7.545 4.16 9 4l1 2.5"/></svg>',
      };
    }
    if (low.includes("ai") || low.includes("tool") || low.includes("gpt") || low.includes("claude")) {
      return {
        cls: "cat-ai",
        svg: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/><path d="M5 19l.9 2.1L8 22l-2.1.9L5 25"/><path d="M19 4l.7 1.3L21 6l-1.3.7L19 8l-.7-1.3L17 6l1.3-.7L19 4z"/></svg>',
      };
    }
    if (low.includes("media") || low.includes("phim") || low.includes("nhac") || low.includes("stream")) {
      return {
        cls: "cat-media",
        svg: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="14" rx="3"/><polygon points="10 9 15 12 10 15 10 9" fill="currentColor" stroke="none"/></svg>',
      };
    }
    if (low.includes("design") || low.includes("edit") || low.includes("canva") || low.includes("capcut")) {
      return {
        cls: "cat-design",
        svg: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19l7-7 3 3-7 7-3-3z"/><path d="M18 13l-1.5-7.5L2 2l3.5 14.5L13 18l5-5z"/><path d="M2 2l7.586 7.586"/><circle cx="11" cy="11" r="2"/></svg>',
      };
    }
    return {
      cls: "cat-default",
      svg: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z"/><line x1="3" y1="6" x2="21" y2="6"/><path d="M16 10a4 4 0 0 1-8 0"/></svg>',
    };
  }

  function renderSkeletons() {
    const frag = document.createDocumentFragment();
    for (let i = 0; i < 8; i++) {
      const card = document.createElement("div");
      card.className = "skeleton-card";
      card.innerHTML =
        '<div class="skel skel-media"></div>' +
        '<div class="skel skel-line w40"></div>' +
        '<div class="skel skel-line w80"></div>' +
        '<div class="skel skel-line w95"></div>' +
        '<div class="skel skel-box"></div>';
      frag.appendChild(card);
    }
    els.productGrid.replaceChildren(frag);
    els.emptyState.classList.add("hidden");
    els.errorState.classList.add("hidden");
  }

  function renderBrandAndBranches() {
    const brandName = state.brand.name || "MK Shop";
    const tagline = state.brand.tagline || "Uy Tín Tạo Nên Thương Hiệu";
    document.title = "Web Menu · " + brandName;

    els.brandName.textContent = brandName;
    els.brandSub.textContent = tagline;
    els.footerBrand.textContent = brandName;
    els.footerTagline.textContent = tagline;

    if (state.brand.ticket_hint) {
      const span = els.ticketHintPill.querySelector("span:last-child");
      if (span) span.textContent = state.brand.ticket_hint;
    }

    const orderUrl = resolveDiscordOrderUrl();
    if (orderUrl) {
      els.headerCta.href = orderUrl;
      els.headerCta.target = "_blank";
      els.headerCta.onclick = null;
    } else {
      els.headerCta.href = "#";
      els.headerCta.removeAttribute("target");
      els.headerCta.onclick = function (e) {
        e.preventDefault();
        showToast("Mở server Discord của shop và tạo Ticket trong kênh đặt hàng nhé!");
      };
    }

    // Branch switcher only shown when >1 branch exists
    if (Array.isArray(state.branches) && state.branches.length > 1) {
      els.branchWrap.classList.remove("hidden");
      const frag = document.createDocumentFragment();
      state.branches.forEach((br) => {
        const opt = document.createElement("option");
        opt.value = br.slug;
        opt.textContent = "Cơ sở: " + br.name;
        if (state.activeBranch && state.activeBranch.slug === br.slug) {
          opt.selected = true;
        }
        frag.appendChild(opt);
      });
      els.branchSelect.replaceChildren(frag);
    } else {
      els.branchWrap.classList.add("hidden");
    }

    // Hero stats
    els.statTotal.textContent = String(state.stats.total || 0);
    els.statInStock.textContent = String(state.stats.in_stock || 0);
    const warrantied = state.allProducts.filter((p) => p.warranty_display || p.warranty_days > 0).length;
    els.statWarranty.textContent = warrantied > 0 ? warrantied + "/" + (state.stats.total || warrantied) : "1-1";
  }

  function renderCategoryPills() {
    const frag = document.createDocumentFragment();
    const allBtn = document.createElement("button");
    allBtn.type = "button";
    allBtn.className = "cat-pill" + (state.category === "all" ? " active" : "");
    allBtn.setAttribute("role", "tab");
    allBtn.setAttribute("aria-selected", state.category === "all" ? "true" : "false");
    allBtn.textContent = "Tất cả";
    const allCnt = document.createElement("span");
    allCnt.className = "cat-cnt";
    allCnt.textContent = String(state.stats.total || state.allProducts.length);
    allBtn.appendChild(allCnt);
    allBtn.addEventListener("click", () => {
      state.category = "all";
      renderCategoryPills();
      renderProducts();
    });
    frag.appendChild(allBtn);

    state.categories.forEach((cat) => {
      const btn = document.createElement("button");
      const active = state.category === cat;
      btn.type = "button";
      btn.className = "cat-pill" + (active ? " active" : "");
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", active ? "true" : "false");
      btn.textContent = cat;
      const cnt = document.createElement("span");
      cnt.className = "cat-cnt";
      cnt.textContent = String(state.categoryCounts[cat] || 0);
      btn.appendChild(cnt);
      btn.addEventListener("click", () => {
        state.category = cat;
        renderCategoryPills();
        renderProducts();
      });
      frag.appendChild(btn);
    });

    els.categoryPills.replaceChildren(frag);
  }

  function getVisibleProducts() {
    let list = state.allProducts.slice();

    if (state.category !== "all") {
      const targetCat = stripAccents(state.category);
      list = list.filter((p) => stripAccents(p.category) === targetCat);
    }

    if (state.inStockOnly) {
      list = list.filter((p) => p.in_stock);
    }

    if (state.q) {
      const tokens = stripAccents(state.q).split(/\s+/).filter(Boolean);
      if (tokens.length) {
        list = list.filter((p) => {
          const hay = stripAccents(
            [p.name, p.category, p.description, p.badge, p.warranty_display, p.slug, p.price_display].join(" ")
          );
          return tokens.every((tok) => hay.includes(tok));
        });
      }
    }

    if (state.sort === "price_asc") {
      list.sort((a, b) => (a.price || 0) - (b.price || 0));
    } else if (state.sort === "price_desc") {
      list.sort((a, b) => (b.price || 0) - (a.price || 0));
    } else if (state.sort === "name_asc") {
      list.sort((a, b) => a.name.localeCompare(b.name, "vi"));
    }

    return list;
  }

  function buildEmblemFallback(category) {
    const vis = categoryVisual(category);
    const wrap = document.createElement("div");
    wrap.className = "card-emblem-wrap";
    const circle = document.createElement("div");
    circle.className = "card-emblem-circle " + vis.cls;
    circle.innerHTML = vis.svg;
    wrap.appendChild(circle);
    return wrap;
  }

  function buildProductCard(p) {
    const card = document.createElement("article");
    card.className = "product-card" + (p.in_stock ? "" : " is-out");

    // Visual header
    const media = document.createElement("div");
    media.className = "card-media";
    media.addEventListener("click", () => openProductModal(p));

    const imgUrl = safeUrl(p.image_url);
    if (imgUrl) {
      const img = document.createElement("img");
      img.src = imgUrl;
      img.alt = p.name;
      img.loading = "lazy";
      img.addEventListener("error", () => {
        img.remove();
        media.prepend(buildEmblemFallback(p.category));
      });
      media.appendChild(img);
    } else {
      media.appendChild(buildEmblemFallback(p.category));
    }

    const mediaBadges = document.createElement("div");
    mediaBadges.className = "card-media-badges";
    if (p.badge) {
      const bp = document.createElement("span");
      bp.className = "badge-pill";
      bp.textContent = "✦ " + p.badge;
      mediaBadges.appendChild(bp);
    }
    const sp = document.createElement("span");
    sp.className = "status-pill " + (p.in_stock ? "in" : "out");
    const sdot = document.createElement("span");
    sdot.className = "status-dot";
    sp.appendChild(sdot);
    sp.appendChild(document.createTextNode(p.in_stock ? p.stock_status || "Còn hàng" : p.stock_status || "Tạm hết"));
    mediaBadges.appendChild(sp);
    media.appendChild(mediaBadges);

    // Body
    const body = document.createElement("div");
    body.className = "card-body";

    const catEl = document.createElement("div");
    catEl.className = "card-cat";
    catEl.textContent = p.category || "Dịch vụ";

    const titleEl = document.createElement("h3");
    titleEl.className = "card-title";
    titleEl.textContent = p.name;
    titleEl.addEventListener("click", () => openProductModal(p));

    const descEl = document.createElement("p");
    descEl.className = "card-desc";
    descEl.textContent = p.description || "Hỗ trợ kích hoạt nhanh gọn, uy tín qua Ticket Discord.";

    const priceRow = document.createElement("div");
    priceRow.className = "card-price-row";
    const priceMain = document.createElement("span");
    priceMain.className = "card-price mono";
    priceMain.textContent = p.price_display || fmtVnd(p.price) || "Liên hệ";
    priceRow.appendChild(priceMain);

    const vndFmt = fmtVnd(p.price);
    if (vndFmt && vndFmt !== priceMain.textContent) {
      const priceSub = document.createElement("span");
      priceSub.className = "card-price-vnd mono";
      priceSub.textContent = vndFmt;
      priceRow.appendChild(priceSub);
    }

    const metaRow = document.createElement("div");
    metaRow.className = "card-meta-row";
    const warrantyTxt = p.warranty_display || (p.warranty_days > 0 ? "1-1 · " + p.warranty_days + " ngày" : "");
    if (warrantyTxt) {
      const wChip = document.createElement("span");
      wChip.className = "meta-chip warranty";
      wChip.textContent = "🛡️ " + warrantyTxt;
      metaRow.appendChild(wChip);
    }
    if (p.renewal_cycle_days > 0) {
      const rChip = document.createElement("span");
      rChip.className = "meta-chip renewal";
      rChip.textContent = "🔔 Chu kỳ " + p.renewal_cycle_days + " ngày";
      metaRow.appendChild(rChip);
    }

    body.append(catEl, titleEl, descEl, priceRow, metaRow);

    // Actions
    const actions = document.createElement("div");
    actions.className = "card-actions";

    const orderBtn = document.createElement("button");
    orderBtn.type = "button";
    orderBtn.className = "btn " + (p.in_stock ? "btn-brand" : "btn-muted");
    orderBtn.textContent = p.in_stock ? "Đặt hàng ngay" : "Tạm hết · Hỏi kho";
    orderBtn.addEventListener("click", () => openProductModal(p));

    const detailBtn = document.createElement("button");
    detailBtn.type = "button";
    detailBtn.className = "btn btn-secondary";
    detailBtn.textContent = "Chi tiết";
    detailBtn.addEventListener("click", () => openProductModal(p));

    actions.append(orderBtn, detailBtn);

    card.append(media, body, actions);
    return card;
  }

  function renderProducts() {
    const list = getVisibleProducts();
    const hasFilter = state.category !== "all" || state.inStockOnly || Boolean(state.q) || state.sort !== "default";
    els.resetFiltersBtn.classList.toggle("hidden", !hasFilter);

    els.resultsCount.textContent =
      "Hiển thị " + list.length + " / " + (state.stats.total || state.allProducts.length) + " dịch vụ";

    if (!list.length) {
      els.productGrid.replaceChildren();
      els.emptyState.classList.remove("hidden");
      return;
    }

    els.emptyState.classList.add("hidden");
    const frag = document.createDocumentFragment();
    list.forEach((p) => frag.appendChild(buildProductCard(p)));
    els.productGrid.replaceChildren(frag);
  }

  function buildOrderTemplate(p) {
    const branchLabel = state.activeBranch && state.activeBranch.name ? state.activeBranch.name : state.brand.name;
    const warrantyTxt = p.warranty_display || (p.warranty_days > 0 ? p.warranty_days + " ngày" : "Theo chính sách shop");
    const lines = [
      "MẪU ĐẶT HÀNG TICKET — " + branchLabel,
      "• Sản phẩm: " + p.name,
      "• Giá niêm yết: " + (p.price_display || fmtVnd(p.price) || "Liên hệ"),
      "• Bảo hành: " + warrantyTxt,
      "• Số lượng: 1",
      "• Ghi chú / Email nâng cấp: (điền tại đây)",
    ];
    return lines.join("\n");
  }

  function openProductModal(p) {
    state.activeProduct = p;

    // Meta badges
    const badgesFrag = document.createDocumentFragment();
    const catTag = document.createElement("span");
    catTag.className = "meta-chip";
    catTag.textContent = p.category || "Dịch vụ";
    badgesFrag.appendChild(catTag);

    if (p.badge) {
      const bTag = document.createElement("span");
      bTag.className = "badge-pill";
      bTag.textContent = "✦ " + p.badge;
      badgesFrag.appendChild(bTag);
    }

    const stTag = document.createElement("span");
    stTag.className = "status-pill " + (p.in_stock ? "in" : "out");
    const dot = document.createElement("span");
    dot.className = "status-dot";
    stTag.append(dot, document.createTextNode(p.stock_status || (p.in_stock ? "Còn hàng" : "Tạm hết")));
    badgesFrag.appendChild(stTag);
    els.modalMetaBadges.replaceChildren(badgesFrag);

    // Optional image
    const imgUrl = safeUrl(p.image_url);
    if (imgUrl) {
      const img = document.createElement("img");
      img.src = imgUrl;
      img.alt = p.name;
      img.addEventListener("error", () => els.modalMediaWrap.classList.add("hidden"));
      els.modalMediaWrap.replaceChildren(img);
      els.modalMediaWrap.classList.remove("hidden");
    } else {
      els.modalMediaWrap.replaceChildren();
      els.modalMediaWrap.classList.add("hidden");
    }

    els.modalTitle.textContent = p.name;
    els.modalPrice.textContent = p.price_display || fmtVnd(p.price) || "Liên hệ";
    const vndFmt = fmtVnd(p.price);
    if (vndFmt && vndFmt !== els.modalPrice.textContent) {
      els.modalPriceSub.textContent = vndFmt;
      els.modalPriceSub.classList.remove("hidden");
    } else {
      els.modalPriceSub.classList.add("hidden");
    }
    els.modalDesc.textContent = p.description || "Dịch vụ chính hãng, hỗ trợ kích hoạt và bảo hành 1-1 qua Ticket Discord.";

    // Specs
    const specsFrag = document.createDocumentFragment();
    const specs = [
      {
        label: "🛡️ Chính sách bảo hành",
        val: p.warranty_display || (p.warranty_days > 0 ? "1-1 · " + p.warranty_days + " ngày" : "Bảo hành theo gói"),
      },
      {
        label: "🔔 Chu kỳ gia hạn",
        val: p.renewal_cycle_days > 0 ? p.renewal_cycle_days + " ngày (có nhắc tự động)" : "Mua lẻ / Không định kỳ",
      },
      {
        label: "📦 Tình trạng kho",
        val: p.stock_status || (p.in_stock ? "Còn hàng" : "Tạm hết"),
      },
    ];
    specs.forEach((sp) => {
      const box = document.createElement("div");
      box.className = "spec-box";
      const lbl = document.createElement("span");
      lbl.className = "spec-label";
      lbl.textContent = sp.label;
      const val = document.createElement("div");
      val.className = "spec-val";
      val.textContent = sp.val;
      box.append(lbl, val);
      specsFrag.appendChild(box);
    });
    els.modalSpecs.replaceChildren(specsFrag);

    const tpl = buildOrderTemplate(p);
    els.modalTemplate.textContent = tpl;

    const orderUrl = resolveDiscordOrderUrl();
    if (orderUrl) {
      els.modalDiscordBtn.href = orderUrl;
      els.modalDiscordBtn.target = "_blank";
      els.modalDiscordBtn.onclick = null;
      els.modalDiscordBtn.textContent = "Vào Discord Mở Ticket →";
    } else {
      els.modalDiscordBtn.href = "#";
      els.modalDiscordBtn.removeAttribute("target");
      els.modalDiscordBtn.textContent = "Copy mẫu & Vào Discord";
      els.modalDiscordBtn.onclick = function (e) {
        e.preventDefault();
        copyToClipboard(tpl);
      };
    }

    els.modalBackdrop.classList.remove("hidden");
    document.body.style.overflow = "hidden";
    els.modalCloseBtn.focus();
  }

  function closeProductModal() {
    els.modalBackdrop.classList.add("hidden");
    document.body.style.overflow = "";
    state.activeProduct = null;
  }

  async function loadCatalog(branchSlug) {
    state.loading = true;
    renderSkeletons();
    els.resultsCount.textContent = "Đang tải danh mục...";

    const params = new URLSearchParams();
    if (branchSlug) params.set("branch", branchSlug);

    try {
      const url = "/api/public/menu" + (params.toString() ? "?" + params.toString() : "");
      const res = await fetch(url, { headers: { Accept: "application/json" } });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();
      if (!data || data.ok === false) throw new Error((data && data.error) || "Phản hồi không hợp lệ");

      state.brand = Object.assign({}, state.brand, data.brand || {});
      state.branches = Array.isArray(data.branches) ? data.branches : [];
      state.activeBranch = data.active_branch || null;
      state.branch = (state.activeBranch && state.activeBranch.slug) || branchSlug || "";
      state.categories = Array.isArray(data.categories) ? data.categories : [];
      state.categoryCounts = data.category_counts || {};
      state.stats = data.stats || { total: 0, in_stock: 0, filtered: 0 };
      state.allProducts = Array.isArray(data.products) ? data.products : [];

      if (state.category !== "all" && !state.categories.includes(state.category)) {
        state.category = "all";
      }

      els.errorState.classList.add("hidden");
      renderBrandAndBranches();
      renderCategoryPills();
      renderProducts();
    } catch (err) {
      els.productGrid.replaceChildren();
      els.emptyState.classList.add("hidden");
      els.errorDesc.textContent = "Không tải được dữ liệu từ máy chủ (" + String(err.message || err) + ").";
      els.errorState.classList.remove("hidden");
      els.resultsCount.textContent = "Lỗi kết nối";
    } finally {
      state.loading = false;
    }
  }

  function resetFilters() {
    state.category = "all";
    state.q = "";
    state.inStockOnly = false;
    state.sort = "default";
    els.searchInput.value = "";
    els.searchClear.classList.add("hidden");
    els.inStockOnly.checked = false;
    els.sortSelect.value = "default";
    renderCategoryPills();
    renderProducts();
  }

  function bindEvents() {
    els.searchInput.addEventListener("input", () => {
      state.q = els.searchInput.value.trim();
      els.searchClear.classList.toggle("hidden", !state.q);
      renderProducts();
    });

    els.searchClear.addEventListener("click", () => {
      state.q = "";
      els.searchInput.value = "";
      els.searchClear.classList.add("hidden");
      els.searchInput.focus();
      renderProducts();
    });

    els.inStockOnly.addEventListener("change", () => {
      state.inStockOnly = Boolean(els.inStockOnly.checked);
      renderProducts();
    });

    els.sortSelect.addEventListener("change", () => {
      state.sort = els.sortSelect.value || "default";
      renderProducts();
    });

    els.branchSelect.addEventListener("change", () => {
      const nextSlug = els.branchSelect.value;
      if (!nextSlug) return;
      try {
        window.history.pushState({ branch: nextSlug }, "", "/menu/" + encodeURIComponent(nextSlug));
      } catch (_) {}
      loadCatalog(nextSlug);
    });

    els.resetFiltersBtn.addEventListener("click", resetFilters);
    els.emptyResetBtn.addEventListener("click", resetFilters);
    els.retryBtn.addEventListener("click", () => loadCatalog(state.branch));

    els.modalCloseBtn.addEventListener("click", closeProductModal);
    els.modalBackdrop.addEventListener("click", (e) => {
      if (e.target === els.modalBackdrop) closeProductModal();
    });

    const doCopyActive = () => {
      if (!state.activeProduct) return;
      copyToClipboard(buildOrderTemplate(state.activeProduct));
    };
    els.copyInlineBtn.addEventListener("click", doCopyActive);
    els.modalCopyBtn.addEventListener("click", doCopyActive);

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        if (!els.modalBackdrop.classList.contains("hidden")) {
          closeProductModal();
        } else if (document.activeElement === els.searchInput && els.searchInput.value) {
          state.q = "";
          els.searchInput.value = "";
          els.searchClear.classList.add("hidden");
          renderProducts();
        }
        return;
      }

      if (
        e.key === "/" &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey &&
        document.activeElement !== els.searchInput &&
        !["INPUT", "TEXTAREA", "SELECT"].includes((document.activeElement && document.activeElement.tagName) || "") &&
        els.modalBackdrop.classList.contains("hidden")
      ) {
        e.preventDefault();
        els.searchInput.focus();
      }
    });

    window.addEventListener("popstate", () => {
      const slug = detectInitialBranch();
      loadCatalog(slug);
    });
  }

  bindEvents();
  loadCatalog(detectInitialBranch());
})();
