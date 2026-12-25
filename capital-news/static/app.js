const state = {
  payload: null,
  stockCode: "",
  grade: "",
  channel: "",
  loading: false,
};

const els = {
  todayDate: document.getElementById("todayDate"),
  updatedAt: document.getElementById("updatedAt"),
  refreshBtn: document.getElementById("refreshBtn"),
  statStocks: document.getElementById("statStocks"),
  statNews: document.getElementById("statNews"),
  statHigh: document.getElementById("statHigh"),
  statRaw: document.getElementById("statRaw"),
  banner: document.getElementById("banner"),
  stockList: document.getElementById("stockList"),
  newsList: document.getElementById("newsList"),
  feedHint: document.getElementById("feedHint"),
  disclaimer: document.getElementById("disclaimer"),
  allStocksBtn: document.getElementById("allStocksBtn"),
  gradeFilters: document.getElementById("gradeFilters"),
  channelFilters: document.getElementById("channelFilters"),
  stockForm: document.getElementById("stockForm"),
  stockInput: document.getElementById("stockInput"),
  searchResults: document.getElementById("searchResults"),
  stockMessage: document.getElementById("stockMessage"),
};

function setStockMessage(message) {
  els.stockMessage.textContent = message || "";
}

function hideSearch() {
  els.searchResults.className = "search-results hidden";
  els.searchResults.innerHTML = "";
}

async function saveWatchlist(codes) {
  const response = await fetch("/api/watchlist", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ codes }),
  });
  const payload = await response.json();
  if (!payload.ok) throw new Error(payload.error || "保存自选股失败");
  return payload.codes || [];
}

function currentCodes() {
  return ((state.payload && state.payload.stocks) || []).map((stock) => stock.code);
}

async function addStock(code, name) {
  const codes = currentCodes();
  if (codes.includes(code)) {
    setStockMessage(`${name || code} 已经在列表里`);
    return;
  }
  setStockMessage(`正在加入 ${name || code}…`);
  try {
    await saveWatchlist([...codes, code]);
    hideSearch();
    els.stockInput.value = "";
    setStockMessage(`已加入 ${name || code}`);
    await loadData(true);
  } catch (error) {
    setStockMessage(error.message || "添加失败");
  }
}

async function removeStock(code) {
  const stock = ((state.payload && state.payload.stocks) || []).find((row) => row.code === code);
  try {
    await saveWatchlist(currentCodes().filter((item) => item !== code));
    if (state.stockCode === code) state.stockCode = "";
    setStockMessage(`已移除 ${stock ? stock.name : code}`);
    await loadData(true);
  } catch (error) {
    setStockMessage(error.message || "移除失败");
  }
}

function signed(value, suffix = "") {
  const num = Number(value);
  if (Number.isNaN(num)) return "--";
  const text = `${num > 0 ? "+" : ""}${num.toFixed(2)}${suffix}`;
  return text;
}

function changeClass(value) {
  const num = Number(value);
  if (num > 0) return "change-up";
  if (num < 0) return "change-down";
  return "";
}

function setBanner(message, isError = false) {
  if (!message) {
    els.banner.className = "banner hidden";
    els.banner.textContent = "";
    return;
  }
  els.banner.className = isError ? "banner error" : "banner";
  els.banner.textContent = message;
}

function visibleLinks(item) {
  return (item.links || []).filter((link) => {
    if (state.stockCode && link.code !== state.stockCode) return false;
    if (state.channel && link.channel !== state.channel && link.channel !== "两者") return false;
    return true;
  });
}

function filteredItems() {
  const items = (state.payload && state.payload.items) || [];
  return items.filter((item) => {
    if (state.grade && item.grade !== state.grade) return false;
    return visibleLinks(item).length > 0;
  });
}

