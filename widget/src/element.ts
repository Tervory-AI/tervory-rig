import { searchEventId } from "./api/search-event";
import { RigClient } from "./api/client";
import { formatPrice } from "./api/format";
import { RigError } from "./api/types";
import type { Contact, GraphResponse, Product, RequestAck, Setup } from "./api/types";
import { resolveTheme, type Theme } from "./theme/themes";
import { renderView, type LinkField, type QuoteView, type Screen, type View } from "./ui/render";
import { styles } from "./ui/styles";

type QuoteTarget = { kind: "product"; productId: string } | { kind: "setup"; tier: string };
type NavigationView = Pick<View, "screen" | "query" | "results" | "selectedId" | "product" | "setups" |
  "activeTier" | "graph" | "expanded" | "customizedTiers" | "askQuestion" | "askAnswer" | "askCites" |
  "linkUrl" | "linkRequestId" | "linkError" | "linkErrors" | "linkContact" | "linkAck" | "linkPending">;
type HistoryEntry = { view: NavigationView; previous: number | null; focus: FocusKey | null };
let widgetInstance = 0;

type FocusKey =
  | { kind: "id"; id: string; start: number | null; end: number | null }
  | { kind: "action"; action: string; id: string; tier: string; role: string; category: string; q: string }
  | { kind: "fallback" };

export class TervoryRig extends HTMLElement {
  static get observedAttributes(): string[] {
    return ["api-base", "rig-key", "theme", "fonts"];
  }

  private client = new RigClient({ apiBase: "", key: "" });
  private themeOverride: Theme | null = null;
  private root: HTMLElement | null = null;
  private searchTimer = 0;
  private settleTimer = 0;
  private countedSearchQuery = "";
  private pendingSearch: { query: string; noResults: boolean } | null = null;
  private loadGen = 0;
  private pendingFocus: FocusKey | null = null;
  private quoteOpener: FocusKey | null = null;
  // True when focus was inside the widget but its element is gone and no
  // fallback could take it yet (e.g. a loading view). The next render settles it.
  private focusOwed = false;
  private graphObserver = new ResizeObserver(() => this.drawConnectors());
  // Browser history holds only an opaque entry number. Catalogue/view state
  // stays in this element's memory; host router state and URLs are preserved.
  private historyKey = `__tervoryRig${++widgetInstance}`;
  private historyViews = new Map<number, HistoryEntry>();
  private historyEntry = 0;
  private nextHistoryEntry = 0;
  private onPopState = (event: PopStateEvent): void => {
    const id: unknown = event.state?.[this.historyKey];
    if (typeof id === "number" && id !== this.historyEntry) this.restoreView(id);
  };

  private query = "";
  private screen: Screen = "home";
  private results: Product[] = [];
  private selectedId: string | null = null;
  private product: Product | null = null;
  private setups: Setup[] = [];
  private activeTier: string | null = null;
  private graph: GraphResponse | null = null;
  private expanded: string[] = [];
  private swap: View["swap"] = null;
  private askQuestion = "";
  private askAnswer: string | null = null;
  private askCites = "";
  private askPending = false;
  private linkUrl = "";
  private linkRequestId: string | null = null;
  private linkError: string | null = null;
  private linkErrors: Partial<Record<LinkField, string>> = {};
  private linkContact: Contact = { name: "", email: "" };
  private linkAck: RequestAck | undefined;
  private linkPending = false;
  private quote: QuoteView | null = null;
  private quoteTarget: QuoteTarget | null = null;
  private message: string | null = null;
  private customizedTiers: string[] = [];

  set themeData(theme: Theme) {
    this.themeOverride = theme;
    if (this.shadowRoot) {
      this.applyTheme();
      this.render();
    }
  }

  connectedCallback(): void {
    window.addEventListener("popstate", this.onPopState);
    if (this.shadowRoot) return;
    const shadow = this.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = styles;
    shadow.append(style);
    this.root = document.createElement("div");
    shadow.append(this.root);
    shadow.addEventListener("click", (event) => this.onClick(event));
    shadow.addEventListener("submit", (event) => this.onSubmit(event));
    shadow.addEventListener("input", (event) => this.onInput(event));
    shadow.addEventListener("keydown", (event) => this.onKey(event));
    this.syncClient();
    this.applyTheme();
    this.render();
  }

  disconnectedCallback(): void {
    window.removeEventListener("popstate", this.onPopState);
    window.clearTimeout(this.searchTimer);
    window.clearTimeout(this.settleTimer);
    this.graphObserver.disconnect();
  }

  attributeChangedCallback(name: string): void {
    if (!this.shadowRoot) return;
    if (name === "api-base" || name === "rig-key") this.syncClient();
    if (name === "theme") this.themeOverride = null;
    this.applyTheme();
    this.render();
  }

