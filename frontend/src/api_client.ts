export type Brightness = "dark" | "medium" | "bright";
export type Temperature = "warm" | "neutral" | "cool";
export type Saturation = "muted" | "balanced" | "vibrant";

export type Orientation = "ultrawide" | "landscape" | "square" | "portrait";
export type ResolutionClass = "4k_plus" | "2k" | "1080p" | "below_1080p";
export type ColorBucket =
  | "black"
  | "white"
  | "gray"
  | "red"
  | "orange"
  | "yellow"
  | "lime"
  | "green"
  | "teal"
  | "cyan"
  | "blue"
  | "indigo"
  | "violet"
  | "magenta"
  | "pink"
  | "unknown";

export interface SceneTag {
  tag: string;
  score: number;
}

export interface DetectedObject {
  label: string;
  score: number;
  bbox: { x1: number; y1: number; x2: number; y2: number };
}

export interface ColorProfile {
  status: "extracted";
  dominant_hex: string;
  palette_hex: string[];
  brightness: Brightness;
  temperature: Temperature;
  saturation: Saturation;
}

export interface ColorFailure {
  status: "failed";
  error: string;
}

export type ColorResult = ColorProfile | ColorFailure;

export interface VisionAnalysisSuccess {
  status: "analyzed";
  reasoning: string;
  objects: DetectedObject[];
  scene_tags: SceneTag[];
  model_version: string;
}

export interface MetadataOnlyAnalysis {
  status: "metadata_only";
  scene_tags: SceneTag[];
  sources: string[];
  fallback_reason: string;
  model_version: string;
}

export type StoredAnalysis = VisionAnalysisSuccess | MetadataOnlyAnalysis;

export interface ImageRecord {
  id: string;
  root_id: string;
  sha256: string;
  file_path: string;
  width: number;
  height: number;
  file_size_bytes: number;
  file_mtime_ms: number;
  color: ColorResult;
  analysis: StoredAnalysis;
  metadata_tags: SceneTag[];
  manual_tags: string[];
  is_favorite: boolean;
  indexed_at_ms: number;
}

export interface SearchHit {
  record: ImageRecord;
  relevance_score: number;
  matched_source: "fts5" | "vector" | "hybrid" | "recent_browse";
}

export interface SearchPage {
  query: string;
  hits: SearchHit[];
  limit: number;
  offset: number;
}

export interface LibraryRoot {
  id: string;
  root_path: string;
  is_available: boolean;
  last_scanned_ms: number;
  device_id: string | null;
  image_count: number;
}

export type ScanState = "idle" | "running" | "completed" | "failed";

export interface ScanStatus {
  state: ScanState;
  root_path: string;
  indexed: number;
  upgraded: number;
  skipped: number;
  failed: number;
  removed: number;
  embedding_failures: number;
  error: string | null;
}

export type PickerUnavailableReason = "NO_TK" | "NO_DISPLAY" | "NO_DIALOG_TOOL";

export type PickerOutcome =
  | { status: "picked"; path: string }
  | { status: "cancelled" }
  | { status: "unavailable"; reason: PickerUnavailableReason };

export interface SearchRequest {
  query: string;
  limit: number;
  offset: number;
  favorites: boolean;
  brightness: Brightness | "any";
  temperature: Temperature | "any";
  root_id: string | "any";
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function asString(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function asNumber(value: unknown, fallback = 0): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

function asStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) {
    return [];
  }
  return value.filter((item): item is string => typeof item === "string");
}

function asBrightness(value: unknown): Brightness {
  return value === "dark" || value === "bright" ? value : "medium";
}

function asTemperature(value: unknown): Temperature {
  return value === "warm" || value === "cool" ? value : "neutral";
}

function asSaturation(value: unknown): Saturation {
  return value === "muted" || value === "vibrant" ? value : "balanced";
}

function parseSceneTags(value: unknown): SceneTag[] {
  if (!Array.isArray(value)) {
    return [];
  }
  const tags: SceneTag[] = [];
  for (const item of value) {
    if (isRecord(item) && typeof item.tag === "string") {
      tags.push({ tag: item.tag, score: asNumber(item.score) });
    }
  }
  return tags;
}

