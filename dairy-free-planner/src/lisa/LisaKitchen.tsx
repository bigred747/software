import { useEffect, useMemo, useState } from "react";
import { Copy, Printer, Search } from "lucide-react";
import { DAILY_FAT_LIMIT, FAT_LIMIT, SODIUM_LIMIT, recipePasses } from "./guard";
import { SAFE_LISA_RECIPES, aisleFor, lisaRecipeById } from "./recipes";
import { LISA_DAYS, LISA_SLOTS, loadLisaState, saveLisaState } from "./storage";
import type { GroceryAisle, LisaCategory, LisaRecipe, LisaSlot, LisaState } from "./types";

const CATEGORIES: Array<"All" | LisaCategory> = ["All", "Breakfast", "Lunch", "Dinner", "Snacks"];
const AISLES: GroceryAisle[] = ["Produce", "Lean Proteins", "Grains/No-Rice Pantry", "Herbs & Spices", "Other"];

export default function LisaKitchen() {
  const [state, setState] = useState<LisaState>(() => loadLisaState());
  const [openId, setOpenId] = useState<string | null>(null);
  const [showGrocery, setShowGrocery] = useState(false);
  const [copyNote, setCopyNote] = useState("");
  const [savedOk, setSavedOk] = useState(true);

  useEffect(() => {
    setSavedOk(saveLisaState(state));
  }, [state]);

  function update(patch: Partial<LisaState>) {
    setState((current) => ({ ...current, ...patch }));
  }

  const visible = useMemo(() => {
    const query = state.query.trim().toLowerCase();
    return SAFE_LISA_RECIPES.filter((recipe) => {
      if (state.flareMode && !recipe.flareSafe) return false;
      if (state.category !== "All" && recipe.category !== state.category) return false;
      if (state.under20 && recipe.prepMinutes >= 20) return false;
      if (!query) return true;
      return [recipe.title, ...recipe.ingredients].join(" ").toLowerCase().includes(query);
    });
  }, [state.category, state.flareMode, state.query, state.under20]);

  const dayMeals = LISA_SLOTS.map((slot) => {
    const id = state.week[state.activeDay][slot];
    return { slot, recipe: id ? lisaRecipeById(id) : undefined };
  });
  const dayTotals = dayMeals.reduce(
    (sum, item) => {
      if (!item.recipe) return sum;
      return {
        fat: sum.fat + item.recipe.fat,
        sodium: sum.sodium + item.recipe.sodium,
        calories: sum.calories + item.recipe.calories,
        count: sum.count + 1,
      };
    },
    { fat: 0, sodium: 0, calories: 0, count: 0 },
  );

  const groceryGroups = useMemo(() => {
    const groups = new Map<GroceryAisle, string[]>();
    for (const aisle of AISLES) groups.set(aisle, []);
    const seen = new Set<string>();
    for (const id of state.groceryIds) {
      const recipe = lisaRecipeById(id);
      if (!recipe) continue;
      for (const ingredient of recipe.ingredients) {
        if (seen.has(ingredient)) continue;
        seen.add(ingredient);
        groups.get(aisleFor(ingredient))?.push(ingredient);
      }
    }
    return groups;
  }, [state.groceryIds]);

  const groceryCount = [...groceryGroups.values()].reduce((sum, items) => sum + items.length, 0);
  const checksOk = SAFE_LISA_RECIPES.length === 18 && SAFE_LISA_RECIPES.every(recipePasses);
  const openRecipe = openId ? lisaRecipeById(openId) : undefined;

  function addToDay(recipe: LisaRecipe, slot: LisaSlot) {
    update({
      week: {
        ...state.week,
        [state.activeDay]: { ...state.week[state.activeDay], [slot]: recipe.id },
      },
    });
  }

  function addToGrocery(recipe: LisaRecipe) {
    if (state.groceryIds.includes(recipe.id)) return;
    update({ groceryIds: [...state.groceryIds, recipe.id] });
  }

  function fillGentleDay() {
    const pool = SAFE_LISA_RECIPES.filter((recipe) => (state.flareMode ? recipe.flareSafe : true));
    const pick = (category: LisaCategory, offset: number) => {
      const list = pool.filter((recipe) => recipe.category === category);
      return list[offset % list.length]?.id;
    };
    const dayIndex = LISA_DAYS.indexOf(state.activeDay);
    update({
      week: {
        ...state.week,
        [state.activeDay]: {
          Breakfast: pick("Breakfast", dayIndex),
          "Mid-morning": pick("Snacks", dayIndex),
          Lunch: pick("Lunch", dayIndex),
          Afternoon: pick("Snacks", dayIndex + 1),
          Dinner: pick("Dinner", dayIndex),
          Evening: pick("Snacks", dayIndex + 2),
        },
      },
    });
  }

  async function copyGrocery() {
    const lines = AISLES.flatMap((aisle) => {
      const items = groceryGroups.get(aisle) ?? [];
      if (items.length === 0) return [];
      return [aisle, ...items.map((item) => `${state.checkedGroceries[item] ? "[x]" : "[ ]"} ${item}`), ""];
    });
    try {
      await navigator.clipboard.writeText(lines.join("\n") || "No recipes are on Lisa's grocery list yet.");
      setCopyNote("Grocery list copied.");
    } catch {
      setCopyNote("Copy did not work. Select the list and copy it yourself.");
    }
  }

  return (
    <div className="min-h-screen text-ink">
      <header className="bg-sage-900 text-white">
        <div className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
          <p className="mb-2 inline-flex rounded-full bg-sage-800 px-3 py-1 text-xs font-semibold text-sage-100">
            Prepared for Lisa Brummer
          </p>
          <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">Lisa Brummer’s Kitchen — Chronic Pancreatitis Meal Guide</h1>
          <p className="mt-2 max-w-3xl text-sm text-emerald-100">
            Small, low-fat, low-sodium meals with no rice. This guide is for planning. It is not medical advice.
            Follow the plan from Lisa’s clinician, and read every package label.
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            <Badge text={`Low fat, ${FAT_LIMIT}g or less`} />
            <Badge text={`Low sodium, ${SODIUM_LIMIT}mg or less`} />
            <Badge text="100% no rice" />
          </div>
        </div>
      </header>

      <section className="border-b border-sage-100 bg-white" aria-label="Lisa kitchen status">
        <div className="mx-auto grid max-w-7xl gap-3 px-4 py-4 sm:grid-cols-2 lg:grid-cols-4 sm:px-6 lg:px-8">
          <Signal ok={checksOk} name="Low-fat check" detail={checksOk ? "Every recipe is 5g fat or less" : "A recipe failed the fat check"} />
          <Signal ok={checksOk} name="Low-sodium check" detail={checksOk ? "Every recipe is 350mg sodium or less" : "A recipe failed the sodium check"} />
          <Signal ok={checksOk} name="No-rice check" detail={checksOk ? "No rice in any recipe" : "A recipe contains rice"} />
          <Signal ok={savedOk} name="Lisa’s plan save" detail={savedOk ? "Saved on this device" : "This device could not save the plan"} />
        </div>
      </section>

      <main className="mx-auto grid max-w-7xl grid-cols-1 gap-6 px-4 py-6 lg:grid-cols-12 lg:px-8">
        <section className="space-y-4 lg:col-span-7">
          <label className="flex min-h-12 items-center gap-2 rounded-2xl border border-sage-100 bg-white px-4">
            <Search className="h-5 w-5 text-sage-800" />
            <span className="sr-only">Search Lisa’s recipes</span>
            <input
              value={state.query}
              onChange={(event) => update({ query: event.target.value })}
              placeholder="Search recipes or ingredients"
              className="min-h-12 w-full bg-transparent text-base outline-none"
            />
          </label>

          <div className="flex flex-wrap gap-2">
            {CATEGORIES.map((category) => (
              <button
                key={category}
                type="button"
                onClick={() => update({ category })}
                className={`min-h-12 rounded-xl px-4 text-sm font-medium ${state.category === category ? "bg-sage-800 text-white" : "bg-white"}`}
              >
                {category === "Snacks" ? "Snacks and soups" : category}
              </button>
            ))}
            <button
              type="button"
              aria-pressed={state.under20}
              onClick={() => update({ under20: !state.under20 })}
              className={`min-h-12 rounded-xl px-4 text-sm font-medium ${state.under20 ? "bg-sage-800 text-white" : "bg-sage-50"}`}
            >
              Under 20 mins
            </button>
            <button
              type="button"
              aria-pressed={state.flareMode}
              onClick={() => update({ flareMode: !state.flareMode })}
              className={`min-h-12 rounded-xl px-4 text-sm font-medium ${state.flareMode ? "bg-amber-300 text-sage-900" : "bg-sage-50"}`}
            >
              Gentle flare-up day
            </button>
          </div>

          <p className="text-sm text-slate-600">
            Showing {visible.length} recipes.
            {state.flareMode ? " Flare-up day shows only soft meals, broths, oats, mashed potato, applesauce, and poached fish." : ""}
          </p>

          <div className="grid gap-3 sm:grid-cols-2">
            {visible.map((recipe) => (
              <article key={recipe.id} className="rounded-2xl bg-white p-4 shadow-sm">
                <button type="button" onClick={() => setOpenId(recipe.id)} className="w-full text-left">
                  <h2 className="text-lg font-semibold">{recipe.title}</h2>
                  <p className="mt-1 text-sm text-slate-600">
                    {recipe.category} · {recipe.prepMinutes} min · {recipe.fat}g fat · {recipe.sodium}mg sodium
                  </p>
                </button>
                <div className="mt-3 flex flex-wrap gap-2">
                  <Badge text="Low fat, 5g or less" />
                  <Badge text="Low sodium, 350mg or less" />
                  <Badge text="100% no rice" />
                </div>
                <button
                  type="button"
                  onClick={() => addToGrocery(recipe)}
                  className="mt-3 min-h-12 w-full rounded-xl bg-sage-50 px-3 text-sm font-semibold text-sage-900"
                >
                  {state.groceryIds.includes(recipe.id) ? "On Lisa’s grocery list" : "Add to Lisa’s grocery list"}
                </button>
              </article>
            ))}
          </div>
        </section>

        <aside className="space-y-4 lg:col-span-5">
          <div className="rounded-2xl bg-white p-4 shadow-sm">
            <h2 className="text-lg font-bold">Lisa’s small-meal week</h2>
            <p className="mt-1 text-sm text-slate-600">Six small meals a day, Monday through Sunday.</p>
            <div className="mt-3 flex flex-wrap gap-2">
              {LISA_DAYS.map((day) => (
                <button
                  key={day}
                  type="button"
                  onClick={() => update({ activeDay: day })}
                  className={`min-h-12 min-w-12 rounded-xl px-3 text-sm font-semibold ${state.activeDay === day ? "bg-sage-800 text-white" : "bg-sage-50"}`}
                >
                  {day}
                </button>
              ))}
            </div>
            <button type="button" onClick={fillGentleDay} className="mt-3 min-h-12 w-full rounded-xl bg-sage-800 text-sm font-semibold text-white">
              Fill {state.activeDay} with small meals
            </button>
            <ul className="mt-3 space-y-2">
              {dayMeals.map(({ slot, recipe }) => (
                <li key={slot} className="rounded-xl bg-sage-50 px-3 py-3">
                  <p className="text-xs font-semibold uppercase tracking-wide text-sage-800">{slot}</p>
                  <p className="text-sm">{recipe ? recipe.title : "No meal yet"}</p>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-sm text-slate-700">
              {state.activeDay}: {dayTotals.count} meals · {dayTotals.fat.toFixed(1)}g fat · {Math.round(dayTotals.sodium)}mg sodium · {Math.round(dayTotals.calories)} calories
            </p>
            <p className="mt-1 text-sm text-slate-600">
              Daily fat target is {DAILY_FAT_LIMIT}g or less across the small meals. These numbers are estimates.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setShowGrocery(true)}
            className="min-h-12 w-full rounded-xl bg-amber-300 px-4 text-sm font-semibold text-sage-900"
          >
            Lisa’s grocery list ({groceryCount})
          </button>
        </aside>
      </main>

      <footer className="mx-auto max-w-7xl px-4 pb-10 text-sm text-slate-600 lg:px-8">
        Fat, sodium, protein, carb, and calorie numbers are estimates. Brands differ. This kitchen is not medical advice.
      </footer>

      {openRecipe && (
        <div className="fixed inset-0 z-20 flex items-end bg-black/40 p-0 sm:items-center sm:justify-center sm:p-6">
          <div className="max-h-[92vh] w-full overflow-y-auto rounded-t-3xl bg-white p-5 sm:max-w-xl sm:rounded-3xl">
            <h2 className="text-xl font-bold">{openRecipe.title}</h2>
            <p className="mt-2 text-sm text-slate-600">
              {openRecipe.calories} calories · {openRecipe.protein}g protein · {openRecipe.carbs}g carbs · {openRecipe.fat}g fat · {openRecipe.sodium}mg sodium
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              <Badge text="Low fat, 5g or less" />
              <Badge text="Low sodium, 350mg or less" />
              <Badge text="100% no rice" />
            </div>
            <h3 className="mt-4 font-semibold">Ingredients</h3>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
              {openRecipe.ingredients.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
            <h3 className="mt-4 font-semibold">Steps</h3>
            <ol className="mt-2 list-decimal space-y-1 pl-5 text-sm">
              {openRecipe.instructions.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>
            <p className="mt-4 rounded-xl bg-sage-50 p-3 text-sm">
              <span className="font-semibold">Why this is gentle: </span>
              {openRecipe.gentleNote}
            </p>
            <div className="mt-4 grid gap-2">
              {LISA_SLOTS.map((slot) => (
                <button
                  key={slot}
                  type="button"
                  onClick={() => {
                    addToDay(openRecipe, slot);
                    setOpenId(null);
                  }}
                  className="min-h-12 rounded-xl bg-sage-50 text-sm font-semibold"
                >
                  Add to {state.activeDay} {slot}
                </button>
              ))}
              <button
                type="button"
                onClick={() => addToGrocery(openRecipe)}
                className="min-h-12 rounded-xl bg-amber-300 text-sm font-semibold text-sage-900"
              >
                Add to Lisa’s grocery list
              </button>
              <button type="button" onClick={() => setOpenId(null)} className="min-h-12 rounded-xl bg-sage-800 text-sm font-semibold text-white">
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {showGrocery && (
        <div className="fixed inset-0 z-20 flex items-end bg-black/40 sm:items-center sm:justify-center sm:p-6">
          <div className="max-h-[92vh] w-full overflow-y-auto rounded-t-3xl bg-white p-5 sm:max-w-xl sm:rounded-3xl">
            <h2 className="text-xl font-bold">Lisa’s grocery list</h2>
            {groceryCount === 0 && <p className="mt-3 text-sm text-slate-600">Add a recipe to build the list.</p>}
            {AISLES.map((aisle) => {
              const items = groceryGroups.get(aisle) ?? [];
              if (items.length === 0) return null;
              return (
                <section key={aisle} className="mt-4">
                  <h3 className="font-semibold">{aisle}</h3>
                  <ul className="mt-2 space-y-2">
                    {items.map((item) => (
                      <li key={item}>
                        <label className="flex min-h-12 items-center gap-3 rounded-xl bg-sage-50 px-3">
                          <input
                            type="checkbox"
                            checked={Boolean(state.checkedGroceries[item])}
                            onChange={() =>
                              update({
                                checkedGroceries: { ...state.checkedGroceries, [item]: !state.checkedGroceries[item] },
                              })
                            }
                          />
                          <span className={state.checkedGroceries[item] ? "text-slate-500 line-through" : ""}>{item}</span>
                        </label>
                      </li>
                    ))}
                  </ul>
                </section>
              );
            })}
            {copyNote && <p className="mt-3 text-sm text-sage-800">{copyNote}</p>}
            <button type="button" onClick={() => void copyGrocery()} className="mt-4 inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-xl bg-amber-300 text-sm font-semibold text-sage-900">
              <Copy className="h-4 w-4" />
              Copy list
            </button>
            <button type="button" onClick={() => window.print()} className="mt-2 inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-xl bg-sage-50 text-sm font-semibold">
              <Printer className="h-4 w-4" />
              Print list
            </button>
            <button type="button" onClick={() => setShowGrocery(false)} className="mt-2 min-h-12 w-full rounded-xl bg-sage-800 text-sm font-semibold text-white">
              Done
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function Badge({ text }: { text: string }) {
  return <span className="rounded-full bg-emerald-100 px-2 py-1 text-xs font-semibold text-sage-900">{text}</span>;
}

function Signal({ ok, name, detail }: { ok: boolean; name: string; detail: string }) {
  return (
    <div className="flex items-start gap-2">
      <span className={`mt-1 h-2.5 w-2.5 shrink-0 rounded-full ${ok ? "bg-emerald-500" : "bg-amber-400"}`} aria-hidden="true" />
      <div>
        <p className="text-sm font-semibold">{name}</p>
        <p className="text-xs text-slate-600">{detail}</p>
      </div>
    </div>
  );
}
