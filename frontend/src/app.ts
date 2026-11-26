import type {
  Brightness,
  ImageRecord,
  LibraryRoot,
  PickerUnavailableReason,
  ScanStatus,
  Temperature,
} from "./api_client";
import {
  clearIndex,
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

type BrightnessFilter = Brightness | "any";
type TemperatureFilter = Temperature | "any";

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

function option(value: string, label: string): HTMLOptionElement {
  const item = document.createElement("option");
  item.value = value;
  item.textContent = label;
  return item;
}

function brightnessFilter(value: string): BrightnessFilter {
  return value === "dark" || value === "medium" || value === "bright" ? value : "any";
}

function temperatureFilter(value: string): TemperatureFilter {
  return value === "warm" || value === "neutral" || value === "cool" ? value : "any";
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

  private readonly galleryView: GalleryView;
  private readonly galleryStage: HTMLElement;
  private readonly gallery: HTMLElement;
  private readonly searchInput: HTMLInputElement;
  private readonly favoritesInput: HTMLInputElement;
  private readonly brightnessSelect: HTMLSelectElement;
  private readonly temperatureSelect: HTMLSelectElement;
  private readonly statusLine: HTMLElement;
  private readonly folderPanel: HTMLElement;
  private readonly folderPath: HTMLInputElement;
  private readonly scanStatus: HTMLElement;
  private readonly rootsList: HTMLElement;
  private readonly allRootsItem: HTMLElement;

  constructor(root: HTMLElement) {
    const header = element("header", "terminal-header");
    const brandRow = element("div", "brand-row");
    const title = element("h1", "brand", "MoodSift");
    brandRow.append(title);
    header.append(brandRow);

    this.searchInput = element("input", "search-input");
    this.searchInput.type = "search";
    this.searchInput.placeholder = "Describe a scene, object, color, or mood";
    this.searchInput.setAttribute("aria-label", "Search images");
    header.append(this.searchInput);

    const controls = element("div", "toolbar");
    const favoriteLabel = element("label", "toggle");
    this.favoritesInput = element("input");
    this.favoritesInput.type = "checkbox";
    favoriteLabel.append(this.favoritesInput, document.createTextNode(" Favorites"));

    this.brightnessSelect = element("select", "select");
    this.brightnessSelect.setAttribute("aria-label", "Brightness filter");
    this.brightnessSelect.append(
      option("any", "Any brightness"),
      option("dark", "Dark"),
      option("medium", "Medium"),
      option("bright", "Bright"),
    );

    this.temperatureSelect = element("select", "select");
    this.temperatureSelect.setAttribute("aria-label", "Temperature filter");
    this.temperatureSelect.append(
      option("any", "Any temperature"),
      option("warm", "Warm"),
      option("neutral", "Neutral"),
      option("cool", "Cool"),
    );

    controls.append(
      favoriteLabel,
      this.brightnessSelect,
      this.temperatureSelect,
    );
    header.append(controls);

    this.folderPanel = element("section", "folder-panel");
    const logoContainer = element("div", "sidebar-logo");
    const logoSvg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    logoSvg.setAttribute("viewBox", "0 0 24 24");
    logoSvg.setAttribute("width", "28");
    logoSvg.setAttribute("height", "28");
    logoSvg.setAttribute("fill", "none");
    logoSvg.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    const rect1 = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    rect1.setAttribute("x", "2");
    rect1.setAttribute("y", "2");
    rect1.setAttribute("width", "8");
    rect1.setAttribute("height", "8");
    rect1.setAttribute("rx", "1.5");
    rect1.setAttribute("fill", "#60a5fa");
    rect1.setAttribute("opacity", "0.9");
    const rect2 = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    rect2.setAttribute("x", "14");
    rect2.setAttribute("y", "2");
    rect2.setAttribute("width", "8");
    rect2.setAttribute("height", "8");
    rect2.setAttribute("rx", "1.5");
    rect2.setAttribute("fill", "#60a5fa");
    rect2.setAttribute("opacity", "0.9");
    const rect3 = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    rect3.setAttribute("x", "2");
    rect3.setAttribute("y", "14");
    rect3.setAttribute("width", "8");
    rect3.setAttribute("height", "8");
    rect3.setAttribute("rx", "1.5");
    rect3.setAttribute("fill", "#3b82f6");
    rect3.setAttribute("opacity", "0.9");
    const rect4 = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    rect4.setAttribute("x", "14");
    rect4.setAttribute("y", "14");
    rect4.setAttribute("width", "8");
    rect4.setAttribute("height", "8");
    rect4.setAttribute("rx", "1.5");
    rect4.setAttribute("fill", "#3b82f6");
    rect4.setAttribute("opacity", "0.9");
    logoSvg.append(rect1, rect2, rect3, rect4);
    const logoText = element("span", "logo-text", "MOODSIFT");
    logoContainer.append(logoSvg, logoText);
    this.folderPanel.append(logoContainer);

    const folderTitle = element("h2", "panel-title", "Library folders");
    const folderRow = element("div", "folder-row");
    this.folderPath = element("input", "folder-input");
    this.folderPath.type = "text";
    this.folderPath.placeholder = "/path/to/your/images";
    this.folderPath.setAttribute("aria-label", "Folder path");
    const browseButton = element("button", "button", "Browse…");
    browseButton.type = "button";
    const scanButton = element("button", "button primary", "Scan folder");
    scanButton.type = "button";
    folderRow.append(this.folderPath, browseButton, scanButton);
    this.scanStatus = element("p", "status-line", "");
    this.rootsList = element("ul", "roots-list");
    this.allRootsItem = element("li", "root-item all");
    this.allRootsItem.append(
      element("span", "root-name", "All"),
      element("span", "root-count", ""),
    );
    this.allRootsItem.addEventListener("click", () => this.selectRoot(null));
    this.rootsList.append(this.allRootsItem);
    this.folderPanel.append(folderTitle, folderRow, this.scanStatus, this.rootsList);

    this.gallery = element("section", "gallery");
    this.gallery.setAttribute("aria-live", "polite");

    this.sentinelEl = element("div", "sentinel");
    this.gallery.append(this.sentinelEl);

    this.galleryStage = element("div", "gallery-stage");
    this.statusLine = element("p", "status-line gallery-status", "");
    this.galleryStage.append(this.gallery, this.statusLine);

    root.replaceChildren(header, this.folderPanel, this.galleryStage);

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
    this.favoritesInput.addEventListener("change", () => {
      this.favorites = this.favoritesInput.checked;
      void this.reload();
    });
    this.brightnessSelect.addEventListener("change", () => {
      this.brightness = brightnessFilter(this.brightnessSelect.value);
      void this.reload();
    });
    this.temperatureSelect.addEventListener("change", () => {
      this.temperature = temperatureFilter(this.temperatureSelect.value);
      void this.reload();
    });
    browseButton.addEventListener("click", () => {
      void this.browse();
    });
    scanButton.addEventListener("click", () => {
      void this.scan(this.folderPath.value);
    });

    this.setupSentinelObserver();

    void this.reload();
    void this.refreshRoots();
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
    this.requestSeq++;
    this.setGalleryLoading(true, "Loading images…");
    await this.loadPage(this.requestSeq);
  }

  private setGalleryLoading(isLoading: boolean, message?: string): void {
    if (isLoading) {
      this.galleryStage.classList.add("loading");
      this.statusLine.textContent = message ?? "Loading…";
    } else {
      this.galleryStage.classList.remove("loading");
      if (this.offset === 0) {
        this.statusLine.textContent =
          this.query.length > 0 ? "No matches." : "No images indexed yet.";
      }
    }
  }

  private async loadPage(seq: number): Promise<void> {
    if (this.loading || !this.hasMore) {
      return;
    }
    this.loading = true;
    if (this.offset === 0) {
      this.setGalleryLoading(true, "Loading images…");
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
      this.statusLine.textContent = "Saved.";
    } catch (error) {
      this.statusLine.textContent = messageFor(error);
    }
  }

  private async openImage(record: ImageRecord): Promise<void> {
    const opened = await openImage(record.id).catch(() => false);
    this.statusLine.textContent = opened
      ? "Opened the image."
      : "Could not open the image.";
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
      countEl.textContent = total > 0 ? ` (${total})` : "";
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
      const countEl = element("span", "root-count", root.image_count > 0 ? ` (${root.image_count})` : "");
      const openBtn = element("button", "button small", "Open");
      openBtn.type = "button";
      openBtn.disabled = !root.is_available;
      openBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        void this.openRoot(root.id);
      });

      const removeBtn = element("button", "button small danger", "×");
      removeBtn.type = "button";
      removeBtn.setAttribute("aria-label", `Remove folder ${folderName(root.root_path)}`);
      removeBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        void this.removeRoot(root.id);
      });

      if (!root.is_available) {
        const state = element("span", "root-state missing", "offline");
        item.append(nameEl, countEl, state, openBtn);
      } else {
        item.append(nameEl, countEl, openBtn, removeBtn);
      }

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
        this.setGalleryLoading(true, "Scanning folder…");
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
      const element = item as HTMLElement;
      const id = element.dataset.rootId;
      if (id === this.selectedRoot) {
        element.classList.add("selected");
      } else {
        element.classList.remove("selected");
      }
      if (this.scanningRootId === id) {
        element.classList.add("disabled");
      } else {
        element.classList.remove("disabled");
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
      this.scanStatus.textContent = `Scanning ${status.root_path}…`;
      return;
    }
    if (status.state === "completed") {
      const counts = `${String(status.indexed)} indexed, ${String(status.skipped)} unchanged, ${String(status.removed)} removed, ${String(status.failed)} failed`;
      this.scanStatus.textContent = `Finished ${status.root_path}: ${counts}`;
      return;
    }
    this.scanStatus.textContent = "Ready to scan.";
  }

  private confirmClear(): void {
    const confirmed = window.confirm(
      "Remove every indexed record and thumbnail? Your image files are never modified.",
    );
    if (!confirmed) {
      return;
    }
    void this.performClear();
  }

  private async performClear(): Promise<void> {
    try {
      await clearIndex();
      this.galleryView.clear();
      this.offset = 0;
      this.hasMore = false;
      this.statusLine.textContent = "Index cleared. Your image files were not touched.";
      await this.refreshRoots();
    } catch (error) {
      this.statusLine.textContent = messageFor(error);
    }
  }

  private async openRoot(rootId: string): Promise<void> {
    const opened = await openRoot(rootId).catch(() => false);
    this.statusLine.textContent = opened
      ? "Opened the folder."
      : "Could not open the folder.";
  }

  private async removeRoot(rootId: string): Promise<void> {
    const deleted = await deleteRoot(rootId).catch(() => false);
    if (!deleted) {
      this.statusLine.textContent = "Could not remove folder.";
      return;
    }
    this.statusLine.textContent = "Folder removed from index.";
    if (this.selectedRoot === rootId) {
      this.selectedRoot = null;
    }
    await this.refreshRoots();
    await this.reload();
  }
}

const root = document.querySelector<HTMLElement>("#app");

if (root === null) {
  throw new Error("Missing app root");
}

new MoodSiftApp(root);