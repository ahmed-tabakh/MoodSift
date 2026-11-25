import type {
  Brightness,
  ColorBucket,
  ImageRecord,
  LibraryRoot,
  Orientation,
  PickerUnavailableReason,
  ProvisioningStatus,
  ResolutionClass,
  ScanStatus,
  Temperature,
} from "./api_client";
import {
  clearIndex,
  listRoots,
  openParentFolder,
  pickFolder,
  readProvisioning,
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
const PROVISIONING_POLL_MS = 4000;

type BrightnessFilter = Brightness | "any";
type TemperatureFilter = Temperature | "any";
type OrientationFilter = Orientation | "any";
type ResolutionFilter = ResolutionClass | "any";
type ColorBucketFilter = ColorBucket | "any";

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
  return value === "dark" || value === "bright" ? value : "any";
}

function temperatureFilter(value: string): TemperatureFilter {
  return value === "warm" || value === "cool" ? value : "any";
}

function orientationFilter(value: string): OrientationFilter {
  return value === "ultrawide" || value === "landscape" || value === "square" || value === "portrait" ? value : "any";
}

function resolutionFilter(value: string): ResolutionFilter {
  return value === "4k_plus" || value === "2k" || value === "1080p" || value === "below_1080p" ? value : "any";
}

function colorBucketFilter(value: string): ColorBucketFilter {
  const buckets: ColorBucket[] = [
    "black", "white", "gray", "red", "orange", "yellow", "lime",
    "green", "teal", "cyan", "blue", "indigo", "violet", "magenta", "pink", "unknown"
  ];
  return buckets.includes(value as ColorBucket) ? (value as ColorBucketFilter) : "any";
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

class MoodSiftApp {
  private query = "";
  private brightness: BrightnessFilter = "any";
  private temperature: TemperatureFilter = "any";
  private orientation: OrientationFilter = "any";
  private resolution: ResolutionFilter = "any";
  private colorBucket: ColorBucketFilter = "any";
  private favorites = false;
  private offset = 0;
  private hasMore = true;
  private loading = false;
  private controller: AbortController | null = null;
  private debounce: number | null = null;
  private scanTimer: number | null = null;
  private provisioningTimer: number | null = null;

  private readonly galleryView: GalleryView;
  private readonly gallery: HTMLElement;
  private readonly searchInput: HTMLInputElement;
  private readonly favoritesInput: HTMLInputElement;
  private readonly brightnessSelect: HTMLSelectElement;
  private readonly temperatureSelect: HTMLSelectElement;
  private readonly orientationSelect: HTMLSelectElement;
  private readonly resolutionSelect: HTMLSelectElement;
  private readonly colorBucketSelect: HTMLSelectElement;
  private readonly statusLine: HTMLElement;
  private readonly moreButton: HTMLButtonElement;
  private readonly provisioningBadge: HTMLElement;
  private readonly folderPanel: HTMLElement;
  private readonly folderPath: HTMLInputElement;
  private readonly scanStatus: HTMLElement;
  private readonly rootsList: HTMLElement;

  constructor(root: HTMLElement) {
    const header = element("header", "app-header");
    const brandRow = element("div", "brand-row");
    const title = element("h1", "brand", "MoodSift");
    this.provisioningBadge = element("span", "badge", "Checking models…");
    brandRow.append(title, this.provisioningBadge);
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

    this.orientationSelect = element("select", "select");
    this.orientationSelect.setAttribute("aria-label", "Orientation filter");
    this.orientationSelect.append(
      option("any", "Any orientation"),
      option("ultrawide", "Ultrawide"),
      option("landscape", "Landscape"),
      option("square", "Square"),
      option("portrait", "Portrait"),
    );

    this.resolutionSelect = element("select", "select");
    this.resolutionSelect.setAttribute("aria-label", "Resolution filter");
    this.resolutionSelect.append(
      option("any", "Any resolution"),
      option("4k_plus", "4K+"),
      option("2k", "2K"),
      option("1080p", "1080p"),
      option("below_1080p", "Below 1080p"),
    );

    this.colorBucketSelect = element("select", "select");
    this.colorBucketSelect.setAttribute("aria-label", "Color filter");
    this.colorBucketSelect.append(
      option("any", "Any color"),
      option("black", "Black"),
      option("white", "White"),
      option("gray", "Gray"),
      option("red", "Red"),
      option("orange", "Orange"),
      option("yellow", "Yellow"),
      option("lime", "Lime"),
      option("green", "Green"),
      option("teal", "Teal"),
      option("cyan", "Cyan"),
      option("blue", "Blue"),
      option("indigo", "Indigo"),
      option("violet", "Violet"),
      option("magenta", "Magenta"),
      option("pink", "Pink"),
      option("unknown", "Unknown"),
    );

    const foldersButton = element("button", "button", "Folders");
    foldersButton.type = "button";
    const clearButton = element("button", "button danger", "Clear index");
    clearButton.type = "button";
    controls.append(
      favoriteLabel,
      this.brightnessSelect,
      this.temperatureSelect,
      this.orientationSelect,
      this.resolutionSelect,
      this.colorBucketSelect,
      foldersButton,
      clearButton,
    );
    header.append(controls);

    this.folderPanel = element("section", "folder-panel");
    this.folderPanel.hidden = true;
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
    this.folderPanel.append(folderTitle, folderRow, this.scanStatus, this.rootsList);

    this.gallery = element("section", "gallery");
    this.gallery.setAttribute("aria-live", "polite");

    const footer = element("div", "gallery-footer");
    this.statusLine = element("p", "status-line", "");
    this.moreButton = element("button", "button", "Load more");
    this.moreButton.type = "button";
    this.moreButton.hidden = true;
    footer.append(this.statusLine, this.moreButton);

    root.replaceChildren(header, this.folderPanel, this.gallery, footer);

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
      onOpenFolder: (record) => {
        void this.reveal(record);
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
    this.orientationSelect.addEventListener("change", () => {
      this.orientation = orientationFilter(this.orientationSelect.value);
      void this.reload();
    });
    this.resolutionSelect.addEventListener("change", () => {
      this.resolution = resolutionFilter(this.resolutionSelect.value);
      void this.reload();
    });
    this.colorBucketSelect.addEventListener("change", () => {
      this.colorBucket = colorBucketFilter(this.colorBucketSelect.value);
      void this.reload();
    });
    foldersButton.addEventListener("click", () => {
      this.folderPanel.hidden = !this.folderPanel.hidden;
      if (!this.folderPanel.hidden) {
        void this.refreshRoots();
      }
    });
    browseButton.addEventListener("click", () => {
      void this.browse();
    });
    scanButton.addEventListener("click", () => {
      void this.scan(this.folderPath.value);
    });
    this.moreButton.addEventListener("click", () => {
      void this.loadPage();
    });
    clearButton.addEventListener("click", () => {
      this.confirmClear();
    });

    void this.reload();
    void this.refreshRoots();
    void this.refreshProvisioning();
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
    this.moreButton.hidden = true;
    await this.loadPage();
  }

  private async loadPage(): Promise<void> {
    if (this.loading || !this.hasMore) {
      return;
    }
    this.loading = true;
    this.statusLine.textContent = "Searching…";
    this.controller?.abort();
    const controller = new AbortController();
    this.controller = controller;
    try {
      const page = await searchImages(
        {
          query: this.query,
          limit: PAGE_SIZE,
          offset: this.offset,
          favorites: this.favorites,
          brightness: this.brightness,
          temperature: this.temperature,
          orientation: this.orientation,
          resolution_class: this.resolution,
          color_bucket: this.colorBucket,
        },
        controller.signal,
      );
      if (controller.signal.aborted) {
        return;
      }
      this.galleryView.render(page.hits);
      this.offset += page.hits.length;
      this.hasMore = page.hits.length === PAGE_SIZE;
      this.moreButton.hidden = !this.hasMore;
      if (this.offset === 0) {
        this.statusLine.textContent =
          this.query.length > 0 ? "No matches." : "No images indexed yet.";
      } else {
        this.statusLine.textContent = `${String(this.offset)} images`;
      }
    } catch (error) {
      if (!isAbort(error)) {
        this.statusLine.textContent = messageFor(error);
      }
    } finally {
      if (this.controller === controller) {
        this.controller = null;
        this.loading = false;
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

  private async reveal(record: ImageRecord): Promise<void> {
    const opened = await openParentFolder(record.id).catch(() => false);
    this.statusLine.textContent = opened
      ? "Opened the containing folder."
      : "Could not open the folder.";
  }

  private async refreshProvisioning(): Promise<void> {
    if (this.provisioningTimer !== null) {
      window.clearTimeout(this.provisioningTimer);
      this.provisioningTimer = null;
    }
    try {
      const status = await readProvisioning();
      this.renderProvisioning(status);
      if (status.state === "missing") {
        this.provisioningTimer = window.setTimeout(() => {
          void this.refreshProvisioning();
        }, PROVISIONING_POLL_MS);
      }
    } catch (error) {
      this.provisioningBadge.textContent = messageFor(error);
    }
  }

  private renderProvisioning(status: ProvisioningStatus): void {
    if (status.state === "provisioned") {
      this.provisioningBadge.textContent = "Models ready · offline";
    } else if (status.state === "failed") {
      this.provisioningBadge.textContent = "Model download failed";
    } else {
      this.provisioningBadge.textContent = "Downloading models on first run…";
    }
  }

  private async refreshRoots(): Promise<void> {
    try {
      const roots = await listRoots();
      this.renderRoots(roots);
    } catch (error) {
      this.scanStatus.textContent = messageFor(error);
    }
  }

  private renderRoots(roots: LibraryRoot[]): void {
    this.rootsList.replaceChildren();
    if (roots.length === 0) {
      const empty = element("li", "root-empty", "No folders indexed yet.");
      this.rootsList.append(empty);
      return;
    }
    for (const root of roots) {
      const item = element("li", "root-item");
      const label = element("span", "root-path", root.root_path);
      const state = element(
        "span",
        root.is_available ? "root-state" : "root-state missing",
        root.is_available ? "available" : "offline",
      );
      const rescan = element("button", "button small", "Rescan");
      rescan.type = "button";
      rescan.addEventListener("click", () => {
        this.folderPath.value = root.root_path;
        void this.scan(root.root_path);
      });
      item.append(label, state, rescan);
      this.rootsList.append(item);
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
      this.pollScan();
    } catch (error) {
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
      await this.refreshRoots();
      await this.reload();
    } catch (error) {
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
      this.moreButton.hidden = true;
      this.statusLine.textContent = "Index cleared. Your image files were not touched.";
      await this.refreshRoots();
    } catch (error) {
      this.statusLine.textContent = messageFor(error);
    }
  }
}

const root = document.querySelector<HTMLElement>("#app");

if (root === null) {
  throw new Error("Missing app root");
}

new MoodSiftApp(root);
