import { LOCAL_MEALS, parseMealCatalog } from "./meals";
import { mergeUnlocked } from "./updates";
import type { Meal } from "./types";
import { APP_VERSION, isNewerVersion } from "./version";

const CATALOG_KEY = "allison-dairy-free-planner.catalog.v3";
const SYNC_KEY = "allison-dairy-free-planner.sync.v1";

export type SyncSource = "cloud" | "saved" | "local";

export interface SyncRecord {
  at: string;
  source: SyncSource;
  mealCount: number;
}

export interface SyncResult {
  meals: Meal[];
  source: SyncSource;
  at: string;
  reloaded: boolean;
  detail: string;
}

function readCatalog(): Meal[] | null {
  try {
    const raw = localStorage.getItem(CATALOG_KEY);
    if (!raw) return null;
    return parseMealCatalog(JSON.parse(raw));
  } catch {
    return null;
  }
}

export function readSyncRecord(): SyncRecord | null {
  try {
    const raw = localStorage.getItem(SYNC_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<SyncRecord>;
    if (!parsed.at || !parsed.source || typeof parsed.mealCount !== "number") return null;
    return { at: parsed.at, source: parsed.source, mealCount: parsed.mealCount };
  } catch {
    return null;
  }
}

function writeSync(meals: Meal[], source: SyncSource): SyncRecord {
  const record = { at: new Date().toISOString(), source, mealCount: meals.length };
  localStorage.setItem(CATALOG_KEY, JSON.stringify({ version: APP_VERSION, meals }));
  localStorage.setItem(SYNC_KEY, JSON.stringify(record));
  return record;
}

export function loadStartingMeals(): Meal[] {
  const saved = readCatalog();
  return mergeUnlocked(saved ?? LOCAL_MEALS);
}

async function fetchJson(path: string): Promise<unknown> {
  const response = await fetch(`${path}?t=${Date.now()}`, { cache: "no-store" });
  if (!response.ok) throw new Error("missing");
  return response.json();
}

export async function syncCatalog(): Promise<SyncResult> {
  try {
    const versionPayload = await fetchJson("./version.json");
    const remoteVersion =
      versionPayload && typeof versionPayload === "object" && typeof (versionPayload as { version?: unknown }).version === "string"
        ? (versionPayload as { version: string }).version
        : "";
    if (remoteVersion && isNewerVersion(remoteVersion, APP_VERSION)) {
      window.location.reload();
      return {
        meals: currentOrLocal(),
        source: "cloud",
        at: new Date().toISOString(),
        reloaded: true,
        detail: "A newer app version was found. Reloading.",
      };
    }

    const catalog = parseMealCatalog(await fetchJson("./meals.json"));
    if (!catalog) throw new Error("invalid catalog");
    const meals = mergeUnlocked(catalog);
    const record = writeSync(meals, "cloud");
    return {
      meals,
      source: "cloud",
      at: record.at,
      reloaded: false,
      detail: `${meals.length} dairy-free meals synced.`,
    };
  } catch {
    const saved = readCatalog();
    const meals = mergeUnlocked(saved ?? LOCAL_MEALS);
    const source: SyncSource = saved ? "saved" : "local";
    const record = writeSync(meals, source);
    return {
      meals,
      source,
      at: record.at,
      reloaded: false,
      detail: saved
        ? "The live catalog did not load. Using the last saved meals."
        : "The live catalog did not load. Using the meals stored in the app.",
    };
  }
}

function currentOrLocal(): Meal[] {
  return readCatalog() ?? LOCAL_MEALS;
}
