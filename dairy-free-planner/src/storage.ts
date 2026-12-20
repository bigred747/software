import type { DietFilter, MealCategory, PlannerState, WeekDay, WeekPlan } from "./types";

const STORAGE_KEY = "allison-dairy-free-planner.v1";

export const DAYS: WeekDay[] = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const FILTERS: DietFilter[] = ["All", "High Protein", "Quick Prep", "Anti-Inflammatory", "Gluten-Free"];
const CATEGORIES: Array<"All" | MealCategory> = ["All", "Breakfast", "Lunch", "Dinner", "Snacks"];

export function emptyWeek(): WeekPlan {
  return { Mon: [], Tue: [], Wed: [], Thu: [], Fri: [], Sat: [], Sun: [] };
}

export function todayKey(): WeekDay {
  return DAYS[(new Date().getDay() + 6) % 7];
}

export const EMPTY_STATE: PlannerState = {
  week: emptyWeek(),
  activeDay: "Mon",
  filter: "All",
  query: "",
  category: "All",
  checkedGroceries: {},
};

function isDay(value: unknown): value is WeekDay {
  return typeof value === "string" && DAYS.includes(value as WeekDay);
}

function isFilter(value: unknown): value is DietFilter {
  return typeof value === "string" && FILTERS.includes(value as DietFilter);
}

function isCategory(value: unknown): value is "All" | MealCategory {
  return typeof value === "string" && CATEGORIES.includes(value as "All" | MealCategory);
}

function readIds(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((id): id is string => typeof id === "string") : [];
}

function readWeek(value: unknown, fallbackIds: string[]): WeekPlan {
  const week = emptyWeek();
  if (value && typeof value === "object") {
    for (const day of DAYS) {
      week[day] = readIds((value as Partial<WeekPlan>)[day]);
    }
  }
  const hasMeals = DAYS.some((day) => week[day].length > 0);
  if (!hasMeals && fallbackIds.length > 0) week[todayKey()] = fallbackIds;
  return week;
}

export function loadPlannerState(): PlannerState {
  const blank = { ...EMPTY_STATE, week: emptyWeek(), activeDay: todayKey() };
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return blank;
    const parsed = JSON.parse(raw) as Partial<PlannerState> & { plannedIds?: unknown; goals?: unknown };
    return {
      week: readWeek(parsed.week, readIds(parsed.plannedIds)),
      activeDay: isDay(parsed.activeDay) ? parsed.activeDay : todayKey(),
      filter: isFilter(parsed.filter) ? parsed.filter : "All",
      query: typeof parsed.query === "string" ? parsed.query : "",
      category: isCategory(parsed.category) ? parsed.category : "All",
      checkedGroceries:
        parsed.checkedGroceries && typeof parsed.checkedGroceries === "object"
          ? parsed.checkedGroceries
          : {},
    };
  } catch {
    return blank;
  }
}

export function savePlannerState(state: PlannerState): boolean {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    return localStorage.getItem(STORAGE_KEY) !== null;
  } catch {
    return false;
  }
}
