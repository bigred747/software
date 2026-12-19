import { mealDairyHits } from "./dairy";
import type { Meal } from "./types";

const MEAL_LIBRARY: Meal[] = [
  {
    id: "b1",
    title: "Fluffy Oat-Milk Pancakes",
    category: "Breakfast",
    prepMinutes: 20,
    calories: 420,
    protein: 12,
    carbs: 68,
    fat: 11,
    tags: ["Balanced Energy"],
    dairyFreeSwapNote: "Oat milk and olive oil replace dairy milk and butter.",
    ingredients: [
      "1 cup oat flour or blended rolled oats",
      "1 tbsp sugar",
      "1 tsp baking powder",
      "1/4 tsp salt",
      "1 cup unsweetened oat milk",
      "1 tbsp olive oil, plus more for the pan",
      "1 tsp vanilla extract",
      "Maple syrup, for serving",
    ],
    instructions: [
      "Whisk the oat flour, sugar, baking powder, and salt.",
      "Stir in oat milk, olive oil, and vanilla until just combined.",
      "Cook 1/4-cup rounds on a lightly oiled skillet until bubbles form, then flip and cook until golden.",
    ],
  },
  {
    id: "b2",
    title: "Blueberry Banana Oatmeal Pancakes",
    category: "Breakfast",
    prepMinutes: 18,
    calories: 390,
    protein: 14,
    carbs: 62,
    fat: 9,
    tags: ["Quick Prep", "Anti-Inflammatory", "Balanced Energy"],
    dairyFreeSwapNote: "Mashed banana and oat milk replace dairy milk.",
    ingredients: [
      "1 ripe banana, mashed",
      "1 cup rolled oats",
      "3/4 cup unsweetened oat milk",
      "1 large egg",
      "1 tsp baking powder",
      "1/2 cup blueberries",
      "1 tsp olive oil, for the pan",
    ],
    instructions: [
      "Blend oats, oat milk, banana, egg, and baking powder until smooth.",
      "Fold in blueberries.",
      "Cook small rounds in olive oil until set, then flip.",
    ],
  },
  {
    id: "b3",
    title: "Spinach Mushroom & Nutritional Yeast Scramble",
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
    id: "b4",
    title: "Smoked Salmon & Smashed Avocado Sourdough Toast",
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
    id: "l1",
    title: "Mediterranean Grilled Chicken & Lemon-Tahini Bowl",
    category: "Lunch",
    prepMinutes: 20,
    calories: 540,
    protein: 42,
    carbs: 46,
    fat: 21,
    tags: ["High Protein", "Gluten-Free", "Anti-Inflammatory", "Balanced Energy"],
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
    title: "Viral Chopped Chicken & Herb Salad",
    category: "Lunch",
    prepMinutes: 18,
    calories: 430,
    protein: 38,
    carbs: 18,
    fat: 24,
    tags: ["High Protein", "Quick Prep", "Gluten-Free", "Anti-Inflammatory"],
    dairyFreeSwapNote: "Olive oil, lemon, and herbs replace a creamy dairy dressing.",
    ingredients: [
      "5 oz cooked chicken breast, chopped",
      "2 cups chopped romaine",
      "1/2 cup chopped cucumber",
      "1/2 cup cherry tomatoes, halved",
      "1/4 cup chopped parsley and dill",
      "1 tbsp olive oil and 1 tbsp lemon juice",
    ],
    instructions: [
      "Chop the chicken, romaine, cucumber, tomatoes, and herbs.",
      "Toss everything in a bowl.",
      "Dress with olive oil, lemon juice, salt, and pepper.",
    ],
  },
  {
    id: "l3",
    title: "Fiesta Avocado Chicken Salad Lettuce Wraps",
    category: "Lunch",
    prepMinutes: 15,
    calories: 410,
    protein: 34,
    carbs: 16,
    fat: 24,
    tags: ["High Protein", "Quick Prep", "Gluten-Free", "Anti-Inflammatory"],
    dairyFreeSwapNote: "Mashed avocado replaces mayonnaise.",
    ingredients: [
      "5 oz cooked chicken breast, shredded",
      "1/2 ripe avocado",
      "1 tbsp lime juice",
      "1/4 cup diced tomato and red onion",
      "1/4 tsp chili powder",
      "4 large romaine or butter lettuce leaves",
    ],
    instructions: [
      "Mash avocado with lime juice, salt, and chili powder.",
      "Stir in shredded chicken, tomato, and red onion.",
      "Spoon the salad into lettuce leaves.",
    ],
  },
  {
    id: "l4",
    title: "Baked Falafel Pita with Dairy-Free Dill Yogurt Sauce",
    category: "Lunch",
    prepMinutes: 35,
    calories: 520,
    protein: 18,
    carbs: 72,
    fat: 18,
    tags: ["Anti-Inflammatory", "Balanced Energy"],
    dairyFreeSwapNote: "Unsweetened coconut yogurt replaces dairy yogurt in the dill sauce.",
    ingredients: [
      "1 can chickpeas, rinsed and drained",
      "1/4 cup chopped parsley",
      "2 garlic cloves",
      "1 tsp ground cumin",
      "2 dairy-free pita breads",
      "1/2 cup unsweetened coconut yogurt, 1 tbsp lemon juice, and 1 tbsp chopped dill",
      "1 cup shredded lettuce and cucumber",
    ],
    instructions: [
      "Pulse chickpeas, parsley, garlic, cumin, salt, and pepper. Form small patties and bake at 400°F for 20 minutes, flipping once.",
      "Stir coconut yogurt with lemon juice, dill, and a pinch of salt.",
      "Fill each pita with falafel, lettuce, cucumber, and the dill sauce.",
    ],
  },
  {
    id: "d1",
    title: "Dairy-Free Indian Butter Chicken (Coconut Milk)",
    category: "Dinner",
    prepMinutes: 35,
    calories: 580,
    protein: 40,
    carbs: 48,
    fat: 24,
    tags: ["High Protein", "Gluten-Free", "Balanced Energy"],
    dairyFreeSwapNote: "Coconut milk and olive oil replace dairy cream and butter.",
    ingredients: [
      "6 oz chicken thighs, cut into bite-size pieces",
      "1 tbsp olive oil",
      "1/2 onion, diced",
      "2 garlic cloves and 1 tsp grated ginger",
      "1 tbsp garam masala or curry powder",
      "1 cup canned coconut milk",
      "1/2 cup tomato puree",
      "3/4 cup cooked basmati rice",
    ],
    instructions: [
      "Brown the chicken in olive oil, then set it aside.",
      "Cook onion, garlic, and ginger, then stir in the spices, tomato puree, and coconut milk.",
      "Return the chicken, simmer 15 minutes, and serve over rice.",
    ],
  },
  {
    id: "d2",
    title: "Dairy-Free Marry Me Chicken with Sun-Dried Tomatoes",
    category: "Dinner",
    prepMinutes: 30,
    calories: 560,
    protein: 42,
    carbs: 22,
    fat: 32,
    tags: ["High Protein", "Gluten-Free"],
    dairyFreeSwapNote: "Coconut milk and nutritional yeast replace cream and parmesan.",
    ingredients: [
      "6 oz chicken breast cutlets",
      "1 tbsp olive oil",
      "2 garlic cloves, minced",
      "1/3 cup chopped sun-dried tomatoes",
      "3/4 cup canned coconut milk",
      "2 tbsp nutritional yeast",
      "1 cup baby spinach",
      "Fresh basil, salt, and pepper",
    ],
    instructions: [
      "Season the chicken and sear it in olive oil until cooked through. Set aside.",
      "Cook garlic and sun-dried tomatoes, then add coconut milk and nutritional yeast.",
      "Return the chicken, add spinach until wilted, and finish with basil.",
    ],
  },
  {
    id: "d3",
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
    id: "d4",
    title: "Gluten-Free & Dairy-Free Cheeseburger Skillet Pasta",
    category: "Dinner",
    prepMinutes: 25,
    calories: 590,
    protein: 36,
    carbs: 62,
    fat: 22,
    tags: ["High Protein", "Gluten-Free", "Balanced Energy"],
    dairyFreeSwapNote: "Nutritional yeast replaces shredded cheese.",
    ingredients: [
      "5 oz lean ground beef",
      "6 oz gluten-free pasta",
      "1/2 onion, diced",
      "1 cup tomato sauce",
      "1 tbsp tomato paste",
      "1 tsp mustard",
      "2 tbsp nutritional yeast",
      "1 cup chopped pickles or lettuce, for serving",
    ],
    instructions: [
      "Cook the gluten-free pasta and drain it.",
      "Brown the beef with onion, then stir in tomato sauce, tomato paste, and mustard.",
      "Toss with pasta and nutritional yeast. Serve with pickles or lettuce.",
    ],
  },
  {
    id: "s1",
    title: "Creamy Chia & Almond Butter Berry Bowl",
    category: "Snacks",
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
    id: "s2",
    title: "Salted Chocolate-Peanut Butter Vegan Nice Cream",
    category: "Snacks",
    prepMinutes: 8,
    calories: 280,
    protein: 8,
    carbs: 36,
    fat: 12,
    tags: ["Quick Prep", "Gluten-Free"],
    dairyFreeSwapNote: "Frozen banana replaces dairy ice cream.",
    ingredients: [
      "2 frozen bananas, sliced",
      "1 tbsp peanut butter",
      "1 tbsp unsweetened cocoa powder",
      "2 tbsp unsweetened oat milk",
      "Pinch of salt",
    ],
    instructions: [
      "Blend frozen banana, peanut butter, cocoa, oat milk, and salt until smooth.",
      "Taste and blend again if it is still icy.",
      "Serve right away, or freeze for 20 minutes for a firmer scoop.",
    ],
  },
  {
    id: "s3",
    title: "Pineapple Coconut Baked Oatmeal Bars",
    category: "Snacks",
    prepMinutes: 40,
    calories: 240,
    protein: 6,
    carbs: 38,
    fat: 8,
    tags: ["Balanced Energy"],
    dairyFreeSwapNote: "Oat milk and coconut replace dairy milk and butter.",
    ingredients: [
      "2 cups rolled oats",
      "1 cup unsweetened oat milk",
      "1/2 cup crushed pineapple, drained",
      "1/3 cup shredded unsweetened coconut",
      "2 tbsp maple syrup",
      "1 tsp vanilla extract",
      "1/2 tsp cinnamon",
    ],
    instructions: [
      "Heat the oven to 350°F. Stir oats, oat milk, pineapple, coconut, maple syrup, vanilla, and cinnamon.",
      "Spread the mixture in a lined baking dish.",
      "Bake 25 to 30 minutes until set, then cool and cut into bars.",
    ],
  },
  {
    id: "s4",
    title: "Dairy-Free Dark Chocolate Avocado Pudding",
    category: "Snacks",
    prepMinutes: 10,
    calories: 260,
    protein: 4,
    carbs: 24,
    fat: 18,
    tags: ["Quick Prep", "Gluten-Free", "Anti-Inflammatory"],
    dairyFreeSwapNote: "Avocado and cocoa replace a dairy chocolate pudding.",
    ingredients: [
      "1 ripe avocado",
      "3 tbsp unsweetened cocoa powder",
      "2 tbsp maple syrup",
      "3 tbsp unsweetened oat milk",
      "1/2 tsp vanilla extract",
      "Pinch of salt",
    ],
    instructions: [
      "Blend avocado, cocoa, maple syrup, oat milk, vanilla, and salt until completely smooth.",
      "Taste and add a little more maple syrup if needed.",
      "Chill for 15 minutes and serve.",
    ],
  },
];

const CATEGORIES = new Set(["Breakfast", "Lunch", "Dinner", "Snacks"]);

export function dairySafeMeals(meals: Meal[]): Meal[] {
  return meals.filter((meal) => mealDairyHits([...meal.ingredients, ...meal.instructions]).length === 0);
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
