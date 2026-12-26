export type LisaCategory = "Breakfast" | "Lunch" | "Dinner" | "Snacks";

export type LisaSlot = "Breakfast" | "Mid-morning" | "Lunch" | "Afternoon" | "Dinner" | "Evening";

export type LisaDay = "Mon" | "Tue" | "Wed" | "Thu" | "Fri" | "Sat" | "Sun";

export type GroceryAisle = "Produce" | "Lean Proteins" | "Grains/No-Rice Pantry" | "Herbs & Spices" | "Other";

export interface LisaRecipe {
  id: string;
  title: string;
  category: LisaCategory;
  prepMinutes: number;
  calories: number;
  protein: number;
  carbs: number;
  fat: number;
  sodium: number;
  flareSafe: boolean;
  gentleNote: string;
  ingredients: string[];
  instructions: string[];
}

export type LisaWeek = Record<LisaDay, Partial<Record<LisaSlot, string>>>;

export interface LisaState {
  week: LisaWeek;
  activeDay: LisaDay;
  category: "All" | LisaCategory;
  query: string;
  under20: boolean;
  flareMode: boolean;
  groceryIds: string[];
  checkedGroceries: Record<string, boolean>;
}
