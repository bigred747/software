import type { DietFilter, Meal } from "./types";

export const FILTERS: DietFilter[] = ["All", "High Protein", "Quick Prep", "Anti-Inflammatory", "Gluten-Free"];

export function mealMatchesFilter(meal: Meal, filter: DietFilter): boolean {
  if (filter === "All") return true;
  if (filter === "Quick Prep") return meal.prepMinutes < 20 || meal.tags.includes("Quick Prep");
  if (filter === "High Protein") return meal.tags.includes("High Protein") || meal.protein >= 25;
  return meal.tags.includes(filter);
}

export function mealMatchesQuery(meal: Meal, query: string): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  const haystack = [meal.title, meal.category, meal.dairyFreeSwapNote, ...meal.tags, ...meal.ingredients]
    .join(" ")
    .toLowerCase();
  return haystack.includes(needle);
}
