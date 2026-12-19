import type { Goal, MealCategory, PlannerState } from "./types";

const STORAGE_KEY = "allison-dairy-free-planner.v1";

const GOALS: Goal[] = ["High Protein", "Anti-Inflammatory", "Quick Prep", "Balanced Energy"];
const CATEGORIES: Array<"All" | MealCategory> = ["All", "Breakfast", "Lunch", "Dinner", "Snacks"];

export const EMPTY_STATE: PlannerState = {
  plannedIds: [],
  goals: [],
  category: "All",
  checkedGroceries: {},
};

function isGoal(value: unknown): value is Goal {
  return typeof value === "string" && GOALS.includes(value as Goal);
}

function isCategory(value: unknown): value is "All" | MealCategory {
  return typeof value === "string" && CATEGORIES.includes(value as "All" | MealCategory);
}

export function loadPlannerState(): PlannerState {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return EMPTY_STATE;
    const parsed = JSON.parse(raw) as Partial<PlannerState>;
    return {
      plannedIds: Array.isArray(parsed.plannedIds)
        ? parsed.plannedIds.filter((id): id is string => typeof id === "string")
        : [],
      goals: Array.isArray(parsed.goals) ? parsed.goals.filter(isGoal) : [],
      category: isCategory(parsed.category) ? parsed.category : "All",
      checkedGroceries:
        parsed.checkedGroceries && typeof parsed.checkedGroceries === "object"
          ? parsed.checkedGroceries
          : {},
    };
  } catch {
    return EMPTY_STATE;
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
