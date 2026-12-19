import type { Goal, Meal } from "./types";

export const GOALS: Goal[] = ["High Protein", "Anti-Inflammatory", "Quick Prep", "Balanced Energy"];

export function mealMatchesGoal(meal: Meal, goal: Goal): boolean {
  if (goal === "Quick Prep") return meal.prepMinutes < 20;
  if (goal === "High Protein") return meal.tags.includes("High Protein") || meal.protein >= 25;
  return meal.tags.includes(goal);
}

export function mealMatchesGoals(meal: Meal, goals: Goal[]): boolean {
  return goals.every((goal) => mealMatchesGoal(meal, goal));
}