  private syncClient(): void {
    const apiBase = this.getAttribute("api-base");
    this.client = new RigClient({
      apiBase: apiBase === null ? "" : apiBase.trim(),
      key: this.getAttribute("rig-key") ?? "",
    });
  }

  private currentTheme(): Theme {
    return this.themeOverride ?? resolveTheme(this.getAttribute("theme"));
  }

  private applyTheme(): void {
    const theme = this.currentTheme();
    const vars: Record<string, string> = {
      "--rig-canvas": theme.colors.canvas,
      "--rig-ink": theme.colors.ink,
      "--rig-accent": theme.colors.accent,
      "--rig-muted": theme.colors.muted,
      "--rig-faint": theme.colors.faint,
      "--rig-line": theme.colors.line,
      "--rig-line-strong": theme.colors.lineStrong,
      "--rig-card": theme.colors.card,
      "--rig-badge": theme.colors.badge,
      "--rig-on-accent": theme.colors.onAccent,
      "--rig-featured": theme.colors.featured,
      "--rig-featured-text": theme.colors.featuredText,
      "--rig-featured-muted": theme.colors.featuredMuted,
      "--rig-font-heading": theme.fonts.heading,
      "--rig-font-body": theme.fonts.body,
      "--rig-radius": theme.radius,
      "--rig-radius-graph": theme.radiusGraph,
      "--rig-graph-canvas": theme.graph.canvas,
      "--rig-graph-raised": theme.graph.raised,
      "--rig-graph-text": theme.graph.text,
      "--rig-graph-muted": theme.graph.muted,
      "--rig-graph-line": theme.graph.line,
      "--rig-graph-chip": theme.graph.chip,
      "--rig-graph-chip-on": theme.graph.chipOn,
      "--rig-graph-glow": theme.graph.glow,
    };
    for (const [key, value] of Object.entries(vars)) this.style.setProperty(key, value);
    const fonts = this.getAttribute("fonts");
    const fontHref = fonts && fonts !== "on" && fonts !== "off" ? fonts : theme.fonts.href;
    if (fonts !== "off" && fontHref) ensureThemeFonts(fontHref);
  }

  private view(): View {
    return {
      theme: this.currentTheme(),
      query: this.query,
      screen: this.screen,
      results: this.results,
      selectedId: this.selectedId,
      product: this.product,
      setups: this.setups,
      activeTier: this.activeTier,
      graph: this.graph,
      expanded: this.expanded,
      swap: this.swap,
      askQuestion: this.askQuestion,
      askAnswer: this.askAnswer,
      askCites: this.askCites,
      linkUrl: this.linkUrl,
      linkRequestId: this.linkRequestId,
      linkError: this.linkError,
      linkErrors: this.linkErrors,
      linkContact: this.linkContact,
      linkAck: this.linkAck,
      linkPending: this.linkPending,
      quote: this.quote,
      message: this.message,
      customizedTiers: this.customizedTiers,
    };
  }

  private render(): void {
    if (!this.root) return;
    this.rememberView();
    const previous = this.captureFocus();
    const prefer = this.pendingFocus;
    this.pendingFocus = null;
    const hadFocus = previous !== null || prefer !== null || this.focusOwed;
    this.classList.toggle("is-explore", this.screen === "explore");
    this.root.innerHTML = renderView(this.view());
    this.graphObserver.disconnect();
    const canvas = this.root.querySelector(".graph-canvas");
    if (canvas) {
      this.graphObserver.observe(canvas);
      this.drawConnectors();
    }
    let landed = this.restoreFocus(prefer ?? previous);
    if (!landed && prefer && previous) landed = this.restoreFocus(previous);
    if (!landed && hadFocus) landed = this.focusFallback();
    this.focusOwed = hadFocus && !landed;
  }

  private rememberView(): void {
    const view: NavigationView = {
      screen: this.screen, query: this.query, results: this.results, selectedId: this.selectedId,
      product: this.product, setups: [...this.setups], activeTier: this.activeTier, graph: this.graph,
      expanded: [...this.expanded], customizedTiers: [...this.customizedTiers],
      askQuestion: this.askQuestion, askAnswer: this.askAnswer, askCites: this.askCites,
      linkUrl: this.linkUrl, linkRequestId: this.linkRequestId, linkError: this.linkError,
      linkErrors: this.linkErrors, linkContact: this.linkContact, linkAck: this.linkAck, linkPending: this.linkPending,
    };
    const current = this.historyViews.get(this.historyEntry);
    if (current?.view.screen === view.screen && current.view.selectedId === view.selectedId) {
      current.view = view;
      return;
    }
    if (current && view.screen !== "setup" && view.screen !== "explore") {
      // Typeahead can alternate between results, missing and home. Reuse this
      // entry so Back leaves search immediately, instead of replaying typing.
      current.view = view;
      current.focus = null;
      this.writeHistory(false);
      return;
    }
    if (current) current.focus = this.captureFocus();
    const previous = current ? this.historyEntry : null;
    this.historyEntry = ++this.nextHistoryEntry;
    this.historyViews.set(this.historyEntry, { view, previous, focus: null });
    this.writeHistory(Boolean(current));
  }

