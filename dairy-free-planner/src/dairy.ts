const DAIRY_FREE_PHRASES = [
  "almond milk",
  "oat milk",
  "coconut milk",
  "soy milk",
  "rice milk",
  "cashew milk",
  "hemp milk",
  "coconut yogurt",
  "almond yogurt",
  "oat yogurt",
  "soy yogurt",
  "cashew yogurt",
  "butter lettuce",
  "cocoa butter",
  "peanut butter",
  "almond butter",
  "cashew butter",
  "sunflower butter",
  "nutritional yeast",
];

const DAIRY_TERMS = [
  "cow's milk",
  "cows milk",
  "whole milk",
  "skim milk",
  "2% milk",
  "dairy milk",
  "buttermilk",
  "half-and-half",
  "half and half",
  "heavy cream",
  "whipping cream",
  "sour cream",
  "cream cheese",
  "cottage cheese",
  "ice cream",
  "condensed milk",
  "evaporated milk",
  "cheese",
  "cheddar",
  "mozzarella",
  "parmesan",
  "ricotta",
  "feta",
  "provolone",
  "butter",
  "cream",
  "whey",
  "casein",
  "yogurt",
  "yoghurt",
  "ghee",
  "lactose",
  "custard",
  "milk",
];

function normalize(text: string): string {
  return text.toLowerCase().replace(/[’']/g, "'");
}

export function dairyHits(text: string): string[] {
  let remaining = normalize(text);
  for (const phrase of DAIRY_FREE_PHRASES) {
    remaining = remaining.split(phrase).join(" ");
  }
  return DAIRY_TERMS.filter((term) => {
    const pattern = new RegExp(`\\b${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`);
    return pattern.test(remaining);
  });
}

export function mealDairyHits(parts: string[]): string[] {
  return [...new Set(parts.flatMap((part) => dairyHits(part)))];
}
