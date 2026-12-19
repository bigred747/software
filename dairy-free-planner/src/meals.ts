import { mealDairyHits } from "./dairy";
import type { Meal } from "./types";

const MEAL_LIBRARY: Meal[] = [
  {
    id: "b1",
    title: "Creamy Chia & Almond Butter Berry Bowl",
    category: "Breakfast",
    prepMinutes: 10,
    calories: 410,
    protein: 16,
    carbs: 44,
    fat: 20,
    tags: ["Quick Prep", "Anti-Inflammatory", "Gluten-Free", "Balanced Energy"],
    dairyFreeSwapNote: "Unsweetened almond milk and coconut yogurt stand in for dairy yogurt.",
    ingredients: [
      "3 tbsp chia seeds",
      "3/4 cup unsweetened almond milk",
      "1/4 cup unsweetened coconut yogurt",
      "1 tbsp creamy almond butter",
      "1/2 cup fresh blueberries and raspberries",
      "1 tsp pure maple syrup",
    ],
    instructions: [
      "Whisk chia seeds, almond milk, and maple syrup in a bowl. Let sit 5 to 10 minutes until thick.",
      "Swirl in coconut yogurt.",
      "Top with berries and a drizzle of almond butter.",
    ],
  },
  {
    id: "b2",
    title: "Avocado & Smoked Salmon Sourdough Toast",
    category: "Breakfast",
    prepMinutes: 12,
    calories: 460,
    protein: 28,
    carbs: 36,
    fat: 23,
    tags: ["High Protein", "Quick Prep", "Anti-Inflammatory", "Balanced Energy"],
    dairyFreeSwapNote: "Smashed avocado replaces cream cheese.",
    ingredients: [
      "2 slices dairy-free sourdough bread",
      "1/2 ripe avocado",
      "3 oz wild-caught smoked salmon",
      "1 tsp lemon juice",
      "1 tbsp capers and fresh dill",
      "Pinch of red pepper flakes",
    ],
    instructions: [
      "Toast the sourdough until crisp.",
      "Mash avocado with lemon juice, salt, and pepper, then spread it on the toast.",
      "Layer smoked salmon on top and finish with capers, dill, and chili flakes.",
    ],
  },
  {
    id: "b3",
    title: "Spinach, Mushroom & Nutritional Yeast Scramble",
    category: "Breakfast",
    prepMinutes: 15,
    calories: 380,
    protein: 26,
    carbs: 14,
    fat: 24,
    tags: ["High Protein", "Quick Prep", "Gluten-Free", "Balanced Energy"],
    dairyFreeSwapNote: "Olive oil and nutritional yeast replace butter and cheddar.",
    ingredients: [
      "3 large eggs",
      "1 tbsp extra-virgin olive oil",
      "1 cup fresh baby spinach",
      "1/2 cup sliced cremini mushrooms",
      "1.5 tbsp nutritional yeast",
      "1/4 tsp garlic powder",
    ],
    instructions: [
      "Sauté mushrooms in olive oil over medium heat for 4 minutes.",
      "Add spinach and cook until wilted.",
      "Whisk eggs with nutritional yeast and garlic powder, pour into the skillet, and fold until softly set.",
    ],
  },
  {
    id: "l1",
    title: "Mediterranean Grilled Chicken & Tahini Bowl",
    category: "Lunch",
    prepMinutes: 20,
    calories: 540,
    protein: 42,
    carbs: 46,
    fat: 21,
    tags: ["High Protein", "Quick Prep", "Gluten-Free", "Anti-Inflammatory", "Balanced Energy"],
    dairyFreeSwapNote: "Lemon-tahini dressing replaces tzatziki and feta.",
    ingredients: [
      "5 oz grilled lemon-herb chicken breast",
      "3/4 cup cooked quinoa",
      "1/2 cup diced cucumber and cherry tomatoes",
      "1/4 cup Kalamata olives",
      "2 tbsp tahini, 1 tbsp lemon juice, and 1 tbsp warm water",
      "2 cups mixed greens",
    ],
    instructions: [
      "Arrange mixed greens and warm quinoa in a wide bowl.",
      "Top with sliced chicken, cucumber, tomatoes, and olives.",
      "Whisk tahini, lemon juice, water, and a pinch of salt, then drizzle over the bowl.",
    ],
  },
  {
    id: "l2",
    title: "Zesty Chickpea & Avocado Smash Lettuce Wraps",
    category: "Lunch",
    prepMinutes: 10,
    calories: 430,
    protein: 15,
    carbs: 48,
    fat: 20,
    tags: ["Quick Prep", "Gluten-Free", "Anti-Inflammatory", "Balanced Energy"],
    dairyFreeSwapNote: "Mashed avocado and Dijon mustard replace mayonnaise and cheese.",
    ingredients: [
      "1 cup canned chickpeas, rinsed and drained",
      "1/2 ripe avocado",
      "1 tsp Dijon mustard",
      "1 tbsp fresh lime juice",
      "1/4 cup finely diced celery and red onion",
      "4 large romaine or butter lettuce leaves",
    ],
    instructions: [
      "Mash chickpeas and avocado together until chunky.",
      "Stir in Dijon mustard, lime juice, celery, red onion, salt, and pepper.",
      "Scoop the mixture into lettuce leaves and serve.",
    ],
  },
  {
    id: "l3",
    title: "Turkey, Hummus & Roasted Red Pepper Wrap",
    category: "Lunch",
    prepMinutes: 10,
    calories: 470,
    protein: 34,
    carbs: 45,
    fat: 16,
    tags: ["High Protein", "Quick Prep", "Balanced Energy"],
    dairyFreeSwapNote: "Roasted garlic hummus replaces provolone and ranch.",
    ingredients: [
      "1 large dairy-free whole-grain or cassava tortilla",
      "4 oz sliced plain oven-roasted turkey breast",
      "3 tbsp roasted garlic hummus",
      "1/4 cup jarred roasted red peppers, sliced",
      "1 cup baby arugula",
    ],
    instructions: [
      "Spread hummus across the tortilla.",
      "Layer turkey, roasted red peppers, and arugula down the center.",
      "Roll tightly, slice in half, and serve.",
    ],
  },
  {
    id: "d1",
    title: "Herb-Crusted Salmon with Garlic Roasted Asparagus",
    category: "Dinner",
    prepMinutes: 25,
    calories: 560,
    protein: 40,
    carbs: 28,
    fat: 32,
    tags: ["High Protein", "Anti-Inflammatory", "Gluten-Free"],
    dairyFreeSwapNote: "Olive oil and fresh herbs replace compound butter.",
    ingredients: [
      "6 oz wild salmon fillet",
      "1 bunch asparagus, woody ends trimmed",
      "1/2 cup baby potatoes, halved",
      "2 tbsp extra-virgin olive oil",
      "2 cloves garlic, minced",
      "1 tbsp fresh parsley and lemon zest",
    ],
    instructions: [
      "Heat the oven to 400°F. Toss potatoes with 1 tbsp olive oil and roast for 12 minutes.",
      "Add salmon and asparagus. Drizzle with the remaining oil, garlic, salt, and pepper.",
      "Bake 12 to 14 minutes until the salmon flakes, then finish with lemon zest and parsley.",
    ],
  },
  {
    id: "d2",
    title: "Coconut Curry Lentil & Sweet Potato Stew",
    category: "Dinner",
    prepMinutes: 30,
    calories: 510,
    protein: 19,
    carbs: 68,
    fat: 18,
    tags: ["Anti-Inflammatory", "Gluten-Free", "Balanced Energy"],
    dairyFreeSwapNote: "Coconut milk makes the sauce without heavy cream.",
    ingredients: [
      "3/4 cup dry red lentils, rinsed",
      "1 medium sweet potato, cubed",
      "1 cup canned light coconut milk",
      "1.5 cups vegetable broth",
      "1 tbsp yellow curry powder and 1 tsp grated ginger",
      "2 cups fresh baby spinach",
    ],
    instructions: [
      "Simmer lentils, sweet potato, coconut milk, broth, curry powder, and ginger for 20 minutes.",
      "Stir until the sweet potatoes are tender and the lentils are creamy.",
      "Fold in spinach until wilted and season to taste.",
    ],
  },
  {
    id: "d3",
    title: "Garlic Ginger Beef & Broccoli Stir-Fry",
    category: "Dinner",
    prepMinutes: 20,
    calories: 530,
    protein: 38,
    carbs: 49,
    fat: 19,
    tags: ["High Protein", "Quick Prep", "Gluten-Free", "Balanced Energy"],
    dairyFreeSwapNote: "Sesame oil and coconut aminos add savor without dairy.",
    ingredients: [
      "5 oz flank steak, thinly sliced against the grain",
      "2 cups broccoli florets",
      "3/4 cup cooked jasmine or brown rice",
      "2 tbsp coconut aminos or tamari",
      "1 tsp toasted sesame oil",
      "1 tsp fresh grated ginger and 1 clove garlic",
    ],
    instructions: [
      "Sear the steak in sesame oil for 2 to 3 minutes, then set it aside.",
      "Stir-fry broccoli with a splash of water for 4 minutes.",
      "Return the beef, toss with coconut aminos, garlic, and ginger for 1 minute, and serve over rice.",
    ],
  },
  {
    id: "s1",
    title: "Almond Butter Apple Rounds",
    category: "Snacks",
    prepMinutes: 5,
    calories: 220,
    protein: 6,
    carbs: 24,
    fat: 12,
    tags: ["Quick Prep", "Gluten-Free"],
    dairyFreeSwapNote: "Almond butter replaces a cheese-and-cracker snack.",
    ingredients: [
      "1 medium apple, sliced",
      "1 tbsp almond butter",
      "Pinch of cinnamon",
    ],
    instructions: [
      "Slice the apple into rounds.",
      "Spread or dip with almond butter.",
      "Dust with cinnamon and serve.",
    ],
  },
  {
    id: "s2",
    title: "Hummus Cucumber Cups",
    category: "Snacks",
    prepMinutes: 8,
    calories: 180,
    protein: 7,
    carbs: 18,
    fat: 9,
    tags: ["Quick Prep", "Gluten-Free", "Anti-Inflammatory"],
    dairyFreeSwapNote: "Hummus replaces a creamy dairy dip.",
    ingredients: [
      "1 cucumber, cut into thick rounds",
      "1/3 cup plain hummus",
      "1 tbsp chopped parsley",
      "Pinch of paprika",
    ],
    instructions: [
      "Cut the cucumber into thick rounds and scoop a small well in each.",
      "Spoon hummus into the wells.",
      "Finish with parsley and paprika.",
    ],
  },
  {
    id: "s3",
    title: "Coconut Yogurt Berry Cup",
    category: "Snacks",
    prepMinutes: 5,
    calories: 190,
    protein: 4,
    carbs: 28,
    fat: 7,
    tags: ["Quick Prep", "Gluten-Free"],
    dairyFreeSwapNote: "Coconut yogurt replaces dairy yogurt.",
    ingredients: [
      "3/4 cup unsweetened coconut yogurt",
      "1/2 cup mixed berries",
      "1 tsp chia seeds",
    ],
    instructions: [
      "Spoon coconut yogurt into a cup.",
      "Top with berries and chia seeds.",
      "Serve cold.",
    ],
  },
];