  private writeHistory(push: boolean): void {
    // Do not replace a retailer's primitive/array router state. Navigation still
    // works through the heading and Escape if history cannot be written.
    const state: unknown = window.history.state;
    if (state !== null && (typeof state !== "object" || Array.isArray(state))) return;
    try {
      const next = { ...state, [this.historyKey]: this.historyEntry };
      if (push) window.history.pushState(next, "");
      else window.history.replaceState(next, "");
    } catch { /* Some embeds restrict the History API. Keep in-widget navigation. */ }
  }

  private restoreView(id: number): void {
    const entry = this.historyViews.get(id);
    if (!entry) return;
    this.rememberView();
    const current = this.historyViews.get(this.historyEntry);
    if (current) current.focus = this.captureFocus();
    this.cancelSearch();
    this.historyEntry = id;
    Object.assign(this, entry.view);
    // Setup edits must not mutate the saved entry when navigating forward/back.
    this.setups = [...entry.view.setups];
    this.customizedTiers = [...entry.view.customizedTiers];
    this.swap = null;
    this.quote = null;
    this.quoteTarget = null;
    this.askPending = false;
    this.message = null;
    this.pendingFocus = entry.focus ?? { kind: "fallback" };
    this.render();
    // A shopper can go back before the destination finishes loading.
    if (this.selectedId && this.screen === "explore" && !this.graph) void this.openExplore(this.selectedId);
    if (this.selectedId && this.screen === "setup" && !this.setups.length) void this.openSetup(this.selectedId);
  }

  private backToSetups(): void {
    const previous = this.historyViews.get(this.historyEntry)?.previous;
    if (previous && this.historyViews.get(previous)?.view.screen === "setup") {
      if (window.history.state?.[this.historyKey] === this.historyEntry) window.history.back();
      else {
        this.restoreView(previous);
        this.writeHistory(false);
      }
    } else if (this.selectedId) void this.openSetup(this.selectedId);
  }

  private drawConnectors(): void {
    const canvas = this.root?.querySelector<HTMLElement>(".graph-canvas");
    const svg = canvas?.querySelector("svg");
    const centre = canvas?.querySelector(".orb");
    if (!canvas || !svg || !centre) return;
    const bounds = canvas.getBoundingClientRect();
    const paths: string[] = [];
    const selectedPaths: string[] = [];
    const connect = (from: Element, to: Element, selected: boolean, vertical = false): void => {
      const a = from.getBoundingClientRect();
      const b = to.getBoundingClientRect();
      const x1 = (vertical ? a.left + a.width / 2 : a.right) - bounds.left;
      const y1 = (vertical ? a.bottom : a.top + a.height / 2) - bounds.top;
      const x2 = (vertical ? b.left + b.width / 2 : b.left) - bounds.left;
      const y2 = (vertical ? b.top : b.top + b.height / 2) - bounds.top;
      const bend = vertical ? (y1 + y2) / 2 : (x1 + x2) / 2;
      const d = vertical ? `M${x1},${y1} V${y1 + 16} H4 V${y2 + b.height / 2} H${x2 - b.width / 2}`
        : `M${x1},${y1} C${bend},${y1} ${bend},${y2} ${x2},${y2}`;
      (selected ? selectedPaths : paths).push(`<path${selected ? ' class="on"' : ""} d="${d}"/>`);
    };
    for (const row of canvas.querySelectorAll(".branch-row")) {
      const category = row.querySelector(".branch");
      if (!category) continue;
      const stacked = getComputedStyle(canvas).gridTemplateColumns.split(" ").length === 1;
      const source = stacked ? canvas.querySelector(".centre") ?? centre : centre;
      connect(source, category, category.classList.contains("on"), stacked);
      for (const part of row.querySelectorAll(".g-chip")) connect(category, part, part.classList.contains("on"));
    }
    svg.setAttribute("viewBox", `0 0 ${bounds.width} ${bounds.height}`);
    // Shared mobile trunks must keep the chosen path visible over other branches.
    svg.innerHTML = [...paths, ...selectedPaths].join("");
  }

