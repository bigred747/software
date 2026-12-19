export type MealCategory = "Breakfast" | "Lunch" | "Dinner" | "Snacks";

export type Goal = "High Protein" | "Anti-Inflammatory" | "Quick Prep" | "Balanced Energy";

export type DietaryTag = Goal | "Gluten-Free";

export interface Meal {
  id: string;
  title: string;
  category: MealCategory;
  prepMinutes: number;
  calories: number;
  protein: number;
  carbs: number;
  fat: number;
  tags: DietaryTag[];
  dairyFreeSwapNote: string;
  ingredients: string[];
  instructions: string[];
}

export interface PlannerState {
  plannedIds: string[];
  goals: Goal[];
  category: "All" | MealCategory;
  checkedGroceries: Record<string, boolean>;
}
