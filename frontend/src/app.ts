import type {
  Brightness,
  ImageRecord,
  LibraryRoot,
  PickerUnavailableReason,
  ScanStatus,
  Temperature,
} from "./api_client";
import {
  deleteRoot,
  listRoots,
  openImage,
  openRoot,
  pickFolder,
  readScanStatus,
  searchImages,
  startScan,
  updateAnnotations,
} from "./api_client";
import { GalleryView } from "./gallery_view";
import "./styles.css";

const SEARCH_DEBOUNCE_MS = 300;
const PAGE_SIZE = 48;
const SCAN_POLL_MS = 750;
const SVG_NS = "http://www.w3.org/2000/svg";
const SIDEBAR_STORAGE_KEY = "moodsift.sidebarCollapsed";

type BrightnessFilter = Brightness | "any";
type TemperatureFilter = Temperature | "any";

const BRIGHTNESS_OPTIONS: ReadonlyArray<{ value: BrightnessFilter; label: string }> = [
  { value: "any", label: "All" },
  { value: "dark", label: "Dark" },
  { value: "medium", label: "Medium" },
  { value: "bright", label: "Bright" },
];

const TEMPERATURE_OPTIONS: ReadonlyArray<{ value: TemperatureFilter; label: string }> = [
  { value: "any", label: "All" },
  { value: "cool", label: "Cool" },
  { value: "neutral", label: "Neutral" },
  { value: "warm", label: "Warm" },
];

function readSidebarState(): boolean {
  try {
    const value = window.localStorage.getItem(SIDEBAR_STORAGE_KEY);
    return value === "true";
  } catch {
    return false;
  }
}

function writeSidebarState(collapsed: boolean): void {
  try {
    window.localStorage.setItem(SIDEBAR_STORAGE_KEY, String(collapsed));
  } catch {
    return;
  }
}

function element<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className?: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (className !== undefined) {
    node.className = className;
  }
  if (text !== undefined) {
    node.textContent = text;
  }
  return node;
}

function svgNode<K extends keyof SVGElementTagNameMap>(
  tag: K,
  attrs: Record<string, string>,
): SVGElementTagNameMap[K] {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    node.setAttribute(key, value);
  }
  return node;
}

function buildLogoSvg(): SVGSVGElement {
  const svg = svgNode("svg", {
    viewBox: "0 0 24 24",
    width: "18",
    height: "18",
    fill: "none",
    "aria-hidden": "true",
  });
  svg.append(
    svgNode("rect", { x: "2", y: "2", width: "8.5", height: "8.5", rx: "2", fill: "#60a5fa" }),
    svgNode("rect", { x: "13.5", y: "2", width: "8.5", height: "8.5", rx: "2", fill: "#60a5fa" }),
    svgNode("rect", { x: "2", y: "13.5", width: "8.5", height: "8.5", rx: "2", fill: "#3b82f6" }),
    svgNode("rect", { x: "13.5", y: "13.5", width: "8.5", height: "8.5", rx: "2", fill: "#3b82f6" }),
  );
  return svg;
}

function buildSearchSvg(): SVGSVGElement {
  const svg = svgNode("svg", {
    viewBox: "0 0 24 24",
    width: "16",
    height: "16",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": "2",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    "aria-hidden": "true",
    class: "search-icon",
  });
  svg.append(
    svgNode("circle", { cx: "11", cy: "11", r: "7" }),
    svgNode("line", { x1: "20", y1: "20", x2: "16.65", y2: "16.65" }),
  );
  return svg;
}

function buildSidebarIconSvg(): SVGSVGElement {
  const svg = svgNode("svg", {
    viewBox: "0 0 24 24",
    width: "16",
    height: "16",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": "1.8",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    "aria-hidden": "true",
  });
  svg.append(
    svgNode("rect", { x: "3", y: "4", width: "18", height: "16", rx: "2.5" }),
    svgNode("line", { x1: "9", y1: "4", x2: "9", y2: "20" }),
  );
  return svg;
}

function messageFor(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong.";
}

function pickerUnavailableMessage(reason: PickerUnavailableReason): string {
  if (reason === "NO_TK") {
    return "Folder picker unavailable: install python3-tk on the server, or type a path such as /mnt/c/Users/you/Pictures.";
  }
  if (reason === "NO_DISPLAY") {
    return "Folder picker unavailable: no desktop display. Type a path instead.";
  }
  return "Folder picker unavailable: install python3-tk, zenity, or kdialog. Type a path instead.";
}

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