  // The pressed button can vanish when the screen changes. Focus then moves to
  // the screen's heading (made focusable with tabindex=-1), so keyboard and
  // screen-reader users stay inside the widget.
  private focusFallback(): boolean {
    if (!this.root) return false;
    const heading =
      this.root.querySelector<HTMLElement>("[role='dialog'] h2") ?? this.root.querySelector<HTMLElement>("h2");
    if (!heading) return false;
    heading.setAttribute("tabindex", "-1");
    heading.dataset.focusFallback = "";
    heading.focus();
    return this.shadowRoot?.activeElement === heading;
  }

  private captureFocus(): FocusKey | null {
    const active = this.shadowRoot?.activeElement;
    if (!(active instanceof HTMLElement)) return null;
    if (active.id && (active instanceof HTMLInputElement || active instanceof HTMLTextAreaElement)) {
      return { kind: "id", id: active.id, start: active.selectionStart, end: active.selectionEnd };
    }
    const actionEl = active.closest("[data-action]");
    if (actionEl instanceof HTMLElement && actionEl.dataset.action) {
      return {
        kind: "action",
        action: actionEl.dataset.action,
        id: actionEl.dataset.id ?? "",
        tier: actionEl.dataset.tier ?? "",
        role: actionEl.dataset.role ?? "",
        category: actionEl.dataset.category ?? "",
        q: actionEl.dataset.q ?? "",
      };
    }
    if (active.id) return { kind: "id", id: active.id, start: null, end: null };
    if (active.hasAttribute("data-focus-fallback")) return { kind: "fallback" };
    return null;
  }

  private restoreFocus(key: FocusKey | null): boolean {
    if (!key || !this.root) return false;
    if (key.kind === "fallback") return false;
    if (key.kind === "id") {
      const next = this.root.querySelector(`#${CSS.escape(key.id)}`);
      if (!(next instanceof HTMLElement)) return false;
      next.focus();
      if (
        (next instanceof HTMLInputElement || next instanceof HTMLTextAreaElement) &&
        key.start !== null &&
        key.end !== null
      ) {
        next.setSelectionRange(key.start, key.end);
      }
      return true;
    }
    const nodes = this.root.querySelectorAll<HTMLElement>("[data-action]");
    for (const el of nodes) {
      if ((el.dataset.action ?? "") !== key.action) continue;
      if ((el.dataset.id ?? "") !== key.id) continue;
      if ((el.dataset.tier ?? "") !== key.tier) continue;
      if ((el.dataset.role ?? "") !== key.role) continue;
      if ((el.dataset.category ?? "") !== key.category) continue;
      if ((el.dataset.q ?? "") !== key.q) continue;
      el.focus();
      return true;
    }
    return false;
  }

  private swapButtonKey(tier: string, role: string): FocusKey {
    return { kind: "action", action: "swap", id: "", tier, role, category: "", q: "" };
  }

  private onClick(event: Event): void {
    const target = event.target;
    if (!(target instanceof Element)) return;
    const action = target.closest("[data-action]");
    if (!(action instanceof HTMLElement)) return;
    const id = action.dataset.id ?? "";
    const tier = action.dataset.tier ?? "";
    switch (action.dataset.action) {
      case "back-setup":
        event.preventDefault();
        this.backToSetups();
        break;
      case "popular":
        this.query = action.dataset.q ?? "";
        void this.searchNow();
        break;
      case "complete":
        this.settleSearch();
        void this.openSetup(id);
        break;
      case "explore":
        void this.openExplore(id);
        break;
      case "quote-product":
        this.settleSearch();
        this.openQuoteProduct(id);
        break;
      case "quote-setup":
        this.openQuoteSetup(tier);
        break;
      case "swap":
        void this.openSwap(tier, action.dataset.role ?? "");
        break;
      case "pick-swap":
        void this.pickSwap(tier, id);
        break;
      case "tier":
        this.activeTier = tier;
        this.swap = null;
        this.render();
        break;
      case "branch":
        this.toggleBranch(action.dataset.category ?? "");
        break;
      case "pick-graph":
        void this.pickGraph(id);
        break;
      case "close-quote":
        this.closeQuote();
        break;
      default:
        break;
    }
  }

  private onSubmit(event: Event): void {
    event.preventDefault();
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (form.classList.contains("link-form")) {
      void this.submitLink(form);
      return;
    }
    if (form.classList.contains("ask")) {
      void this.submitAsk();
      return;
    }
    if (form.classList.contains("quote")) {
      void this.submitQuote(form);
      return;
    }
    void this.searchNow();
  }