function renderStats(payload) {
  const stats = payload.stats || {};
  const grades = stats.grades || {};
  els.todayDate.textContent = payload.date || "--";
  els.updatedAt.textContent = payload.updated_at ? `更新于 ${payload.updated_at}` : "尚未更新";
  els.statStocks.textContent = stats.capital_stocks ?? "--";
  els.statNews.textContent = stats.related_news ?? "--";
  els.statHigh.textContent = `${grades.S || 0} / ${grades.A || 0}`;
  els.statRaw.textContent = stats.raw_news ?? "--";
  els.disclaimer.textContent = payload.disclaimer || els.disclaimer.textContent;
}

function renderStocks(payload) {
  const stocks = payload.stocks || [];
  els.allStocksBtn.classList.toggle("is-active", !state.stockCode);
  if (!stocks.length) {
    els.stockList.innerHTML = `<div class="empty">还没有加入股票。在上方输入代码或名称后添加。</div>`;
    return;
  }
  els.stockList.innerHTML = stocks
    .map((stock) => {
      const active = state.stockCode === stock.code ? "is-active" : "";
      const faces = (stock.faces || []).slice(0, 4).join(" · ") || "待补充关注面";
      return `
        <div class="stock-row">
          <button type="button" class="stock-card ${active}" data-code="${stock.code}">
            <div class="stock-top">
              <div>
                <div class="stock-name">${stock.rank}. ${stock.name}</div>
                <div class="stock-code">${stock.code} · ${stock.industry || "行业待补"}</div>
              </div>
              <div class="inflow">${stock.main_inflow_yi} 亿</div>
            </div>
            <div class="stock-meta">
              <span class="${changeClass(stock.change_pct)}">${signed(stock.change_pct, "%")}</span>
              · 关联 ${stock.news_count || 0} 条
            </div>
            <div class="faces">${faces}</div>
          </button>
          <button type="button" class="remove-btn" data-remove="${stock.code}" aria-label="移除 ${stock.name}">移除</button>
        </div>
      `;
    })
    .join("");
}

function renderNews() {
  const items = filteredItems();
  const stock = ((state.payload && state.payload.stocks) || []).find((row) => row.code === state.stockCode);
  els.feedHint.textContent = stock
    ? `当前只看 ${stock.name} 的关联资讯`
    : "经营点名与情绪传导分开标注";

  if (state.loading && !state.payload) {
    els.newsList.innerHTML = `<div class="skeleton">正在拉取我的股票和相关新闻…</div>`;
    return;
  }
  if (state.payload && !(state.payload.stocks || []).length) {
    els.newsList.innerHTML = `<div class="empty">先在左侧添加你自己的股票，页面才会按这些股票筛选当天新闻。</div>`;
    return;
  }
  if (!items.length) {
    els.newsList.innerHTML = `<div class="empty">当前筛选下没有关联资讯。可以换一只股票，或放宽等级和通道。</div>`;
    return;
  }

  els.newsList.innerHTML = items
    .map((item) => {
      const links = visibleLinks(item);
      const sources = (item.sources || []).join(" · ");
      return `
        <article class="news-card">
          <div class="news-top">
            <div class="tag-row">
              <span class="grade grade-${item.grade}">${item.grade}</span>
              <span class="tag">${item.kind || "快讯"}</span>
              ${(item.subjects || []).slice(0, 3).map((subject) => `<span class="tag">${subject}</span>`).join("")}
            </div>
            <div class="meta">${item.time || ""}</div>
          </div>
          <h3><a href="${item.url || "#"}" target="_blank" rel="noreferrer">${item.title || "未命名资讯"}</a></h3>
          <p class="summary">${item.summary || ""}</p>
          <p class="meta">来源：${sources}</p>
          <div class="news-links">
            ${links
              .map(
                (link) => `
                  <div class="link-chip">
                    <strong>${link.name} ${link.code}</strong>
                    <span class="channel">${link.channel}</span>
                    <span class="grade grade-${link.grade}">${link.grade}</span>
                    <p class="reason">${link.reason}</p>
                  </div>
                `
              )
              .join("")}
          </div>
        </article>
      `;
    })
    .join("");
}