const CATEGORIES = new Set(["Breakfast", "Lunch", "Dinner", "Snacks"]);

export function dairySafeMeals(meals: Meal[]): Meal[] {
  return meals.filter((meal) => mealDairyHits([meal.title, ...meal.ingredients, ...meal.instructions]).length === 0);
}

export const LOCAL_MEALS: Meal[] = dairySafeMeals(MEAL_LIBRARY);

let activeMeals: Meal[] = LOCAL_MEALS;

export function currentMeals(): Meal[] {
  return activeMeals;
}

export function blockedCount(meals: Meal[]): number {
  return meals.length - dairySafeMeals(meals).length;
}

export function installMeals(meals: Meal[]): Meal[] {
  activeMeals = dairySafeMeals(meals);
  return activeMeals;
}

export function mealById(id: string): Meal | undefined {
  return activeMeals.find((meal) => meal.id === id);
}

function isMeal(value: unknown): value is Meal {
  if (!value || typeof value !== "object") return false;
  const meal = value as Partial<Meal>;
  return (
    typeof meal.id === "string" &&
    typeof meal.title === "string" &&
    typeof meal.category === "string" &&
    CATEGORIES.has(meal.category) &&
    typeof meal.prepMinutes === "number" &&
    typeof meal.calories === "number" &&
    typeof meal.protein === "number" &&
    typeof meal.carbs === "number" &&
    typeof meal.fat === "number" &&
    Array.isArray(meal.tags) &&
    typeof meal.dairyFreeSwapNote === "string" &&
    Array.isArray(meal.ingredients) &&
    meal.ingredients.every((item) => typeof item === "string") &&
    Array.isArray(meal.instructions) &&
    meal.instructions.every((item) => typeof item === "string")
  );
}

export function parseMealCatalog(value: unknown): Meal[] | null {
  const list = Array.isArray(value)
    ? value
    : value && typeof value === "object" && Array.isArray((value as { meals?: unknown }).meals)
      ? (value as { meals: unknown[] }).meals
      : null;
  if (!list || list.length < 9 || !list.every(isMeal)) return null;
  const safe = dairySafeMeals(list);
  return safe.length >= 9 ? safe : null;
}