  private onInput(event: Event): void {
    const target = event.target;
    if (!(target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement)) return;
    if (target.id === "q") {
      this.query = target.value;
      this.scheduleSearch();
    } else if (target.id === "link-url") {
      this.linkUrl = target.value;
    } else if (target.id === "link-name") {
      this.linkContact.name = target.value;
    } else if (target.id === "link-email") {
      this.linkContact.email = target.value;
    } else if (target.id === "link-phone") {
      this.linkContact.phone = target.value;
    } else if (target.id === "ask-q") {
      this.askQuestion = target.value;
    } else if (target.id === "quote-name" && this.quote) {
      this.quote = { ...this.quote, name: target.value };
    } else if (target.id === "quote-email" && this.quote) {
      this.quote = { ...this.quote, email: target.value };
    }
    const field = target.id.replace(/^link-/, "") as LinkField;
    if (target instanceof HTMLInputElement && this.linkErrors[field]) {
      const error = this.linkFieldError(field, target);
      if (error) this.linkErrors[field] = error;
      else delete this.linkErrors[field];
      this.render();
    }
  }

  private onKey(event: Event): void {
    if (!(event instanceof KeyboardEvent)) return;
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing &&
      event.target instanceof HTMLTextAreaElement && event.target.id === "ask-q") {
      event.preventDefault();
      if (!event.repeat) event.target.form?.requestSubmit();
      return;
    }
    if (event.key === "Tab" && this.quote) {
      this.trapQuoteFocus(event);
      return;
    }
    if (event.key !== "Escape") return;
    if (this.quote) {
      this.closeQuote();
    } else if (this.swap) {
      this.pendingFocus = this.swapButtonKey(this.swap.tier, this.swap.role);
      this.swap = null;
      this.render();
    } else if (this.screen === "explore") {
      event.preventDefault();
      this.backToSetups();
    }
  }

  private trapQuoteFocus(event: KeyboardEvent): void {
    const dialog = this.root?.querySelector("[role='dialog']");
    if (!(dialog instanceof HTMLElement)) return;
    const items = [...dialog.querySelectorAll<HTMLElement>("button, input, textarea, select, a[href]")].filter(
      (el) => !el.hasAttribute("disabled"),
    );
    if (items.length === 0) return;
    const index = items.findIndex((el) => el === this.shadowRoot?.activeElement);
    event.preventDefault();
    if (index === -1) {
      (event.shiftKey ? items[items.length - 1] : items[0])?.focus();
      return;
    }
    const delta = event.shiftKey ? -1 : 1;
    items[(index + delta + items.length) % items.length]?.focus();
  }

  private closeQuote(): void {
    this.pendingFocus = this.quoteOpener;
    this.quoteOpener = null;
    this.quote = null;
    this.quoteTarget = null;
    this.render();
  }

  private scheduleSearch(): void {
    window.clearTimeout(this.searchTimer);
    window.clearTimeout(this.settleTimer);
    this.pendingSearch = null;
    this.askPending = false;
    this.loadGen += 1; // Invalidate in-flight type-ahead as soon as the text changes.
    if (!this.query.trim()) {
      this.loadGen += 1;
      this.screen = "home";
      this.results = [];
      this.message = null;
      this.linkError = null;
      this.render();
      return;
    }
    this.searchTimer = window.setTimeout(() => void this.searchNow(false), 250);
  }

  private cancelSearch(): void {
    window.clearTimeout(this.searchTimer);
    window.clearTimeout(this.settleTimer);
    this.pendingSearch = null;
    this.askPending = false;
    this.loadGen += 1;
  }

  private settleSearch(): void {
    window.clearTimeout(this.settleTimer);
    const event = this.pendingSearch;
    if (!event || event.query === this.countedSearchQuery) return;
    const unavailable = (): void => {
      this.dispatchEvent(new CustomEvent("rig-analytics-error", { detail: { code: "unavailable" } }));
    };
    // Analytics is optional: even unavailable browser crypto must not stop search.
    try {
      const eventId = searchEventId();
      this.countedSearchQuery = event.query;
      void this.client.settledSearch(eventId, event.noResults).catch(unavailable);
    } catch {
      unavailable();
    }
  }

  private async searchNow(submitted = true): Promise<void> {
    window.clearTimeout(this.searchTimer);
    window.clearTimeout(this.settleTimer);
    const query = this.query.trim();
    this.pendingSearch = null;
    if (!query) {
      this.screen = "home";
      this.results = [];
      this.message = null;
      this.render();
      return;
    }
    const gen = ++this.loadGen;
    this.message = this.currentTheme().copy.loading;
    this.render();
    try {
      const response = await this.client.search(query, 12);
      if (gen !== this.loadGen) return;
      this.results = response.results;
      this.pendingSearch = { query, noResults: response.results.length === 0 };
      if (submitted) this.settleSearch();
      else this.settleTimer = window.setTimeout(() => this.settleSearch(), 750);
      this.screen = response.results.length ? "results" : "missing";
      this.swap = null;
      this.quote = null;
      this.message = null;
      if (this.screen === "missing") {
        this.linkUrl = "";
        this.linkRequestId = null;
        this.linkPending = false;
        this.linkError = null;
        this.linkErrors = {};
        this.linkAck = undefined;
        this.linkContact = { name: "", email: "" };
      }
    } catch (error) {
      if (gen !== this.loadGen) return;
      this.message = this.errorText(error);
    }
    this.render();
  }

  private async openSetup(id: string): Promise<void> {
    this.cancelSearch();
    const known = this.findProduct(id);
    this.selectedId = id;
    this.product = known;
    this.screen = "setup";
    this.swap = null;
    this.quote = null;
    this.graph = null;
    this.setups = [];
    this.message = this.currentTheme().copy.loading;
    this.render();
    const gen = ++this.loadGen;
    try {
      const [detail, built] = await Promise.all([this.client.product(id), this.client.setups(id)]);
      if (gen !== this.loadGen) return;
      this.product = detail;
      this.setups = built.setups;
      this.activeTier = built.setups.find((setup) => setup.badge)?.tier ?? built.setups[0]?.tier ?? null;
      this.customizedTiers = [];
      this.message = null;
    } catch (error) {
      if (gen !== this.loadGen) return;
      this.message = this.errorText(error);
    }
    this.render();
  }

  private async openExplore(id: string): Promise<void> {
    this.cancelSearch();
    this.selectedId = id;
    this.screen = "explore";
    this.swap = null;
    this.quote = null;
    this.askAnswer = null;
    this.askCites = "";
    this.askPending = false;
    this.graph = null;
    this.message = this.currentTheme().copy.loading;
    this.render();
    const gen = ++this.loadGen;
    try {
      const [graph, built] = await Promise.all([this.client.graph(id), this.client.setups(id)]);
      if (gen !== this.loadGen) return;
      this.graph = graph;
      this.product = graph.centre;
      this.setups = built.setups;
      this.customizedTiers = [];
      this.activeTier = built.setups.find((setup) => setup.badge)?.tier ?? built.setups[0]?.tier ?? null;
      const active = this.setups.find((setup) => setup.tier === this.activeTier) ?? this.setups[0];
      const used = new Set(active?.parts.map((part) => part.product.id) ?? []);
      this.expanded = graph.branches
        .filter((branch) => branch.products.some((item) => used.has(item.id)))
        .map((branch) => branch.category);
      this.message = null;
    } catch (error) {
      if (gen !== this.loadGen) return;
      this.message = this.errorText(error);
    }
    this.render();
  }

  private async openSwap(tier: string, role: string): Promise<void> {
    if (this.swap?.tier === tier && this.swap.role === role) {
      this.swap = null;
      this.render();
      return;
    }
    const setup = this.setups.find((item) => item.tier === tier);
    if (!setup) return;
    this.message = this.currentTheme().copy.loading;
    this.render();
    const gen = this.loadGen;
    try {
      const response = await this.client.swap(setup, role);
      if (gen !== this.loadGen) return;
      if (!response.setup?.total) {
        this.message = this.currentTheme().copy.errorGeneric;
        this.render();
        return;
      }
      this.replaceSetup(response.setup);
      this.swap = { tier, role, options: response.options };
      this.message = null;
    } catch (error) {
      if (gen !== this.loadGen) return;
      this.message = this.errorText(error);
    }
    this.render();
  }

  private async pickSwap(tier: string, id: string): Promise<void> {
    const setup = this.setups.find((item) => item.tier === tier);
    const role = this.swap?.role ?? "";
    const option = this.swap?.options.find((item) => item.id === id);
    if (!setup || !option || this.swap?.tier !== tier || !role) return;
    const next = withPart(setup, role, option);
    const gen = this.loadGen;
    try {
      const response = await this.client.swap(next, role, true);
      if (gen !== this.loadGen) return;
      if (!response.setup?.total) {
        this.message = this.currentTheme().copy.errorGeneric;
      } else {
        this.replaceSetup(response.setup);
        if (!this.customizedTiers.includes(tier)) this.customizedTiers.push(tier);
        this.message = null;
      }
    } catch (error) {
      if (gen !== this.loadGen) return;
      this.message = this.errorText(error);
    }
    this.swap = null;
    this.pendingFocus = this.swapButtonKey(tier, role);
    this.render();
  }

  private replaceSetup(setup: Setup): void {
    const index = this.setups.findIndex((item) => item.tier === setup.tier);
    if (index >= 0) this.setups[index] = setup;
  }

  private async pickGraph(id: string): Promise<void> {
    const setup = this.setups.find((item) => item.tier === this.activeTier) ?? this.setups[0];
    const product = this.findProduct(id);
    if (!setup || !product || product.id === this.selectedId) return;
    if (setup.parts.some((part) => part.product.id === product.id)) return;
    const part = setup.parts.find((item) => item.product.category === product.category);
    if (!part) return;
    const gen = this.loadGen;
    try {
      const response = await this.client.swap(setup, part.role);
      if (gen !== this.loadGen) return;
      const choice = response.options.find((item) => item.id === product.id);
      if (!choice) {
        this.message = this.currentTheme().copy.notAlternative;
        this.render();
        return;
      }
      const priced = await this.client.swap(withPart(setup, part.role, choice), part.role, true);
      if (gen !== this.loadGen) return;
      if (!priced.setup?.total) {
        this.message = this.currentTheme().copy.errorGeneric;
        this.render();
        return;
      }
      this.replaceSetup(priced.setup);
      if (!this.customizedTiers.includes(setup.tier)) this.customizedTiers.push(setup.tier);
      this.message = null;
    } catch (error) {
      if (gen !== this.loadGen) return;
      this.message = this.errorText(error);
    }
    this.render();
  }

  private toggleBranch(category: string): void {
    this.expanded = this.expanded.includes(category)
      ? this.expanded.filter((item) => item !== category)
      : [...this.expanded, category];
    this.render();
  }

  private openQuoteProduct(id: string): void {
    this.cancelSearch();
    const product = this.findProduct(id);
    if (!product) return;
    this.quoteOpener = this.captureFocus();
    this.quoteTarget = { kind: "product", productId: id };
    this.quote = {
      kind: "product",
      title: product.name,
      totalLabel: formatPrice(product.price),
      name: "",
      email: "",
      error: null,
      requestId: null,
    };
    this.pendingFocus = { kind: "id", id: "quote-name", start: null, end: null };
    this.render();
  }

  private openQuoteSetup(tier: string): void {
    this.cancelSearch();
    const setup = this.setups.find((item) => item.tier === tier);
    if (!setup) return;
    this.quoteOpener = this.captureFocus();
    this.quoteTarget = { kind: "setup", tier };
    this.quote = {
      kind: "setup",
      title: setup.parts.map((part) => part.product.name).join(" + "),
      totalLabel: formatPrice(setup.total),
      name: "",
      email: "",
      error: null,
      requestId: null,
    };
    this.pendingFocus = { kind: "id", id: "quote-name", start: null, end: null };
    this.render();
  }

  private async submitQuote(form: HTMLFormElement): Promise<void> {
    if (!this.quote || !this.quoteTarget || this.quote.pending || this.quote.requestId) return;
    const data = new FormData(form);
    const name = String(data.get("name") ?? "").trim();
    const email = String(data.get("email") ?? "").trim();
    this.quote = { ...this.quote, name, email, error: null, pending: true };
    const contact = { name, email };
    const target = this.quoteTarget;
    const currentQuote = this.quote;
    this.render();
    try {
      const setup = target.kind === "setup" ? this.setups.find((item) => item.tier === target.tier) : undefined;
      if (target.kind === "setup" && !setup) {
        throw new RigError("invalid_quote", this.currentTheme().copy.unavailable, 400);
      }
      const response =
        target.kind === "product"
          ? await this.client.quote({ contact, product_id: target.productId })
          : await this.client.quote({ contact, setup });
      if (this.quote !== currentQuote) return;
      this.quote = { ...currentQuote, requestId: response.request_id, ack: response, pending: false };
      this.pendingFocus = {
        kind: "action",
        action: "close-quote",
        id: "",
        tier: "",
        role: "",
        category: "",
        q: "",
      };
    } catch (error) {
      if (this.quote !== currentQuote) return;
      this.quote = { ...currentQuote, error: this.errorText(error), pending: false };
    }
    this.render();
  }

  private linkFieldError(field: LinkField, input: HTMLInputElement): string | undefined {
    const value = input.value.trim();
    const copy = this.currentTheme().copy;
    const required = { url: copy.linkRequired, name: copy.nameRequired, email: copy.emailRequired, phone: copy.phoneRequired };
    const invalid = { url: copy.linkInvalid, name: copy.nameInvalid, email: copy.emailInvalid, phone: copy.phoneInvalid };
    if (!value) return required[field];
    if (field === "url") {
      try {
        const url = new URL(value);
        if (!["http:", "https:"].includes(url.protocol) || !url.hostname || url.username || url.password || value.length > 2048) return invalid.url;
      } catch { return invalid.url; }
    } else if (field === "email") {
      if (input.validity.typeMismatch || value.length > 254 || !/^[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+$/.test(value)) return invalid.email;
    } else if (field === "phone") {
      const digits = value.replace(/\D/g, "");
      if (!/^\+?(?:\d|\(\d{1,5}\)|[ .-])+$/.test(value) || digits.length < 7 || digits.length > 15 || value.length > 40) return invalid.phone;
    } else if (value.length > 120) return invalid.name;
    return undefined;
  }

  private async submitLink(form: HTMLFormElement): Promise<void> {
    if (this.linkPending || this.linkRequestId) return;
    this.linkError = null;
    this.linkErrors = {};
    for (const field of ["url", "name", "email", "phone"] as const) {
      const input = form.querySelector<HTMLInputElement>(`#link-${field}`);
      if (!input) return;
      const error = this.linkFieldError(field, input);
      if (error) this.linkErrors[field] = error;
    }
    const firstInvalid = Object.keys(this.linkErrors)[0];
    if (firstInvalid) {
      this.pendingFocus = { kind: "id", id: `link-${firstInvalid}`, start: null, end: null };
      this.render();
      return;
    }
    this.linkContact = { name: this.linkContact.name.trim(), email: this.linkContact.email.trim(), phone: this.linkContact.phone?.trim() };
    this.linkPending = true;
    this.render();
    const contact = this.linkContact;
    const finish = (result: Partial<NavigationView>): void => {
      const patch = { ...result, linkPending: false };
      // A sent request can complete after Back. Update its in-memory receipt
      // without putting another view's contact or response on the current form.
      for (const entry of this.historyViews.values()) {
        if (entry.view.linkContact === contact) Object.assign(entry.view, patch);
      }
      if (this.linkContact === contact) {
        Object.assign(this, patch);
        this.render();
      }
    };
    try {
      const response = await this.client.linkQuote({ url: this.linkUrl.trim(), note: "", contact });
      finish({ linkRequestId: response.request_id, linkAck: response });
    } catch (error) {
      finish({ linkError: this.errorText(error) });
    }
  }

  private async submitAsk(): Promise<void> {
    const productId = this.graph?.centre.id ?? this.selectedId;
    if (!productId || !this.askQuestion.trim() || this.askPending) return;
    const gen = this.loadGen;
    this.askPending = true;
    const setup = this.setups.find((item) => item.tier === this.activeTier) ?? this.setups[0];
    this.message = this.currentTheme().copy.loading;
    this.render();
    try {
      const response = await this.client.ask({
        product_id: productId,
        ...(setup ? { setup } : {}),
        question: this.askQuestion,
      });
      if (gen !== this.loadGen) return;
      this.askAnswer = response.answer;
      this.askCites = this.citeLabel(response.cites);
      this.message = null;
    } catch (error) {
      if (gen !== this.loadGen) return;
      this.message = this.errorText(error);
    }
    this.askPending = false;
    this.render();
  }

  private citeLabel(ids: string[]): string {
    const names = new Map<string, string>();
    if (this.graph) {
      names.set(this.graph.centre.id, this.graph.centre.name);
      for (const branch of this.graph.branches) {
        for (const product of branch.products) names.set(product.id, product.name);
      }
    }
    return ids.map((id) => names.get(id) ?? id).join(", ");
  }

  private findProduct(id: string): Product | null {
    if (this.product?.id === id) return this.product;
    const fromResults = this.results.find((item) => item.id === id);
    if (fromResults) return fromResults;
    for (const setup of this.setups) {
      const part = setup.parts.find((item) => item.product.id === id);
      if (part) return part.product;
    }
    if (this.graph) {
      if (this.graph.centre.id === id) return this.graph.centre;
      for (const branch of this.graph.branches) {
        const product = branch.products.find((item) => item.id === id);
        if (product) return product;
      }
    }
    const option = this.swap?.options.find((item) => item.id === id);
    return option ?? null;
  }

  private errorText(error: unknown): string {
    if (error instanceof RigError) return error.message;
    if (error instanceof Error && error.message) return error.message;
    return this.currentTheme().copy.errorGeneric;
  }
}

function withPart(setup: Setup, role: string, product: Product): Setup {
  const next: Setup = {
    tier: setup.tier,
    label: setup.label,
    parts: setup.parts.map((part) => (part.role === role ? { role, product } : part)),
    total: setup.total,
    why: setup.why,
  };
  if (setup.badge) next.badge = setup.badge;
  return next;
}

function ensureThemeFonts(href: string): void {
  const links = document.querySelectorAll("link[data-tervory-rig-font]");
  for (const link of links) {
    if (link.getAttribute("data-tervory-rig-font") === href) return;
  }
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = href;
  link.setAttribute("data-tervory-rig-font", href);
  document.head.appendChild(link);
}