function render() {
  if (!state.payload) {
    renderNews();
    return;
  }
  renderStats(state.payload);
  renderStocks(state.payload);
  renderNews();
}

async function loadData(force = false) {
  state.loading = true;
  els.refreshBtn.disabled = true;
  setBanner(force ? "正在重新拉取当日数据…" : "正在获取我的股票和相关新闻…");
  renderNews();
  try {
    const response = await fetch(`/api/today${force ? "?refresh=1" : ""}`);
    const payload = await response.json();
    if (!payload.ok) {
      throw new Error(payload.error || "数据获取失败");
    }
    state.payload = payload;
    const sourceBits = Object.entries((payload.stats && payload.stats.sources) || {})
      .map(([name, count]) => `${name} ${count}`)
      .join("，");
    const extra = payload.errors && payload.errors.length ? ` 部分来源未完成：${payload.errors.join("；")}` : "";
    setBanner(`已汇总当日资讯。${sourceBits}。${extra}`.trim());
    render();
  } catch (error) {
    setBanner(error.message || "页面数据获取失败，请稍后重试。", true);
    if (!state.payload) {
      els.newsList.innerHTML = `<div class="empty">今日数据暂时没有取到。</div>`;
    }
  } finally {
    state.loading = false;
    els.refreshBtn.disabled = false;
  }
}

els.refreshBtn.addEventListener("click", () => loadData(true));
els.allStocksBtn.addEventListener("click", () => {
  state.stockCode = "";
  render();
});
els.stockList.addEventListener("click", (event) => {
  const remove = event.target.closest("[data-remove]");
  if (remove) {
    removeStock(remove.dataset.remove || "");
    return;
  }
  const button = event.target.closest("[data-code]");
  if (!button) return;
  state.stockCode = button.dataset.code || "";
  render();
});
els.stockForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const keyword = els.stockInput.value.trim();
  if (!keyword) {
    setStockMessage("请输入股票代码或名称");
    return;
  }
  setStockMessage("正在查找股票…");
  try {
    const response = await fetch(`/api/stocks/search?q=${encodeURIComponent(keyword)}`);
    const payload = await response.json();
    if (!payload.ok) throw new Error(payload.error || "股票搜索失败");
    const results = payload.results || [];
    if (!results.length) {
      hideSearch();
      setStockMessage("没有找到这只股票，请检查代码或名称");
      return;
    }
    const exact = results.find((row) => row.code === keyword || row.name === keyword);
    if (exact || results.length === 1) {
      const chosen = exact || results[0];
      await addStock(chosen.code, chosen.name);
      return;
    }
    els.searchResults.className = "search-results";
    els.searchResults.innerHTML = results
      .map(
        (row) =>
          `<button type="button" data-add="${row.code}" data-name="${row.name}">${row.name} ${row.code}${row.market ? " · " + row.market : ""}</button>`
      )
      .join("");
    setStockMessage("找到多只股票，请选择要加入的一只");
  } catch (error) {
    setStockMessage(error.message || "股票搜索失败");
  }
});
els.searchResults.addEventListener("click", (event) => {
  const button = event.target.closest("[data-add]");
  if (!button) return;
  addStock(button.dataset.add || "", button.dataset.name || "");
});
els.gradeFilters.addEventListener("click", (event) => {
  const button = event.target.closest("[data-grade]");
  if (!button) return;
  state.grade = button.dataset.grade || "";
  [...els.gradeFilters.querySelectorAll("button")].forEach((node) => {
    node.classList.toggle("is-active", node === button);
  });
  renderNews();
});
els.channelFilters.addEventListener("click", (event) => {
  const button = event.target.closest("[data-channel]");
  if (!button) return;
  state.channel = button.dataset.channel || "";
  [...els.channelFilters.querySelectorAll("button")].forEach((node) => {
    node.classList.toggle("is-active", node === button);
  });
  renderNews();
});

loadData(false);
setInterval(() => loadData(false), 60000);