function parseColor(value: unknown): ColorResult {
  if (!isRecord(value)) {
    return { status: "failed", error: "missing_color" };
  }
  if (value.status === "extracted" && typeof value.dominant_hex === "string") {
    return {
      status: "extracted",
      dominant_hex: value.dominant_hex,
      palette_hex: asStringArray(value.palette_hex),
      brightness: asBrightness(value.brightness),
      temperature: asTemperature(value.temperature),
      saturation: asSaturation(value.saturation),
    };
  }
  return { status: "failed", error: asString(value.error, "unknown") };
}

function parseAnalysis(value: unknown): StoredAnalysis {
  const raw = isRecord(value) ? value : {};
  const sceneTags = parseSceneTags(raw.scene_tags);
  if (raw.status === "analyzed") {
    return {
      status: "analyzed",
      reasoning: asString(raw.reasoning),
      objects: [],
      scene_tags: sceneTags,
      model_version: asString(raw.model_version),
    };
  }
  return {
    status: "metadata_only",
    scene_tags: sceneTags,
    sources: asStringArray(raw.sources),
    fallback_reason: asString(raw.fallback_reason, "unknown"),
    model_version: asString(raw.model_version),
  };
}

function parseRecord(value: unknown): ImageRecord | null {
  if (!isRecord(value) || typeof value.id !== "string" || typeof value.file_path !== "string") {
    return null;
  }
  return {
    id: value.id,
    root_id: asString(value.root_id),
    sha256: asString(value.sha256),
    file_path: value.file_path,
    width: asNumber(value.width),
    height: asNumber(value.height),
    file_size_bytes: asNumber(value.file_size_bytes),
    file_mtime_ms: asNumber(value.file_mtime_ms),
    color: parseColor(value.color),
    analysis: parseAnalysis(value.analysis),
    metadata_tags: parseSceneTags(value.metadata_tags),
    manual_tags: asStringArray(value.manual_tags),
    is_favorite: value.is_favorite === true,
    indexed_at_ms: asNumber(value.indexed_at_ms),
  };
}

function parseHit(value: unknown): SearchHit | null {
  if (!isRecord(value)) {
    return null;
  }
  const record = parseRecord(value.record);
  if (record === null) {
    return null;
  }
  const source = value.matched_source;
  const matched =
    source === "fts5" || source === "vector" || source === "hybrid"
      ? source
      : "recent_browse";
  return {
    record,
    relevance_score: asNumber(value.relevance_score),
    matched_source: matched,
  };
}

export function parseSearchPage(value: unknown): SearchPage {
  if (!isRecord(value) || !Array.isArray(value.hits)) {
    throw new Error("Invalid search response");
  }
  const hits: SearchHit[] = [];
  for (const item of value.hits) {
    const hit = parseHit(item);
    if (hit !== null) {
      hits.push(hit);
    }
  }
  return {
    query: asString(value.query),
    hits,
    limit: asNumber(value.limit, hits.length),
    offset: asNumber(value.offset),
  };
}

function parseRoot(value: unknown): LibraryRoot | null {
  if (!isRecord(value) || typeof value.id !== "string" || typeof value.root_path !== "string") {
    return null;
  }
  return {
    id: value.id,
    root_path: value.root_path,
    is_available: value.is_available === true,
    last_scanned_ms: asNumber(value.last_scanned_ms),
    device_id: typeof value.device_id === "string" ? value.device_id : null,
    image_count: asNumber(value.image_count),
  };
}

export function parseRoots(value: unknown): LibraryRoot[] {
  if (!Array.isArray(value)) {
    throw new Error("Invalid roots response");
  }
  const roots: LibraryRoot[] = [];
  for (const item of value) {
    const root = parseRoot(item);
    if (root !== null) {
      roots.push(root);
    }
  }
  return roots;
}

export function parseScanStatus(value: unknown): ScanStatus {
  if (!isRecord(value)) {
    throw new Error("Invalid scan response");
  }
  const state = value.state;
  const normalized: ScanState =
    state === "running" || state === "completed" || state === "failed" ? state : "idle";
  return {
    state: normalized,
    root_path: asString(value.root_path),
    indexed: asNumber(value.indexed),
    upgraded: asNumber(value.upgraded),
    skipped: asNumber(value.skipped),
    failed: asNumber(value.failed),
    removed: asNumber(value.removed),
    embedding_failures: asNumber(value.embedding_failures),
    error: typeof value.error === "string" ? value.error : null,
  };
}

export function parseImageRecord(value: unknown): ImageRecord {
  const record = parseRecord(value);
  if (record === null) {
    throw new Error("Invalid image response");
  }
  return record;
}

