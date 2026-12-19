import type { LisaRecipe } from "./types";

const RICE = /\b(rice|risotto|jasmine|basmati|arborio)\b/i;
const BANNED_FAT =
  /\b(fried|deep[- ]fry|heavy cream|butter|lard|coconut oil|cheese|bacon|sausage|full[- ]fat|fatty)\b/i;
const BANNED_SODIUM = /\b(table salt|soy sauce|deli meat|salted broth|bouillon|canned soup)\b/i;

export const FAT_LIMIT = 5;
export const SODIUM_LIMIT = 350;
export const DAILY_FAT_LIMIT = 40;

export function riceHits(recipe: LisaRecipe): string[] {
  return [...recipe.ingredients, ...recipe.instructions, recipe.title].filter((line) => RICE.test(line));
}

export function bannedHits(recipe: LisaRecipe): string[] {
  return [...recipe.ingredients, ...recipe.instructions].filter(
    (line) => BANNED_FAT.test(line) || BANNED_SODIUM.test(line) || /(?<!no[- ]salt[- ]|no[- ]|unsalted |salt-free |low[- ]sodium )\bsalt\b/i.test(line),
  );
}

export function recipePasses(recipe: LisaRecipe): boolean {
  return (
    recipe.fat <= FAT_LIMIT &&
    recipe.sodium <= SODIUM_LIMIT &&
    riceHits(recipe).length === 0 &&
    bannedHits(recipe).length === 0 &&
    Number.isFinite(recipe.fat) &&
    Number.isFinite(recipe.sodium)
  );
}

export function safeRecipes(recipes: LisaRecipe[]): LisaRecipe[] {
  return recipes.filter(recipePasses);
}