function folderName(path: string): string {
  const parts = path.replace(/[\\/]+$/, "").split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

class MoodSiftApp {
  private query = "";
  private brightness: BrightnessFilter = "any";
  private temperature: TemperatureFilter = "any";
  private favorites = false;
  private selectedRoot: string | null = null;
  private offset = 0;
  private hasMore = true;
  private loading = false;
  private controller: AbortController | null = null;
  private debounce: number | null = null;
  private scanTimer: number | null = null;
  private sentinelObserver: IntersectionObserver | null = null;
  private sentinelEl: HTMLDivElement | null = null;
  private scanningRootId: string | null = null;
  private requestSeq = 0;
  private autoScannedRoots = new Set<string>();
  private isUserSelection = false;
  private isScanning = false;

  private readonly rootEl: HTMLElement;
  private sidebarCollapsed: boolean;
  private readonly galleryView: GalleryView;
  private readonly galleryStage: HTMLElement;
  private readonly gallery: HTMLElement;
  private readonly searchInput: HTMLInputElement;
  private readonly favoritesButton: HTMLButtonElement;
  private readonly brightnessButtons = new Map<BrightnessFilter, HTMLButtonElement>();
  private readonly temperatureButtons = new Map<TemperatureFilter, HTMLButtonElement>();
  private readonly statusLine: HTMLElement;
  private readonly folderPanel: HTMLElement;
  private readonly sidebarInner: HTMLElement;
  private readonly collapseSidebarButton: HTMLButtonElement;
  private readonly expandSidebarButton: HTMLButtonElement;
  private readonly folderPath: HTMLInputElement;
  private readonly scanStatus: HTMLElement;
  private readonly rootsList: HTMLElement;
  private readonly allRootsItem: HTMLElement;

  constructor(root: HTMLElement) {
    this.rootEl = root;
    this.sidebarCollapsed = readSidebarState();

    this.folderPanel = element("aside", "folder-panel");

    const sidebarBrand = element("div", "sidebar-brand");
    const logoContainer = element("div", "sidebar-logo");
    const logoBadge = element("span", "logo-mark");
    logoBadge.append(buildLogoSvg());
    const logoText = element("span", "logo-text", "MOODSIFT");
    logoContainer.append(logoBadge, logoText);

    this.collapseSidebarButton = element("button", "sidebar-collapse-btn");
    this.collapseSidebarButton.type = "button";
    this.collapseSidebarButton.setAttribute("title", "Hide sidebar (Ctrl+B)");
    this.collapseSidebarButton.setAttribute("aria-label", "Hide sidebar");
    this.collapseSidebarButton.setAttribute("aria-expanded", "true");
    this.collapseSidebarButton.append(buildSidebarIconSvg());
    this.collapseSidebarButton.addEventListener("click", () => {
      this.setSidebarCollapsed(!this.sidebarCollapsed);
    });

    sidebarBrand.append(logoContainer, this.collapseSidebarButton);

    const addSection = element("div", "sidebar-section");
    const addTitle = element("h2", "panel-title", "Add folder");
    this.folderPath = element("input", "folder-input");
    this.folderPath.type = "text";
    this.folderPath.placeholder = "/path/to/your/images";
    this.folderPath.setAttribute("aria-label", "Folder path");

    const folderActions = element("div", "folder-actions");
    const browseButton = element("button", "button", "Browse…");
    browseButton.type = "button";
    const scanButton = element("button", "button primary", "Scan folder");
    scanButton.type = "button";
    folderActions.append(browseButton, scanButton);

    this.scanStatus = element("p", "status-line scan-status", "");
    addSection.append(addTitle, this.folderPath, folderActions, this.scanStatus);

    const librarySection = element("div", "sidebar-section library-section");
    const folderTitle = element("h2", "panel-title", "Library folders");
    this.rootsList = element("ul", "roots-list");
    this.allRootsItem = element("li", "root-item all");
    this.allRootsItem.append(
      element("span", "root-name", "All Photographs"),
      element("span", "root-count", ""),
    );
    this.allRootsItem.addEventListener("click", () => this.selectRoot(null));
    this.rootsList.append(this.allRootsItem);
    librarySection.append(folderTitle, this.rootsList);

    this.sidebarInner = element("div", "sidebar-inner");
    this.sidebarInner.append(sidebarBrand, addSection, librarySection);
    this.folderPanel.append(this.sidebarInner);

    const mainArea = element("div", "main-area");
    const header = element("header", "terminal-header");

    this.expandSidebarButton = element("button", "sidebar-expand-btn");
    this.expandSidebarButton.type = "button";
    this.expandSidebarButton.setAttribute("title", "Show sidebar (Ctrl+B)");
    this.expandSidebarButton.setAttribute("aria-label", "Show sidebar");
    this.expandSidebarButton.setAttribute("aria-expanded", "false");
    this.expandSidebarButton.setAttribute("aria-hidden", "true");
    this.expandSidebarButton.tabIndex = -1;
    this.expandSidebarButton.append(buildSidebarIconSvg());
    this.expandSidebarButton.addEventListener("click", () => {
      this.setSidebarCollapsed(!this.sidebarCollapsed);
    });

    const searchWrap = element("div", "search-wrap");
    this.searchInput = element("input", "search-input");
    this.searchInput.type = "search";
    this.searchInput.placeholder = "Describe a scene, object, color, or mood…";
    this.searchInput.setAttribute("aria-label", "Search images");
    searchWrap.append(buildSearchSvg(), this.searchInput);

    const searchRow = element("div", "search-row");
    searchRow.append(this.expandSidebarButton, searchWrap);

    const controls = element("div", "toolbar");

    this.favoritesButton = element("button", "filter-pill favorite-pill");
    this.favoritesButton.type = "button";
    this.favoritesButton.setAttribute("aria-pressed", "false");
    const starGlyph = element("span", "pill-star", "★");
    starGlyph.setAttribute("aria-hidden", "true");
    this.favoritesButton.append(starGlyph, document.createTextNode("Favorites"));

    const brightnessGroup = element("div", "filter-group");
    brightnessGroup.setAttribute("role", "group");
    brightnessGroup.setAttribute("aria-label", "Brightness filter");
    brightnessGroup.append(element("span", "filter-label", "Luma"));
    for (const item of BRIGHTNESS_OPTIONS) {
      const btn = element("button", "segment-pill", item.label);
      btn.type = "button";
      btn.setAttribute("aria-pressed", item.value === this.brightness ? "true" : "false");
      if (item.value === this.brightness) {
        btn.classList.add("active");
      }
      btn.addEventListener("click", () => {
        if (this.brightness === item.value) {
          return;
        }
        this.brightness = item.value;
        this.syncFilterPills();
        void this.reload();
      });
      this.brightnessButtons.set(item.value, btn);
      brightnessGroup.append(btn);
    }

    const temperatureGroup = element("div", "filter-group");
    temperatureGroup.setAttribute("role", "group");
    temperatureGroup.setAttribute("aria-label", "Temperature filter");
    temperatureGroup.append(element("span", "filter-label", "Temp"));
    for (const item of TEMPERATURE_OPTIONS) {
      const btn = element("button", "segment-pill", item.label);
      btn.type = "button";
      btn.setAttribute("aria-pressed", item.value === this.temperature ? "true" : "false");
      if (item.value === this.temperature) {
        btn.classList.add("active");
      }
      btn.addEventListener("click", () => {
        if (this.temperature === item.value) {
          return;
        }
        this.temperature = item.value;
        this.syncFilterPills();
        void this.reload();
      });
      this.temperatureButtons.set(item.value, btn);
      temperatureGroup.append(btn);
    }

    controls.append(this.favoritesButton, brightnessGroup, temperatureGroup);
    header.append(searchRow, controls);

    this.galleryStage = element("div", "gallery-stage");
    this.gallery = element("section", "gallery");
    this.gallery.setAttribute("aria-live", "polite");
    this.statusLine = element("p", "status-line gallery-status", "");
    this.sentinelEl = element("div", "sentinel");

    this.galleryStage.append(this.gallery, this.statusLine, this.sentinelEl);
    mainArea.append(header, this.galleryStage);

    root.replaceChildren(this.folderPanel, mainArea);

    this.galleryView = new GalleryView(this.gallery, {
      onFavorite: (record, favorite) => {
        void this.annotate(record, record.manual_tags, favorite);
      },
      onTagClick: (tag) => {
        this.searchInput.value = tag;
        this.query = tag;
        void this.reload();
      },
      onAddTag: (record, tag) => {
        if (record.manual_tags.includes(tag)) {
          return;
        }
        void this.annotate(record, [...record.manual_tags, tag], record.is_favorite);
      },
      onRemoveTag: (record, tag) => {
        void this.annotate(
          record,
          record.manual_tags.filter((item) => item !== tag),
          record.is_favorite,
        );
      },
      onOpenImage: (record) => {
        void this.openImage(record);
      },
    });

    this.searchInput.addEventListener("input", () => {
      this.query = this.searchInput.value;
      this.scheduleSearch();
    });
    this.favoritesButton.addEventListener("click", () => {
      this.favorites = !this.favorites;
      this.syncFilterPills();
      void this.reload();
    });
    browseButton.addEventListener("click", () => {
      void this.browse();
    });
    scanButton.addEventListener("click", () => {
      void this.scan(this.folderPath.value);
    });

    this.setupSentinelObserver();

    this.setSidebarCollapsed(this.sidebarCollapsed, false);

    window.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key === "b") {
        event.preventDefault();
        this.setSidebarCollapsed(!this.sidebarCollapsed);
      }
    });

    void this.reload();
    void this.refreshRoots();
  }

  private syncFilterPills(): void {
    this.favoritesButton.classList.toggle("active", this.favorites);
    this.favoritesButton.setAttribute("aria-pressed", this.favorites ? "true" : "false");

    for (const [value, btn] of this.brightnessButtons.entries()) {
      const active = value === this.brightness;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    }

    for (const [value, btn] of this.temperatureButtons.entries()) {
      const active = value === this.temperature;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    }
  }

  private setupSentinelObserver(): void {
    this.sentinelObserver = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting && this.hasMore && !this.loading) {
            void this.loadPage(this.requestSeq);
          }
        }
      },
      { rootMargin: "200px" },
    );
    if (this.sentinelEl) {
      this.sentinelObserver.observe(this.sentinelEl);
    }
  }

  private scheduleSearch(): void {
    if (this.debounce !== null) {
      window.clearTimeout(this.debounce);
    }
    this.debounce = window.setTimeout(() => {
      this.debounce = null;
      void this.reload();
    }, SEARCH_DEBOUNCE_MS);
  }

  private async reload(): Promise<void> {
    this.controller?.abort();
    this.controller = null;
    this.loading = false;
    this.offset = 0;
    this.hasMore = true;
    this.galleryView.clear();
    if (this.sentinelObserver && this.sentinelEl) {
      this.sentinelObserver.observe(this.sentinelEl);
    }
    this.requestSeq++;
    this.statusLine.textContent = "";
    this.setGalleryLoading(true);
    await this.loadPage(this.requestSeq);
  }

  private setGalleryLoading(isLoading: boolean): void {
    this.galleryStage.classList.toggle("loading", isLoading);
  }

  private async loadPage(seq: number): Promise<void> {
    if (this.loading || !this.hasMore) {
      return;
    }
    this.loading = true;
    if (this.offset === 0) {
      this.setGalleryLoading(true);
    }
    this.controller?.abort();
    const controller = new AbortController();
    this.controller = controller;
    try {
      const rootId = this.selectedRoot === null ? "any" : this.selectedRoot;
      const page = await searchImages(
        {
          query: this.query,
          limit: PAGE_SIZE,
          offset: this.offset,
          favorites: this.favorites,
          brightness: this.brightness,
          temperature: this.temperature,
          root_id: rootId,
        },
        controller.signal,
      );
      if (controller.signal.aborted) {
        return;
      }
      if (seq !== this.requestSeq) {
        return;
      }
      this.galleryView.render(page.hits);
      this.offset += page.hits.length;
      this.hasMore = page.hits.length === PAGE_SIZE;
      if (this.offset === 0) {
        this.statusLine.textContent =
          this.query.length > 0 ? "No matches." : "No images indexed yet.";
      } else {
        this.statusLine.textContent = "";
      }
      if (!this.hasMore && this.sentinelObserver && this.sentinelEl) {
        this.sentinelObserver.unobserve(this.sentinelEl);
      }
    } catch (error) {
      if (!isAbort(error) && seq === this.requestSeq) {
        this.statusLine.textContent = messageFor(error);
      }
    } finally {
      if (this.controller === controller && seq === this.requestSeq) {
        this.controller = null;
        this.loading = false;
        this.setGalleryLoading(false);
      }
    }
  }

  private async annotate(
    record: ImageRecord,
    manualTags: string[],
    favorite: boolean,
  ): Promise<void> {
    try {
      const updated = await updateAnnotations(record.id, manualTags, favorite);
      this.galleryView.update(updated);
      this.statusLine.textContent = "";
    } catch (error) {
      this.statusLine.textContent = messageFor(error);
    }
  }

  private async openImage(record: ImageRecord): Promise<void> {
    const opened = await openImage(record.id).catch(() => false);
    if (!opened) {
      this.scanStatus.textContent = "Could not open the image.";
    }
  }

  private async refreshRoots(): Promise<void> {
    try {
      const roots = await listRoots();
      this.renderRoots(roots);
      this.updateAllRootsCount(roots);
    } catch (error) {
      this.scanStatus.textContent = messageFor(error);
    }
  }

  private updateAllRootsCount(roots: LibraryRoot[]): void {
    const total = roots.reduce((sum, r) => sum + r.image_count, 0);
    const countEl = this.allRootsItem.querySelector(".root-count");
    if (countEl) {
      countEl.textContent = total > 0 ? String(total) : "";
    }
  }

  private renderRoots(roots: LibraryRoot[]): void {
    const existing = this.rootsList.querySelectorAll("li:not(.all)");
    existing.forEach((el) => el.remove());

    if (roots.length === 0) {
      const empty = element("li", "root-empty", "No folders indexed yet.");
      this.rootsList.append(empty);
      return;
    }
    for (const root of roots) {
      const item = element("li", "root-item");
      item.dataset.rootId = root.id;

      const nameEl = element("span", "root-name", folderName(root.root_path));
      nameEl.title = root.root_path;
      const countEl = element(
        "span",
        "root-count",
        root.image_count > 0 ? String(root.image_count) : "",
      );

      const actions = element("div", "root-actions");
      const openBtn = element("button", "button small root-action", "Open");
      openBtn.type = "button";
      openBtn.disabled = !root.is_available;
      openBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        void this.openRoot(root.id);
      });

      const removeBtn = element("button", "button small danger root-action", "×");
      removeBtn.type = "button";
      removeBtn.setAttribute("aria-label", `Remove folder ${folderName(root.root_path)}`);
      removeBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        void this.removeRoot(root.id);
      });

      if (!root.is_available) {
        const state = element("span", "root-state missing", "offline");
        actions.append(state, openBtn, removeBtn);
      } else {
        actions.append(openBtn, removeBtn);
      }

      item.append(nameEl, countEl, actions);

      item.addEventListener("click", () => {
        this.selectRoot(root.id, true);
      });
      this.rootsList.append(item);
    }
    this.updateSelection();
  }

  private selectRoot(rootId: string | null, userInitiated = false): void {
    this.selectedRoot = rootId;
    this.updateSelection();
    if (rootId !== null) {
      if (userInitiated) {
        this.isUserSelection = true;
        void this.maybeScanRoot(rootId);
      } else {
        void this.reload();
      }
    } else {
      void this.reload();
    }
  }

  private async maybeScanRoot(rootId: string): Promise<void> {
    if (!this.isUserSelection) {
      return;
    }
    if (this.autoScannedRoots.has(rootId)) {
      this.isUserSelection = false;
      await this.reload();
      return;
    }
    if (this.isScanning) {
      this.isUserSelection = false;
      return;
    }
    try {
      const roots = await listRoots();
      const root = roots.find((r) => r.id === rootId);
      if (root && root.is_available && root.image_count === 0) {
        this.isScanning = true;
        this.scanningRootId = rootId;
        this.setGalleryLoading(true);
        this.folderPath.value = root.root_path;
        await this.scan(root.root_path);
        this.autoScannedRoots.add(rootId);
        this.scanningRootId = null;
        return;
      }
    } catch {
      void 0;
    } finally {
      this.isScanning = false;
      this.isUserSelection = false;
      if (this.scanTimer === null) {
        this.setGalleryLoading(false);
      }
    }
    await this.reload();
  }

  private updateSelection(): void {
    const items = this.rootsList.querySelectorAll("li.root-item");
    items.forEach((item) => {
      const node = item as HTMLElement;
      const id = node.dataset.rootId;
      if (id === this.selectedRoot) {
        node.classList.add("selected");
      } else {
        node.classList.remove("selected");
      }
      if (this.scanningRootId === id) {
        node.classList.add("disabled");
      } else {
        node.classList.remove("disabled");
      }
    });
    if (this.selectedRoot === null) {
      this.allRootsItem.classList.add("selected");
    } else {
      this.allRootsItem.classList.remove("selected");
    }
  }

  private async browse(): Promise<void> {
    try {
      const outcome = await pickFolder();
      if (outcome.status === "picked") {
        this.folderPath.value = outcome.path;
        this.scanStatus.textContent = "";
        return;
      }
      if (outcome.status === "cancelled") {
        this.scanStatus.textContent = "No folder selected. Type a path instead.";
        return;
      }
      this.scanStatus.textContent = pickerUnavailableMessage(outcome.reason);
    } catch (error) {
      this.scanStatus.textContent = messageFor(error);
    }
  }

  private async scan(path: string): Promise<void> {
    const target = path.trim();
    if (target.length === 0) {
      this.scanStatus.textContent = "Choose a folder first.";
      return;
    }
    try {
      this.setGalleryLoading(true);
      const status = await startScan(target);
      this.renderScanStatus(status);
      if (status.state === "running") {
        this.pollScan();
      } else {
        this.setGalleryLoading(false);
      }
    } catch (error) {
      this.setGalleryLoading(false);
      this.scanStatus.textContent = messageFor(error);
    }
  }

  private pollScan(): void {
    if (this.scanTimer !== null) {
      window.clearTimeout(this.scanTimer);
    }
    this.scanTimer = window.setTimeout(() => {
      this.scanTimer = null;
      void this.readScan();
    }, SCAN_POLL_MS);
  }

  private async readScan(): Promise<void> {
    try {
      const status = await readScanStatus();
      this.renderScanStatus(status);
      if (status.state === "running") {
        this.pollScan();
        return;
      }
      if (status.state === "failed") {
        this.setGalleryLoading(false);
        this.scanStatus.textContent = `Scan failed: ${status.error ?? "unknown error"}`;
        return;
      }
      await this.refreshRoots();
      if (status.state === "completed" && status.root_path) {
        const roots = await listRoots();
        const matched = roots.find((r) => r.root_path === status.root_path);
        if (matched) {
          this.selectRoot(matched.id, false);
          return;
        }
      }
      await this.reload();
    } catch (error) {
      this.setGalleryLoading(false);
      this.scanStatus.textContent = messageFor(error);
    }
  }

  private renderScanStatus(status: ScanStatus): void {
    if (status.state === "failed") {
      this.scanStatus.textContent = `Scan failed: ${status.error ?? "unknown error"}`;
      return;
    }
    if (status.state === "running") {
      this.scanStatus.textContent = `Scanning ${folderName(status.root_path)}…`;
      return;
    }
    if (status.state === "completed") {
      const counts = `${String(status.indexed)} indexed, ${String(status.skipped)} unchanged, ${String(status.removed)} removed, ${String(status.failed)} failed`;
      this.scanStatus.textContent = `Done (${folderName(status.root_path)}): ${counts}`;
      return;
    }
    this.scanStatus.textContent = "Ready to scan.";
  }

  private async openRoot(rootId: string): Promise<void> {
    const opened = await openRoot(rootId).catch(() => false);
    this.scanStatus.textContent = opened
      ? "Opened the folder."
      : "Could not open the folder.";
  }

  private async removeRoot(rootId: string): Promise<void> {
    const deleted = await deleteRoot(rootId).catch(() => false);
    if (!deleted) {
      this.scanStatus.textContent = "Could not remove folder.";
      return;
    }
    this.scanStatus.textContent = "Folder removed from index.";
    if (this.selectedRoot === rootId) {
      this.selectedRoot = null;
    }
    await this.refreshRoots();
    await this.reload();
  }

  private setSidebarCollapsed(collapsed: boolean, persist = true): void {
    this.sidebarCollapsed = collapsed;
    this.rootEl.classList.toggle("sidebar-collapsed", collapsed);
    this.collapseSidebarButton.setAttribute("aria-expanded", String(!collapsed));
    this.expandSidebarButton.setAttribute("aria-expanded", String(collapsed));
    this.collapseSidebarButton.tabIndex = collapsed ? -1 : 0;
    this.expandSidebarButton.tabIndex = collapsed ? 0 : -1;
    this.expandSidebarButton.setAttribute("aria-hidden", String(!collapsed));
    this.folderPanel.setAttribute("aria-hidden", String(collapsed));
    this.folderPanel.inert = collapsed;
    if (persist) {
      writeSidebarState(collapsed);
    }
  }
}

const root = document.querySelector<HTMLElement>("#app");

if (root === null) {
  throw new Error("Missing app root");
}

new MoodSiftApp(root);