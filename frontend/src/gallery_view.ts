import type { ImageRecord, SearchHit } from "./api_client";
import { thumbnailUrl } from "./api_client";

export interface GalleryCallbacks {
  onFavorite(record: ImageRecord, favorite: boolean): void;
  onTagClick(tag: string): void;
  onAddTag(record: ImageRecord, tag: string): void;
  onRemoveTag(record: ImageRecord, tag: string): void;
  onOpenImage(record: ImageRecord): void;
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

function fileName(path: string): string {
  const parts = path.split(/[\\/]/);
  const last = parts[parts.length - 1];
  return last !== undefined && last.length > 0 ? last : path;
}

function tagLabel(record: ImageRecord): string {
  if (record.color.status === "extracted") {
    return `${record.color.brightness} · ${record.color.temperature}`;
  }
  return "color unavailable";
}

function sceneTagNames(record: ImageRecord): string[] {
  const names: string[] = [];
  for (const tag of record.analysis.scene_tags) {
    if (!names.includes(tag.tag)) {
      names.push(tag.tag);
    }
    if (names.length === 4) {
      break;
    }
  }
  return names;
}

export class GalleryView {
  private readonly container: HTMLElement;
  private readonly callbacks: GalleryCallbacks;
  private readonly observer: IntersectionObserver;

  constructor(container: HTMLElement, callbacks: GalleryCallbacks) {
    this.container = container;
    this.callbacks = callbacks;
    this.observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) {
            continue;
          }
          const target = entry.target;
          if (target instanceof HTMLImageElement) {
            this.activateImage(target);
          }
          this.observer.unobserve(target);
        }
      },
      { rootMargin: "320px" },
    );
  }

  clear(): void {
    this.observer.disconnect();
    this.container.replaceChildren();
  }

  render(hits: SearchHit[]): void {
    for (const hit of hits) {
      this.container.append(this.buildCard(hit.record, hit.relevance_score));
    }
  }

  update(record: ImageRecord): void {
    const selector = `[data-image-id="${CSS.escape(record.id)}"]`;
    const existing = this.container.querySelector(selector);
    if (existing === null) {
      return;
    }
    for (const image of existing.querySelectorAll("img")) {
      this.observer.unobserve(image);
    }
    existing.replaceWith(this.buildCard(record, null));
  }

  private activateImage(image: HTMLImageElement): void {
    const source = image.dataset.src;
    if (source !== undefined) {
      image.src = source;
      delete image.dataset.src;
    }
  }

  private buildCard(record: ImageRecord, relevance: number | null): HTMLElement {
    const card = element("article", "card");
    card.dataset.imageId = record.id;

    const frame = element("div", "card-frame");
    const image = element("img", "card-image");
    image.alt = fileName(record.file_path);
    image.loading = "lazy";
    image.decoding = "async";
    image.width = 320;
    image.height = 240;
    image.dataset.src = thumbnailUrl(record.id, 320);
    this.observer.observe(image);
    frame.append(image);
    card.append(frame);

    const body = element("div", "card-body");

    const heading = element("div", "card-heading");
    const title = element("h2", "card-title", fileName(record.file_path));
    title.title = record.file_path;
    const favorite = element(
      "button",
      record.is_favorite ? "favorite active" : "favorite",
      record.is_favorite ? "★" : "☆",
    );
    favorite.type = "button";
    favorite.setAttribute("aria-pressed", String(record.is_favorite));
    favorite.setAttribute(
      "aria-label",
      record.is_favorite ? "Remove from favorites" : "Add to favorites",
    );
    favorite.addEventListener("click", (e) => {
      e.stopPropagation();
      this.callbacks.onFavorite(record, !record.is_favorite);
    });
    heading.append(title, favorite);
    body.append(heading);

    const facts = element("p", "card-facts");
    const detail = `${String(record.width)}×${String(record.height)} · ${tagLabel(record)}`;
    const source = relevance === null ? "" : ` · ${String(Math.round(relevance * 100))}%`;
    facts.textContent = `${detail}${source}`;
    body.append(facts);

    const sceneTags = sceneTagNames(record);
    if (sceneTags.length > 0) {
      const chips = element("div", "chip-row");
      for (const name of sceneTags) {
        const chip = element("button", "chip", name);
        chip.type = "button";
        chip.addEventListener("click", (e) => {
          e.stopPropagation();
          this.callbacks.onTagClick(name);
        });
        chips.append(chip);
      }
      body.append(chips);
    }

    if (record.manual_tags.length > 0) {
      const manual = element("div", "chip-row manual");
      for (const name of record.manual_tags) {
        const chip = element("button", "chip removable", `${name} ×`);
        chip.type = "button";
        chip.setAttribute("aria-label", `Remove tag ${name}`);
        chip.addEventListener("click", (e) => {
          e.stopPropagation();
          this.callbacks.onRemoveTag(record, name);
        });
        manual.append(chip);
      }
      body.append(manual);
    }

    const tagRow = element("div", "tag-row");
    const addButton = element("button", "tag-add-button", "+");
    addButton.type = "button";
    addButton.setAttribute("aria-label", "Add custom tag");
    addButton.addEventListener("click", (e) => {
      e.stopPropagation();
      this.showTagInput(tagRow, addButton, record);
    });
    tagRow.append(addButton);
    body.append(tagRow);

    card.addEventListener("dblclick", () => {
      this.callbacks.onOpenImage(record);
    });

    card.append(body);
    return card;
  }

  private showTagInput(
    tagRow: HTMLElement,
    addButton: HTMLButtonElement,
    record: ImageRecord,
  ): void {
    addButton.hidden = true;
    const form = element("form", "tag-form");
    const input = element("input", "tag-input");
    input.type = "text";
    input.placeholder = "Add tag";
    input.maxLength = 64;
    input.setAttribute("aria-label", `Add tag for ${fileName(record.file_path)}`);
    const save = element("button", "button small", "Save");
    save.type = "submit";
    form.append(input, save);

    const cleanup = () => {
      form.remove();
      addButton.hidden = false;
    };

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const value = input.value.trim();
      if (value.length === 0) {
        cleanup();
        return;
      }
      this.callbacks.onAddTag(record, value);
      cleanup();
    });

    input.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        cleanup();
      }
    });

    tagRow.append(form);
    input.focus();
  }
}