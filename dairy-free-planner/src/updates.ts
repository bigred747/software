import { dairySafeMeals, installMeals, parseRecipeList } from "./meals";
import { RESERVE_CATEGORIES, RESERVE_RECIPES } from "./reserve";
import type { Meal } from "./types";

const UNLOCK_KEY = "allison-dairy-free-planner.unlocked.v1";
const UPDATE_KEY = "allison-dairy-free-planner.recipe-update.v1";

export interface RecipeUpdate {
  meals: Meal[];
  added: Meal[];
  remaining: number;
  ok: boolean;
  detail: string;
}

function readUnlocked(): Meal[] {
  try {
    const raw = localStorage.getItem(UNLOCK_KEY);
    if (!raw) return [];
    return parseRecipeList(JSON.parse(raw)) ?? [];
  } catch {
    return [];
  }
}

function writeUnlocked(meals: Meal[]): boolean {
  try {
    localStorage.setItem(UNLOCK_KEY, JSON.stringify(meals));
    return true;
  } catch {
    return false;
  }
}

export function readRecipeUpdateStatus(): { ok: boolean; detail: string } | null {
  try {
    const raw = localStorage.getItem(UPDATE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { ok?: unknown; detail?: unknown };
    if (typeof parsed.ok !== "boolean" || typeof parsed.detail !== "string") return null;
    return { ok: parsed.ok, detail: parsed.detail };
  } catch {
    return null;
  }
}

function writeRecipeUpdateStatus(ok: boolean, detail: string) {
  localStorage.setItem(UPDATE_KEY, JSON.stringify({ ok, detail }));
}

export function mergeUnlocked(base: Meal[]): Meal[] {
  const seen = new Set(base.map((meal) => meal.id));
  const extra = readUnlocked().filter((meal) => !seen.has(meal.id));
  return installMeals([...base, ...extra]);
}

async function loadReserve(): Promise<Meal[]> {
  try {
    const response = await fetch(`./new-recipes.json?t=${Date.now()}`, { cache: "no-store" });
    if (!response.ok) throw new Error("missing");
    const parsed = parseRecipeList(await response.json());
    if (parsed) return parsed;
  } catch {
    // Use the recipes stored in the app when the live file cannot be reached.
  }
  return dairySafeMeals(RESERVE_RECIPES);
}

export async function addRecipesOnUpdate(base: Meal[]): Promise<RecipeUpdate> {
  const reserve = await loadReserve();
  const current = mergeUnlocked(base);
  const known = new Set(current.map((meal) => meal.id));
  const waiting = reserve.filter((meal) => !known.has(meal.id));
  const added: Meal[] = [];
  for (const category of RESERVE_CATEGORIES) {
    const next = waiting.find((meal) => meal.category === category && !added.some((item) => item.id === meal.id));
    if (next) added.push(next);
  }
  const unlocked = [...readUnlocked(), ...added];
  const saved = writeUnlocked(unlocked);
  const meals = installMeals([...base, ...unlocked.filter((meal) => !base.some((item) => item.id === meal.id))]);
  const remaining = reserve.filter((meal) => !meals.some((item) => item.id === meal.id)).length;
  if (!saved) {
    const detail = "New recipes could not be saved on this device.";
    writeRecipeUpdateStatus(false, detail);
    return { meals: current, added: [], remaining, ok: false, detail };
  }
  if (added.length === 0) {
    const detail = "No more new recipes are waiting. The current recipes are still here.";
    writeRecipeUpdateStatus(true, detail);
    return { meals, added, remaining, ok: true, detail };
  }
  const detail = `Added ${added.length} new recipes: ${added.map((meal) => meal.title).join(", ")}.`;
  writeRecipeUpdateStatus(true, detail);
  return { meals, added, remaining, ok: true, detail };
}
