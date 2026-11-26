const STORAGE_KEY = "afs.window-desk.v2";
const GAP = 8;
const SNAP_DISTANCE = 14;
const MIN_WIDTH = 280;
const MIN_HEIGHT = 220;
const MAX_Y = 2400;
const MAX_HEIGHT = 1300;
const DEFAULT_MENU_WIDTH = 216;
const MIN_MENU_WIDTH = 148;
const MAX_MENU_WIDTH = 320;
const MENU_WIDTH_STEP = 16;
const PRESETS = {
  watch: { open: ["chart"], focus: "chart" },
  trade: { open: ["order", "depth"], focus: "order" },
};
const GROUPS = {
  TRADE: ["order", "credit", "chart", "depth"],
  ACCOUNT: ["account", "ledger"],
  RESEARCH: ["market", "research", "history"],
  SYSTEM: ["reset"],
};
const mounted = new WeakMap();
const tickerMemory = new WeakMap();

export default function ({ parentElement, data }) {
  mounted.get(parentElement)?.();
  const menu = parentElement.querySelector("[data-afs-dock]");
  if (!menu) return;

  const labels = data.windows;
  const names = Object.keys(labels);
  const defaults = () => ({
    open: ["order", "chart"],
    stack: [...names.filter(name => name !== "order"), "order"],
    boxes: {},
    maximized: null,
    menuCollapsed: true,
    orderMinimized: false,
    menuWidth: DEFAULT_MENU_WIDTH,
  });
  const validNames = value => Array.isArray(value) ? [...new Set(value.filter(name => names.includes(name)))] : [];
  const validBox = box => box && [box.x, box.y, box.w, box.h].every(Number.isFinite);
  const clamp = (value, min, max) => Math.min(Math.max(value, min), max);

  function readLayout(saved) {
    if (!Array.isArray(saved?.open) || !Array.isArray(saved?.stack)) return defaults();
    const stack = validNames(saved.stack);
    return {
      open: validNames(saved.open), stack: [...stack, ...names.filter(name => !stack.includes(name))],
      boxes: Object.fromEntries(names.filter(id => validBox(saved.boxes?.[id])).map(id => [id, saved.boxes[id]])),
      maximized: names.includes(saved.maximized) ? saved.maximized : null,
      menuCollapsed: saved.menuCollapsed !== false,
      orderMinimized: saved.orderMinimized === true,
      menuWidth: Number.isFinite(saved.menuWidth)
        ? clamp(Math.round(saved.menuWidth), MIN_MENU_WIDTH, MAX_MENU_WIDTH) : DEFAULT_MENU_WIDTH,
    };
  }

  let saved;
  try { saved = JSON.parse(localStorage.getItem(STORAGE_KEY)); } catch { /* use defaults */ }
  let custom = readLayout(saved);
  let mode = Object.hasOwn(PRESETS, saved?.mode?.name)
    ? { name: saved.mode.name, layout: readLayout(saved.mode.layout) } : null;
  let layout = mode?.layout ?? custom;

  function syncImageVisibility() {
    const open = layout.open.includes("image");
    if (Boolean(data.showImage) === open) return false;
    if (data.showImage) {
      layout.open.push("image");
      front("image");
    } else {
      layout.open = layout.open.filter(name => name !== "image");
      if (layout.maximized === "image") layout.maximized = null;
    }
    return true;
  }

  if (syncImageVisibility()) storeLayout();
  let canvas;
  let slots = new Map();
  let compact = false;
  let appliedBounds;
  let frame;
  let gesture;
  const controller = new AbortController();
  const { signal } = controller;
  const buttons = new Map();
  const main = document.querySelector('[data-testid="stMain"]');
  const shell = menu.closest(".st-key-afs_workspace");
  const narrowMenu = window.matchMedia("(max-width: 880px)");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const tickerPreferences = tickerMemory.get(parentElement) ?? new Map();
  tickerMemory.set(parentElement, tickerPreferences);
  const tickers = new Map();
  let tickerFrame;
  let lastTickerFrame;
  let mobileMenuOpen = false;
  const status = document.createElement("span");
  status.className = "afs-window-sr";
  status.setAttribute("role", "status");

  function button(text, callback) {
    const el = document.createElement("button");
    el.type = "button";
    el.textContent = text;
    el.addEventListener("click", callback, { signal });
    return el;
  }

  function front(id) {
    if (layout.maximized && layout.maximized !== id) layout.maximized = null;
    layout.stack = [...layout.stack.filter(key => key !== id), id];
  }

  const brand = document.createElement("div");
  brand.className = "afs-brand";
  const wordmark = document.createElement("strong");
  wordmark.textContent = "AFS";
  const subtitle = document.createElement("span");
  subtitle.textContent = "模擬交易所";
  brand.append(wordmark, subtitle);
  menu.setAttribute("role", "navigation");
  menu.setAttribute("aria-label", "AFS 功能選單");
  const list = document.createElement("div");
  list.className = "afs-dock-list";
  list.id = "afs-window-list";
  const more = button("☰", () => {
    if (narrowMenu.matches) mobileMenuOpen = !mobileMenuOpen;
    else {
      layout.menuCollapsed = !layout.menuCollapsed;
      save();
    }
    paintMenu();
  });
  more.className = "afs-dock-more";
  more.setAttribute("aria-label", "視窗選單");
  more.setAttribute("aria-controls", list.id);
  const header = document.createElement("div");
  header.className = "afs-dock-header";
  header.append(brand, more);
  const menuResize = document.createElement("div");
  menuResize.className = "afs-dock-resize";
  menuResize.tabIndex = 0;
  menuResize.title = "拖曳或按左右方向鍵調整選單寬度";
  menuResize.setAttribute("role", "separator");
  menuResize.setAttribute("aria-label", "交易所選單寬度");
  menuResize.setAttribute("aria-orientation", "vertical");
  menuResize.setAttribute("aria-controls", list.id);
  menuResize.setAttribute("aria-valuemin", String(MIN_MENU_WIDTH));
  menuResize.setAttribute("aria-valuemax", String(MAX_MENU_WIDTH));
  menu.replaceChildren(header, list, menuResize, status);

  function applyMenuWidth(width) {
    layout.menuWidth = clamp(Math.round(width), MIN_MENU_WIDTH, MAX_MENU_WIDTH);
    shell?.style.setProperty("--afs-menu-width", layout.menuWidth + "px");
    menuResize.setAttribute("aria-valuenow", String(layout.menuWidth));
  }

  let menuDrag;
  menuResize.addEventListener("pointerdown", event => {
    if (!event.isPrimary || event.button !== 0) return;
    menuResize.setPointerCapture(event.pointerId);
    menuDrag = { id: event.pointerId, x: event.clientX, width: layout.menuWidth };
    menuResize.dataset.dragging = "";
    event.preventDefault();
  }, { signal });
  menuResize.addEventListener("pointermove", event => {
    if (event.pointerId !== menuDrag?.id) return;
    applyMenuWidth(menuDrag.width + event.clientX - menuDrag.x);
  }, { signal });
  function finishMenuDrag(event) {
    if (event.pointerId !== menuDrag?.id) return;
    if (event.type === "pointerup") storeLayout();
    else applyMenuWidth(menuDrag.width);
    menuDrag = undefined;
    delete menuResize.dataset.dragging;
  }
  for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) {
    menuResize.addEventListener(event, finishMenuDrag, { signal });
  }
  menuResize.addEventListener("keydown", event => {
    const widths = {
      ArrowLeft: layout.menuWidth - MENU_WIDTH_STEP,
      ArrowRight: layout.menuWidth + MENU_WIDTH_STEP,
      Home: MIN_MENU_WIDTH,
      End: MAX_MENU_WIDTH,
    };
    if (!Object.hasOwn(widths, event.key)) return;
    event.preventDefault();
    applyMenuWidth(widths[event.key]);
    storeLayout();
  }, { signal });

  function paintMenu() {
    const expanded = narrowMenu.matches ? mobileMenuOpen : !layout.menuCollapsed;
    shell?.toggleAttribute("data-afs-menu-collapsed", layout.menuCollapsed);
    applyMenuWidth(layout.menuWidth);
    menu.toggleAttribute("data-afs-dock-collapsed", !expanded);
    list.hidden = !expanded;
    more.setAttribute("aria-expanded", String(expanded));
    more.title = expanded ? "收合視窗選單" : "展開視窗選單";
    more.textContent = expanded ? "‹" : "☰";
  }
  paintMenu();

  function show(name) {
    if (name === "order") layout.orderMinimized = false;
    if (!layout.open.includes(name)) layout.open.push(name);
    front(name);
    save(`已開啟${labels[name]}`);
    mobileMenuOpen = false;
    paintMenu();
    const slot = slots.get(name);
    const title = slot?.querySelector("[data-afs-title]");
    title?.scrollIntoView({ block: "nearest", inline: "nearest" });
    title?.querySelector(".afs-window-label")?.focus({ preventScroll: true });
  }

  function hide(name) {
    layout.open = layout.open.filter(id => id !== name);
    if (name === "order") layout.orderMinimized = false;
    if (layout.maximized === name) layout.maximized = null;
    save(`已收起${labels[name]}`);
    const target = buttons.get(name);
    (target?.getClientRects().length ? target : more).focus({ preventScroll: true });
  }

  for (const [label, group] of Object.entries(GROUPS)) {
    const container = document.createElement("div");
    container.className = "afs-nav-group";
    container.setAttribute("role", "group");
    container.setAttribute("aria-label", label);
    for (const name of group) {
      if (name === "reset") {
        const reset = button("還原視窗配置", () => {
          finish(false);
          custom = { ...defaults(), menuCollapsed: layout.menuCollapsed, menuWidth: layout.menuWidth };
          mode = null;
          layout = custom;
          syncImageVisibility();
          save("已還原視窗配置");
        });
        reset.dataset.afsReset = "";
        container.append(reset);
        continue;
      }
      if (!Object.hasOwn(labels, name)) continue;
      const control = button(labels[name], () => show(name));
      container.append(control);
      buttons.set(name, control);
    }
    list.append(container);
  }
  const footer = document.createElement("div");
  footer.className = "afs-dock-footer";
  footer.textContent = "ALL RIGHTS RESERVED 2026 © AFS";
  list.append(footer);
  menu.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !narrowMenu.matches || !mobileMenuOpen) return;
    mobileMenuOpen = false;
    paintMenu();
    more.focus({ preventScroll: true });
  }, { signal });

  function syncTheme() {
    if (!shell) return;
    const scoped = getComputedStyle(menu);
    const style = main && getComputedStyle(main);
    const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    const custom = token => scoped.getPropertyValue(`--afs-theme-${token}`).trim();
    const get = token => scoped.getPropertyValue(`--st-${token}`).trim();
    const background = get("background-color") || getComputedStyle(shell).getPropertyValue("--background-color").trim()
      || (style?.backgroundColor && style.backgroundColor !== "rgba(0, 0, 0, 0)" ? style.backgroundColor : null);
    const colors = {
      "--afs-native-ink": get("text-color") || getComputedStyle(main?.closest('[data-testid="stAppViewContainer"]') || document.body).color,
      "--afs-panel": custom("panel") || background || (dark ? "#1a1a1f" : "#f7f8fa"),
      "--afs-panel-muted": custom("raised") || get("secondary-background-color") || (dark ? "#242730" : "#edeff4"),
      "--afs-ink": custom("ink") || get("text-color") || (background ? style?.color : null) || (dark ? "#e9edf4" : "#1e2939"),
      "--afs-accent": custom("accent") || get("primary-color") || (dark ? "#3065b4" : "#2b5daa"),
      "--afs-edge": custom("edge") || get("border-color") || (dark ? "#3a404d" : "#d5dbe5"),
    };
    for (const [key, value] of Object.entries(colors)) {
      if (shell.style.getPropertyValue(key) !== value) shell.style.setProperty(key, value);
    }
  }

  function availableBounds() {
    const canvasRect = canvas.getBoundingClientRect();
    const view = main?.getBoundingClientRect();
    const viewportLeft = view?.left ?? 0;
    const viewportRight = viewportLeft + (main?.clientWidth || document.documentElement.clientWidth);
    const offset = view ? canvasRect.top - view.top + main.scrollTop : canvasRect.top + window.scrollY;
    const height = (main?.clientHeight || window.innerHeight) - Math.max(0, offset) - GAP * 3;
    const width = Math.max(MIN_WIDTH, canvas.clientWidth - GAP * 2);
    return {
      width,
      height: clamp(Math.round(height), MIN_HEIGHT, MAX_HEIGHT),
      imageLeft: Math.min(GAP, Math.ceil(viewportLeft - canvasRect.left) + GAP),
      imageRight: Math.max(width + GAP, Math.floor(viewportRight - canvasRect.left) - GAP),
      imageTop: Math.min(GAP, Math.ceil((shell?.getBoundingClientRect().top ?? canvasRect.top) - canvasRect.top) + GAP),
    };
  }

  function defaultBox(name, { width, height }) {
    if (mode?.name === "watch" && name === "chart") return { x: GAP, y: GAP, w: width, h: height };
    if (mode?.name === "trade" && PRESETS.trade.open.includes(name)) {
      const orderWidth = clamp(Math.round(width * .55), MIN_WIDTH, width - MIN_WIDTH - GAP);
      return name === "order"
        ? { x: GAP, y: GAP, w: orderWidth, h: height }
        : { x: orderWidth + GAP * 2, y: GAP, w: width - orderWidth - GAP, h: height };
    }
    const left = clamp(Math.round(width * .39), MIN_WIDTH, width - MIN_WIDTH - GAP);
    if (name === "order") return { x: GAP, y: GAP, w: left, h: height };
    if (name === "chart") return { x: left + GAP * 2, y: GAP, w: width - left - GAP, h: height };
    if (name === "image") {
      const w = MIN_WIDTH;
      const h = Math.min(height, 260);
      return { x: width - w + GAP, y: height - h + GAP, w, h };
    }
    const i = names.indexOf(name) - 2;
    const w = Math.max(MIN_WIDTH, Math.round(width * (name === "depth" ? .44 : .76)));
    const h = name === "depth" ? Math.min(height, 370) : Math.max(MIN_HEIGHT, Math.round(height * .92));
    return { x: GAP + Math.round((width - w) / 2) + i * 7, y: GAP + Math.min(12 + i * 9, height - h), w, h };
  }

  function rightEdge(name, bounds) {
    return name === "image" ? bounds.imageRight : bounds.width + GAP;
  }

  function normalizeBox(name, box, bounds) {
    const left = name === "image" ? bounds.imageLeft : GAP;
    const top = name === "image" ? bounds.imageTop : GAP;
    const right = rightEdge(name, bounds);
    const w = clamp(box.w, MIN_WIDTH, right - left);
    return { x: clamp(box.x, left, right - w), y: clamp(box.y, top, MAX_Y),
             w, h: clamp(box.h, MIN_HEIGHT, MAX_HEIGHT) };
  }

  function currentBox(name, bounds = availableBounds()) {
    const saved = layout.boxes[name];
    if (!saved) return normalizeBox(name, defaultBox(name, bounds), bounds);
    const scaleX = bounds.width / saved.areaWidth;
    const scaleY = bounds.height / saved.areaHeight;
    return normalizeBox(name, {
      x: GAP + (saved.x - GAP) * scaleX, y: GAP + (saved.y - GAP) * scaleY,
      w: saved.w * scaleX, h: saved.h * scaleY,
    }, bounds);
  }

  function rememberBox(id, box, bounds = availableBounds()) {
    layout.boxes[id] = { ...normalizeBox(id, box, bounds), areaWidth: bounds.width, areaHeight: bounds.height };
  }

  function snapPosition(id, box, bounds) {
    const x = [GAP, bounds.width + GAP - box.w];
    const y = [GAP, bounds.height + GAP - box.h];
    if (id === "image") {
      x.push(bounds.imageLeft, bounds.imageRight - box.w);
      y.push(bounds.imageTop);
    }
    const near = (a, sizeA, b, sizeB) => a <= b + sizeB + SNAP_DISTANCE && b <= a + sizeA + SNAP_DISTANCE;
    for (const [otherId, slot] of slots) {
      if (otherId === id || slot.hidden) continue;
      const { offsetLeft: left, offsetTop: top, offsetWidth: width, offsetHeight: height } = slot;
      const right = left + width;
      const bottom = top + height;
      if (near(box.y, box.h, top, height)) x.push(left, right - box.w, left - box.w - GAP, right + GAP);
      if (near(box.x, box.w, left, width)) y.push(top, bottom - box.h, top - box.h - GAP, bottom + GAP);
    }
    function nearest(value, candidates, min, max) {
      let best;
      let distance = SNAP_DISTANCE + 1;
      for (const candidate of candidates) {
        const delta = Math.abs(candidate - value);
        if (candidate >= min && candidate <= max && delta <= SNAP_DISTANCE && delta < distance) {
          best = candidate;
          distance = delta;
        }
      }
      return best;
    }
    const left = id === "image" ? bounds.imageLeft : GAP;
    const top = id === "image" ? bounds.imageTop : GAP;
    const snappedX = nearest(box.x, x, left, rightEdge(id, bounds) - box.w);
    const snappedY = nearest(box.y, y, top, MAX_Y);
    slots.get(id).toggleAttribute("data-afs-snapped", snappedX !== undefined || snappedY !== undefined);
    return { ...box, x: snappedX ?? box.x, y: snappedY ?? box.y };
  }

  function paintPresets() {
    const active = mode?.name ?? "custom";
    for (const control of shell?.querySelectorAll("[data-afs-preset]") || []) {
      control.setAttribute("aria-pressed", String(control.dataset.afsPreset === active));
    }
  }

  function applyPreset(name, label) {
    finish(false);
    if (name === "custom") {
      mode = null;
      layout = custom;
    } else {
      const { open } = PRESETS[name];
      layout = { ...defaults(), open: [...open], menuCollapsed: custom.menuCollapsed, menuWidth: custom.menuWidth };
      mode = { name, layout };
    }
    syncImageVisibility();
    if (mode) front(PRESETS[mode.name].focus);
    save(`已切換至${label}`);
  }

  function paint() {
    paintPresets();
    if (!canvas) return;
    const bounds = availableBounds();
    appliedBounds = bounds;
    compact = Boolean(data.compact) || bounds.width < MIN_WIDTH * 2 + GAP || narrowMenu.matches;
    canvas.toggleAttribute("data-afs-compact", compact);
    const focused = layout.stack.filter(id => layout.open.includes(id)).at(-1);
    const compactTrade = compact && mode?.name === "trade" && PRESETS.trade.open.includes(focused);
    const minimizedOrder = layout.orderMinimized && layout.open.includes("order");
    const orderBarHeight = slots.get("order")?.querySelector("[data-afs-title]")?.offsetHeight || 36;
    let bottom = bounds.height + GAP * 2;
    let imageBottom = 0;
    const boxes = new Map();
    if (!compact) {
      // Older saved layouts contain pixels only. Attach a reference size once, then keep it stable.
      let upgraded = false;
      for (const box of Object.values(layout.boxes)) {
        if (Number.isFinite(box.areaWidth) && box.areaWidth > 0 && Number.isFinite(box.areaHeight) && box.areaHeight > 0) continue;
        box.areaWidth = Math.max(bounds.width, box.x + box.w - GAP);
        box.areaHeight = bounds.height;
        upgraded = true;
      }
      if (upgraded) storeLayout();
      for (const id of layout.open) {
        let box = currentBox(id, bounds);
        if (minimizedOrder && id === "order") {
          box = { x: GAP, y: GAP, w: Math.min(box.w, MIN_WIDTH), h: orderBarHeight + 2 };
        } else if (minimizedOrder && id === "chart") {
          box = { x: GAP, y: GAP * 2 + orderBarHeight + 2, w: bounds.width,
                  h: Math.max(MIN_HEIGHT, bounds.height - GAP - orderBarHeight - 2) };
        }
        boxes.set(id, box);
        if (id === "image") imageBottom = box.y + box.h + GAP;
        else bottom = Math.max(bottom, box.y + box.h + GAP);
      }
    }
    if (compact) canvas.style.removeProperty("--afs-canvas-height");
    else canvas.style.setProperty("--afs-canvas-height", `${bottom}px`);
    shell?.style.setProperty("--afs-image-overhang", `${Math.max(0, imageBottom - bottom)}px`);

    for (const [id, slot] of slots) {
      const isFront = focused === id;
      const isOpen = layout.open.includes(id) && (!compact || isFront || (compactTrade && PRESETS.trade.open.includes(id)));
      const isMinimized = id === "order" && minimizedOrder;
      const isMax = layout.maximized === id && !compact && !isMinimized;
      const control = buttons.get(id);
      if (control) {
        control.setAttribute("aria-pressed", String(isOpen));
        control.toggleAttribute("data-afs-front", isFront);
        if (isFront) control.setAttribute("aria-current", "true");
        else control.removeAttribute("aria-current");
      }
      slot.hidden = !isOpen;
      slot.toggleAttribute("data-afs-front", isFront);
      if (id === "image") {
        slot.toggleAttribute("data-afs-image-title-hidden", Boolean(data.hideImageTitle));
      }
      slot.toggleAttribute("data-afs-minimized", isMinimized);
      slot.toggleAttribute("data-afs-auto-fit", id === "chart" && minimizedOrder && !compact);
      slot.style.zIndex = layout.stack.indexOf(id) + 1;
      if (!compact && isOpen) {
        const box = isMax && !(id === "chart" && minimizedOrder)
          ? { x: GAP, y: GAP, w: bounds.width, h: bounds.height } : boxes.get(id);
        for (const [key, value] of Object.entries({ left: box.x, top: box.y, width: box.w, height: box.h })) {
          slot.style[key] = `${Math.round(value)}px`;
        }
      }
      const minimize = slot.querySelector("[data-afs-minimize-order]");
      if (minimize) {
        const label = isMinimized ? "展開下單台" : "最小化下單台";
        minimize.textContent = isMinimized ? "+" : "−";
        minimize.setAttribute("aria-expanded", String(!isMinimized));
        minimize.setAttribute("aria-label", label);
        minimize.title = label;
      }
      const size = slot.querySelector("[data-afs-size]");
      if (size) {
        size.textContent = isMax ? "▣" : "□";
        size.setAttribute("aria-label", `${isMax ? "還原" : "放大"}${labels[id]}`);
      }
    }
  }

  function storeLayout() {
    custom.menuCollapsed = layout.menuCollapsed;
    custom.menuWidth = layout.menuWidth;
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify({ ...custom, mode })); } catch { /* session-only layout */ }
  }

  function save(message) {
    storeLayout();
    if (message) status.textContent = message;
    paint();
  }

  function syncSize() {
    if (!canvas) return;
    const bounds = availableBounds();
    if (Object.entries(bounds).some(([key, value]) => value !== appliedBounds?.[key])) paint();
  }
  const resize = new ResizeObserver(syncSize);

  function findSlots() {
    paintPresets();
    const board = document.querySelector(".st-key-afs_window_board");
    const found = new Map();
    for (const title of board?.querySelectorAll("[data-afs-title]") || []) {
      const id = title.dataset.afsTitle;
      if (!names.includes(id)) continue;
      const panel = title.closest(`.st-key-afs_window_${id}`);
      if (panel) found.set(id, panel.closest('[data-testid="stLayoutWrapper"]') || panel);
    }
    const parent = found.values().next().value?.parentElement;
    if (!parent || found.size !== names.length || [...found.values()].some(slot => slot.parentElement !== parent)) return;
    if (canvas === parent && [...found].every(([id, slot]) => slots.get(id) === slot)) {
      syncSize();
      return;
    }
    resize.disconnect();
    canvas = parent;
    slots = found;
    canvas.dataset.afsGrid = "";
    for (const [id, slot] of slots) slot.dataset.afsSlot = id;
    resize.observe(canvas);
    paint();
  }

  function paintTicker(ticker) {
    ticker.autoplay = !ticker.preferences.paused && !reducedMotion.matches;
    ticker.strip.toggleAttribute("data-afs-ticker-autoplay", ticker.autoplay);
    ticker.control.hidden = reducedMotion.matches;
    ticker.control.textContent = ticker.autoplay ? "暫停" : "播放";
    ticker.control.setAttribute("aria-label", `${ticker.control.textContent}${ticker.label}跑馬燈`);
  }

  function advanceTickers(now) {
    tickerFrame = 0;
    const elapsed = Math.min(now - (lastTickerFrame ?? now), 50) / 1000;
    lastTickerFrame = now;
    for (const ticker of tickers.values()) {
      const { view, group, preferences } = ticker;
      if (!ticker.visible || !view.isConnected) continue;
      if (ticker.left === undefined) view.scrollLeft = preferences.position;
      else if (view.scrollLeft !== ticker.left) preferences.position = view.scrollLeft;
      if (ticker.autoplay && !view.matches(":hover, :focus-within") && group.offsetWidth) {
        preferences.position = (preferences.position + ticker.speed * elapsed) % group.offsetWidth;
        view.scrollLeft = preferences.position;
      }
      ticker.left = view.scrollLeft;
    }
    queueTickerFrame();
  }

  function queueTickerFrame() {
    if (tickerFrame) return;
    if ([...tickers.values()].some(ticker => ticker.visible && ticker.view.isConnected)) {
      tickerFrame = requestAnimationFrame(advanceTickers);
    } else lastTickerFrame = undefined;
  }

  const tickerObserver = new IntersectionObserver(entries => {
    for (const entry of entries) {
      const ticker = tickers.get(entry.target.closest("[data-afs-ticker]")?.dataset.afsTicker);
      if (ticker?.view === entry.target) ticker.visible = entry.isIntersecting;
    }
    queueTickerFrame();
  });

  function findTickers() {
    for (const strip of shell?.querySelectorAll("[data-afs-ticker]") || []) {
      const id = strip.dataset.afsTicker;
      const view = strip.querySelector(".afs-ticker-view");
      const previous = tickers.get(id);
      if (previous?.view === view) continue;
      if (previous) {
        tickerObserver.unobserve(previous.view);
        tickers.delete(id);
      }
      const control = strip.querySelector(".afs-ticker-toggle");
      if (!control) continue;
      const preferences = tickerPreferences.get(id) ?? { position: 0, paused: false };
      tickerPreferences.set(id, preferences);
      const ticker = { strip, view, control, preferences, group: view.firstElementChild,
                       label: strip.querySelector(".afs-ticker-label").textContent,
                       speed: id === "market" ? 42 : 35, visible: false };
      tickers.set(id, ticker);
      paintTicker(ticker);
      tickerObserver.observe(view);
    }
  }

  function schedule() {
    if (frame) return;
    frame = requestAnimationFrame(() => { frame = 0; syncTheme(); findSlots(); findTickers(); });
  }
  const observer = new MutationObserver(schedule);
  observer.observe(main || document.body, { subtree: true, childList: true });
  const themeObserver = new MutationObserver(schedule);
  for (let node = menu; node; node = node.parentElement) {
    themeObserver.observe(node, { attributes: true, attributeFilter: ["style", "class", "data-theme"] });
  }
  syncTheme();
  findSlots();
  findTickers();
  window.addEventListener("resize", paint, { signal });
  narrowMenu.addEventListener("change", paintMenu, { signal });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", schedule, { signal });
  reducedMotion.addEventListener("change", () => {
    for (const ticker of tickers.values()) paintTicker(ticker);
  }, { signal });

  const listen = (event, handle) => document.addEventListener(event, handle, { signal });
  listen("pointerdown", event => {
    if (!canvas || !(event.target instanceof Element) || !event.isPrimary || event.button !== 0) return;
    const slot = event.target.closest("[data-afs-slot]");
    if (!slot || !canvas.contains(slot)) return;
    const id = slot.dataset.afsSlot;
    front(id);
    save();
    const corner = event.target.closest("[data-afs-resize]");
    const title = event.target.closest("[data-afs-title]");
    const press = event.target.closest("button");
    const imageBody = id === "image" && data.hideImageTitle && event.pointerType === "mouse"
      && event.target.closest(".st-key-afs_window_body_image");
    const moveHandle = (!press || press.hasAttribute("data-afs-drag")) && (title || imageBody);
    if (compact || slot.matches("[data-afs-minimized], [data-afs-auto-fit]") || layout.maximized === id || (!corner && !moveHandle)) return;
    if (imageBody) event.preventDefault();
    const owner = corner || moveHandle;
    owner.setPointerCapture(event.pointerId);
    gesture = { id, pointer: event.pointerId, x: event.clientX, y: event.clientY, box: currentBox(id),
                previous: layout.boxes[id], resize: Boolean(corner) };
    slot.dataset.afsMoving = "";
  });

  listen("pointermove", event => {
    if (event.pointerId !== gesture?.pointer || compact) return;
    const { id, x, y, box } = gesture;
    const dx = event.clientX - x;
    const dy = event.clientY - y;
    const bounds = availableBounds();
    if (gesture.resize) {
      const w = clamp(box.w + dx, MIN_WIDTH, rightEdge(id, bounds) - box.x);
      rememberBox(id, { ...box, w, h: box.h + dy }, bounds);
    } else {
      const proposed = normalizeBox(id, { ...box, x: box.x + dx, y: box.y + dy }, bounds);
      rememberBox(id, snapPosition(id, proposed, bounds), bounds);
    }
    paint();
  });

  function finish(commit) {
    if (!gesture) return;
    const { id, previous, resize: sizing } = gesture;
    gesture = null;
    const slot = slots.get(id);
    slot?.removeAttribute("data-afs-moving");
    slot?.removeAttribute("data-afs-snapped");
    if (!commit) {
      if (previous) layout.boxes[id] = previous;
      else delete layout.boxes[id];
    }
    save(commit ? `${sizing ? "已調整" : "已移動"}${labels[id]}` : undefined);
  }
  listen("pointerup", event => { if (event.pointerId === gesture?.pointer) finish(true); });
  listen("pointercancel", event => { if (event.pointerId === gesture?.pointer) finish(false); });
  listen("lostpointercapture", event => { if (event.pointerId === gesture?.pointer) finish(false); });

  listen("keydown", event => {
    if (event.key === "Escape" && gesture) finish(false);
    if (!(event.target instanceof Element) || !canvas || compact) return;
    const control = event.target.closest("[data-afs-drag], [data-afs-resize]");
    const directions = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] };
    const move = directions[event.key];
    if (!control || !move || !canvas.contains(control)) return;
    event.preventDefault();
    const id = control.dataset.afsDrag || control.dataset.afsResize;
    layout.maximized = null;
    const box = currentBox(id);
    const [dx, dy] = move.map(value => value * (event.shiftKey ? 40 : 12));
    if (control.dataset.afsResize) {
      box.w = clamp(box.w + dx, MIN_WIDTH, rightEdge(id, availableBounds()) - box.x);
      box.h += dy;
    } else {
      box.x += dx;
      box.y += dy;
    }
    rememberBox(id, box);
    front(id);
    save(`已調整${labels[id]}`);
  });

  listen("click", event => {
    if (!(event.target instanceof Element)) return;
    const tickerToggle = event.target.closest(".afs-ticker-toggle");
    if (tickerToggle) {
      const ticker = tickers.get(tickerToggle.closest("[data-afs-ticker]").dataset.afsTicker);
      if (ticker?.control === tickerToggle) {
        ticker.preferences.paused = !ticker.preferences.paused;
        paintTicker(ticker);
      }
      return;
    }
    const preset = event.target.closest("[data-afs-preset]");
    if (preset && shell?.contains(preset)) {
      applyPreset(preset.dataset.afsPreset, preset.textContent);
      return;
    }
    if (!canvas?.contains(event.target)) return;
    const minimize = event.target.closest("[data-afs-minimize-order]");
    if (minimize) {
      layout.orderMinimized = !layout.orderMinimized;
      front("order");
      if (layout.orderMinimized) layout.maximized = null;
      save(layout.orderMinimized ? "已最小化下單台" : "已展開下單台");
      return;
    }
    const close = event.target.closest("[data-afs-hide]")?.dataset.afsHide;
    const size = event.target.closest("[data-afs-size]")?.dataset.afsSize;
    if (close) hide(close);
    if (size) {
      layout.maximized = layout.maximized === size ? null : size;
      front(size);
      save(`已調整${labels[size]}`);
    }
  });

  function cleanup() {
    cancelAnimationFrame(frame);
    cancelAnimationFrame(tickerFrame);
    const moving = slots.get(gesture?.id);
    moving?.removeAttribute("data-afs-moving");
    moving?.removeAttribute("data-afs-snapped");
    resize.disconnect();
    tickerObserver.disconnect();
    observer.disconnect();
    themeObserver.disconnect();
    controller.abort();
    if (mounted.get(parentElement) === cleanup) mounted.delete(parentElement);
  }
  mounted.set(parentElement, cleanup);
  return cleanup;
}
