import { bannedHits, recipePasses, riceHits } from "../src/lisa/guard.ts";
import { LISA_RECIPES, SAFE_LISA_RECIPES } from "../src/lisa/recipes.ts";

let failed = false;
for (const recipe of LISA_RECIPES) {
  const rice = riceHits(recipe);
  const banned = bannedHits(recipe);
  if (!recipePasses(recipe) || rice.length || banned.length) {
    failed = true;
    console.log(recipe.id, { fat: recipe.fat, sodium: recipe.sodium, rice, banned });
  }
}
if (SAFE_LISA_RECIPES.length !== LISA_RECIPES.length || LISA_RECIPES.length < 16) {
  failed = true;
  console.log("safe count", SAFE_LISA_RECIPES.length, "of", LISA_RECIPES.length);
}
if (failed) process.exit(1);
console.log(`Lisa recipes checked: ${LISA_RECIPES.length}. No rice. Fat and sodium are within the limits.`);