async function requestJson(path: string, init?: RequestInit): Promise<unknown> {
  const response = await fetch(path, init);
  if (!response.ok) {
    throw new Error(`Request failed: ${response.status}`);
  }
  return (await response.json()) as unknown;
}

function jsonInit(method: "POST" | "DELETE", body: unknown, signal?: AbortSignal): RequestInit {
  const init: RequestInit = {
    method,
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(body),
  };
  if (signal !== undefined) {
    init.signal = signal;
  }
  return init;
}

export async function searchImages(
  request: SearchRequest,
  signal: AbortSignal,
): Promise<SearchPage> {
  const params = new URLSearchParams();
  if (request.query.length > 0) {
    params.set("q", request.query);
  }
  params.set("limit", String(request.limit));
  params.set("offset", String(request.offset));
  params.set("favorites", String(request.favorites));
  if (request.brightness !== "any") {
    params.set("brightness", request.brightness);
  }
  if (request.temperature !== "any") {
    params.set("temperature", request.temperature);
  }
  if (request.root_id !== "any") {
    params.set("root_id", request.root_id);
  }
  const payload = await requestJson(`/api/search?${params.toString()}`, {
    headers: { Accept: "application/json" },
    signal,
  });
  return parseSearchPage(payload);
}

export async function listRoots(): Promise<LibraryRoot[]> {
  return parseRoots(await requestJson("/api/roots", { headers: { Accept: "application/json" } }));
}

export async function startScan(path: string): Promise<ScanStatus> {
  return parseScanStatus(await requestJson("/api/roots/scan", jsonInit("POST", { path })));
}

export async function readScanStatus(): Promise<ScanStatus> {
  return parseScanStatus(
    await requestJson("/api/roots/scan", { headers: { Accept: "application/json" } }),
  );
}

export async function pickFolder(): Promise<PickerOutcome> {
  const payload = await requestJson("/api/folders/pick", jsonInit("POST", {}));
  return parsePickerOutcome(payload);
}

export function parsePickerOutcome(value: unknown): PickerOutcome {
  if (!isRecord(value)) {
    throw new Error("Invalid picker response");
  }
  if (value.status === "picked" && typeof value.path === "string") {
    return { status: "picked", path: value.path };
  }
  if (value.status === "cancelled") {
    return { status: "cancelled" };
  }
  if (value.status === "unavailable") {
    const reason = value.reason;
    if (
      reason === "NO_TK" ||
      reason === "NO_DISPLAY" ||
      reason === "NO_DIALOG_TOOL"
    ) {
      return { status: "unavailable", reason };
    }
  }
  throw new Error("Invalid picker response");
}

export async function updateAnnotations(
  imageId: string,
  manualTags: string[],
  isFavorite: boolean,
): Promise<ImageRecord> {
  const payload = await requestJson(
    `/api/images/${encodeURIComponent(imageId)}/annotations`,
    jsonInit("POST", { manual_tags: manualTags, is_favorite: isFavorite }),
  );
  return parseImageRecord(payload);
}

export async function openImage(imageId: string): Promise<boolean> {
  const payload = await requestJson(
    `/api/images/${encodeURIComponent(imageId)}/open`,
    jsonInit("POST", {}),
  );
  return isRecord(payload) && payload.opened === true;
}

export async function openFolder(imageId: string): Promise<boolean> {
  const payload = await requestJson(
    `/api/images/${encodeURIComponent(imageId)}/open-folder`,
    jsonInit("POST", {}),
  );
  return isRecord(payload) && payload.opened === true;
}

export async function openRoot(rootId: string): Promise<boolean> {
  const payload = await requestJson(
    `/api/roots/${encodeURIComponent(rootId)}/open`,
    jsonInit("POST", {}),
  );
  return isRecord(payload) && payload.opened === true;
}

export async function deleteRoot(rootId: string): Promise<boolean> {
  const payload = await requestJson(
    `/api/roots/${encodeURIComponent(rootId)}`,
    jsonInit("DELETE", {}),
  );
  return isRecord(payload) && payload.deleted === true;
}

export async function clearIndex(): Promise<void> {
  await requestJson("/api/clear", jsonInit("POST", { confirm: true }));
}

export function thumbnailUrl(imageId: string, size = 320): string {
  return `/api/images/${encodeURIComponent(imageId)}/thumbnail?size=${String(size)}`;
}
