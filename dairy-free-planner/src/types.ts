export type MealCategory = "Breakfast" | "Lunch" | "Dinner" | "Snacks";

export type Goal = "High Protein" | "Anti-Inflammatory" | "Quick Prep" | "Balanced Energy";

export type DietaryTag = Goal | "Gluten-Free";

export type DietFilter = "All" | "High Protein" | "Quick Prep" | "Anti-Inflammatory" | "Gluten-Free";

export type WeekDay = "Mon" | "Tue" | "Wed" | "Thu" | "Fri" | "Sat" | "Sun";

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

export type WeekPlan = Record<WeekDay, string[]>;

export interface PlannerState {
  week: WeekPlan;
  activeDay: WeekDay;
  filter: DietFilter;
  query: string;
  category: "All" | MealCategory;
  checkedGroceries: Record<string, boolean>;
}
