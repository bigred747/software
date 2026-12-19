import { useEffect, useMemo, useState } from "react";
import {
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Flame,
  Leaf,
  Plus,
  Search,
  ShoppingCart,
  Trash2,
  X,
} from "lucide-react";
import { FILTERS, mealMatchesFilter, mealMatchesQuery } from "./goals";
import { blockedCount, currentMeals, mealById } from "./meals";
import { DAYS, loadPlannerState, savePlannerState } from "./storage";
import { loadStartingMeals, readSyncRecord, syncCatalog, type SyncSource } from "./sync";
import type { DietFilter, Meal, MealCategory, PlannerState, WeekDay } from "./types";
import { addRecipesOnUpdate, readRecipeUpdateStatus } from "./updates";
import LisaKitchen from "./lisa/LisaKitchen";
import { APP_VERSION } from "./version";

const CATEGORIES: Array<"All" | MealCategory> = ["All", "Breakfast", "Lunch", "Dinner", "Snacks"];

export default function App() {
  const [person, setPerson] = useState<"allison" | "lisa">(() => readPerson());

  useEffect(() => {
    function onHash() {
      setPerson(readPerson());
    }
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  function choose(next: "allison" | "lisa") {
    localStorage.setItem("brummer-kitchen", next);
    window.location.hash = next === "lisa" ? "lisa" : "allison";
    setPerson(next);
  }

  return (
    <div>
      <nav className="sticky top-0 z-30 bg-sage-900 px-4 pt-[env(safe-area-inset-top)] text-white" aria-label="Choose a kitchen">
        <div className="mx-auto max-w-7xl py-3">
          <p className="text-sm font-semibold tracking-wide">Prepared for Lisa Brummer</p>
          <p className="text-xs text-emerald-100">Lisa Brummer · Personal Desk and Nutrition</p>
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              onClick={() => choose("allison")}
              className={`min-h-12 flex-1 rounded-xl px-3 text-sm font-semibold ${person === "allison" ? "bg-white text-sage-900" : "bg-sage-800"}`}
            >
              Allison’s planner
            </button>
            <button
              type="button"
              onClick={() => choose("lisa")}
              className={`min-h-12 flex-1 rounded-xl px-3 py-2 text-sm font-semibold ${person === "lisa" ? "bg-white text-sage-900" : "bg-sage-800"}`}
            >
              <span className="block">Lisa Brummer’s Kitchen</span>
              <span className="block text-xs font-medium">Low Sodium · Low Fat · No Rice</span>
            </button>
          </div>
        </div>
      </nav>
      {person === "lisa" ? <LisaKitchen /> : <AllisonPlanner />}
    </div>
  );
}

function readPerson(): "allison" | "lisa" {
  if (window.location.hash === "#lisa") return "lisa";
  if (window.location.hash === "#allison") return "allison";
  return localStorage.getItem("brummer-kitchen") === "lisa" ? "lisa" : "allison";
}

function AllisonPlanner() {
  const [state, setState] = useState<PlannerState>(() => loadPlannerState());
  const [meals, setMeals] = useState<Meal[]>(() => loadStartingMeals());
  const [openRecipeId, setOpenRecipeId] = useState<string | null>(null);
  const [showGrocery, setShowGrocery] = useState(false);
  const [copyNote, setCopyNote] = useState("");
  const [syncing, setSyncing] = useState(false);
  const [syncSource, setSyncSource] = useState<SyncSource | "checking">("checking");
  const [syncDetail, setSyncDetail] = useState("Checking the meal catalog.");
  const [lastSync, setLastSync] = useState<string | null>(() => readSyncRecord()?.at ?? null);
  const [savedOk, setSavedOk] = useState(true);
  const [recipeUpdateOk, setRecipeUpdateOk] = useState(() => readRecipeUpdateStatus()?.ok ?? false);
  const [recipeUpdateDetail, setRecipeUpdateDetail] = useState(
    () => readRecipeUpdateStatus()?.detail ?? "Tap Update App to add new recipes.",
  );

  useEffect(() => {
    setSavedOk(savePlannerState(state));
  }, [state]);

  useEffect(() => {
    void runSync(false);
  }, []);

  async function runSync(addRecipes: boolean) {
    setSyncing(true);
    setSyncSource("checking");
    setSyncDetail("Checking the meal catalog.");
    const result = await syncCatalog();
    if (result.reloaded) return;
    if (addRecipes) {
      const update = await addRecipesOnUpdate(result.meals);
      setMeals(update.meals);
      setRecipeUpdateOk(update.ok);
      setRecipeUpdateDetail(update.detail);
    } else {
      setMeals(result.meals);
    }
    setSyncSource(result.source);
    setSyncDetail(result.detail);
    setLastSync(result.at);
    setSyncing(false);
  }

  const dayIds = state.week[state.activeDay];

  const plannedMeals = useMemo(
    () => dayIds.map((id) => mealById(id)).filter((meal): meal is Meal => Boolean(meal)),
    [dayIds, meals],
  );

  const weekMeals = useMemo(() => {
    return DAYS.flatMap((day) => state.week[day])
      .map((id) => mealById(id))
      .filter((meal): meal is Meal => Boolean(meal));
  }, [state.week, meals]);

  const categoryMeals = useMemo(() => {
    return meals.filter((meal) => state.category === "All" || meal.category === state.category);
  }, [meals, state.category]);

  const visibleMeals = useMemo(() => {
    return categoryMeals.filter((meal) => mealMatchesFilter(meal, state.filter) && mealMatchesQuery(meal, state.query));
  }, [categoryMeals, state.filter, state.query]);

  const totals = useMemo(() => {
    return plannedMeals.reduce(
      (sum, meal) => ({
        calories: sum.calories + meal.calories,
        protein: sum.protein + meal.protein,
        carbs: sum.carbs + meal.carbs,
        fat: sum.fat + meal.fat,
      }),
      { calories: 0, protein: 0, carbs: 0, fat: 0 },
    );
  }, [plannedMeals]);

  const groceryList = useMemo(() => {
    return [...new Set(weekMeals.flatMap((meal) => meal.ingredients))].sort((a, b) => a.localeCompare(b));
  }, [weekMeals]);

  const openRecipe = openRecipeId ? mealById(openRecipeId) ?? null : null;

  function update(patch: Partial<PlannerState>) {
    setState((current) => ({ ...current, ...patch }));
  }

  function setDayMeals(day: WeekDay, ids: string[]) {
    setState((current) => ({ ...current, week: { ...current.week, [day]: ids } }));
  }

  function addMeal(meal: Meal) {
    setState((current) => {
      const ids = current.week[current.activeDay];
      if (ids.includes(meal.id)) return current;
      return { ...current, week: { ...current.week, [current.activeDay]: [...ids, meal.id] } };
    });
  }

  function removeMeal(id: string) {
    setDayMeals(
      state.activeDay,
      state.week[state.activeDay].filter((plannedId) => plannedId !== id),
    );
  }

  function autoFillDay() {
    const pick = (category: MealCategory) =>
      meals.find((meal) => meal.category === category && meal.tags.includes("Balanced Energy")) ??
      meals.find((meal) => meal.category === category);
    const ids = (["Breakfast", "Lunch", "Dinner", "Snacks"] as MealCategory[])
      .map((category) => pick(category)?.id)
      .filter((id): id is string => Boolean(id));
    setDayMeals(state.activeDay, ids);
  }

  function toggleGrocery(item: string) {
    setState((current) => ({
      ...current,
      checkedGroceries: {
        ...current.checkedGroceries,
        [item]: !current.checkedGroceries[item],
      },
    }));
  }

  async function copyGroceryList() {
    const text = groceryList
      .map((item) => `${state.checkedGroceries[item] ? "[x]" : "[ ]"} ${item}`)
      .join("\n");
    try {
      await navigator.clipboard.writeText(text || "No meals are planned this week.");
      setCopyNote("Grocery list copied. Paste it into Notes.");
    } catch {
      setCopyNote("Copy did not work. Select the list and copy it yourself.");
    }
  }

  return (
    <div className="min-h-screen text-ink">
      <header className="bg-sage-900 text-white">
        <div className="mx-auto flex max-w-7xl flex-col gap-4 px-4 py-6 sm:px-6 lg:flex-row lg:items-center lg:justify-between lg:px-8">
          <div>
            <p className="mb-2 inline-flex items-center gap-2 rounded-full bg-sage-800 px-3 py-1 text-xs font-semibold text-sage-100">
              <Leaf className="h-3.5 w-3.5" />
              Dairy-free master planner
            </p>
            <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">
              Allison Brummer’s Dairy-Free Master Meal Planner
            </h1>
            <p className="mt-2 max-w-2xl text-sm text-emerald-100">
              Welcome, Allison. Plan Monday through Sunday, search the recipes, and build one grocery
              list for the week. Every recipe is written without cow’s milk, cheese, butter, cream,
              whey, casein, or dairy yogurt.
            </p>
          </div>
          <div className="flex flex-col gap-2 sm:flex-row">
            <button
              type="button"
              onClick={() => void runSync(true)}
              disabled={syncing}
              className="inline-flex min-h-12 items-center justify-center gap-2 rounded-xl bg-white px-5 py-3 font-semibold text-sage-900 disabled:opacity-70"
            >
              {syncing ? "Updating…" : "Update App"}
            </button>
            <button
              type="button"
              onClick={() => setShowGrocery(true)}
              className="inline-flex min-h-12 items-center justify-center gap-2 rounded-xl bg-amber-300 px-5 py-3 font-semibold text-sage-900"
            >
              <ShoppingCart className="h-5 w-5" />
              Week grocery list ({groceryList.length})
            </button>
          </div>
        </div>
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-3 px-4 pb-4 text-sm text-emerald-100 sm:px-6 lg:px-8">
          <span className="rounded-full bg-sage-800 px-3 py-1 font-semibold">
            v{APP_VERSION} · {syncSource === "cloud" ? "Live catalog synced" : syncSource === "checking" ? "Checking" : "Using saved meals"}
          </span>
          <span>{lastSync ? `Last sync ${new Date(lastSync).toLocaleString()}` : "No sync yet"}</span>
        </div>
      </header>

      <StatusBar
        dairyOk={["Breakfast", "Lunch", "Dinner", "Snacks"].every((category) => meals.filter((meal) => meal.category === category).length >= 16) && blockedCount(meals) === 0 && currentMeals().length === meals.length}
        syncSource={syncSource}
        syncDetail={syncDetail}
        recipeUpdateOk={recipeUpdateOk}
        recipeUpdateDetail={recipeUpdateDetail}
        searchOk={meals.length > 0}
        macrosReady={Number.isFinite(totals.calories)}
        weekOk={DAYS.length === 7}
        groceryOk={Array.isArray(groceryList)}
        savedOk={savedOk}
      />

      <main className="mx-auto grid max-w-7xl grid-cols-1 gap-6 px-4 py-6 sm:px-6 md:grid-cols-2 lg:grid-cols-12 lg:gap-8 lg:px-8">
        <section className="space-y-5 md:col-span-1 lg:col-span-8">
          <label className="flex min-h-12 items-center gap-2 rounded-2xl border border-sage-100 bg-white px-4 shadow-sm">
            <Search className="h-5 w-5 text-sage-800" />
            <span className="sr-only">Search recipes</span>
            <input
              value={state.query}
              onChange={(event) => update({ query: event.target.value })}
              placeholder="Search recipes or ingredients"
              className="min-h-12 w-full bg-transparent text-base outline-none"
            />
          </label>

          <div className="flex flex-wrap gap-2" role="tablist" aria-label="Meal categories">
            {CATEGORIES.map((category) => (
              <button
                key={category}
                type="button"
                role="tab"
                aria-selected={state.category === category}
                onClick={() => update({ category })}
                className={`min-h-12 rounded-xl px-4 py-2 text-sm font-medium ${
                  state.category === category ? "bg-sage-800 text-white" : "bg-white text-slate-700"
                }`}
              >
                {(category === "All" ? "All Meals" : category === "Snacks" ? "Snacks & Treats" : category) +
                  " " +
                  meals.filter((meal) => category === "All" || meal.category === category).length}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap gap-2">
            {FILTERS.map((filter) => (
              <button
                key={filter}
                type="button"
                aria-pressed={state.filter === filter}
                onClick={() => update({ filter: filter as DietFilter })}
                className={`min-h-12 rounded-xl px-4 py-2 text-sm font-medium ${
                  state.filter === filter ? "bg-sage-800 text-white" : "bg-sage-50 text-sage-900"
                }`}
              >
                {filter}
              </button>
            ))}
          </div>

          <p className="text-sm text-slate-600">
            Showing {visibleMeals.length} of {categoryMeals.length} dairy-free recipes.
            {state.filter !== "All" || state.query.trim()
              ? ` ${state.filter !== "All" ? state.filter : "Search"} is hiding the rest.`
              : " Calorie and macro numbers are estimates."}
          </p>
          {(state.filter !== "All" || state.query.trim()) && (
            <button
              type="button"
              onClick={() => update({ filter: "All", query: "" })}
              className="min-h-12 rounded-xl bg-sage-800 px-4 py-2 text-sm font-semibold text-white"
            >
              Show all {categoryMeals.length} recipes
            </button>
          )}

          {visibleMeals.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-sage-200 bg-white p-8 text-center text-slate-600">
              No recipes match that search. Clear the search or choose All.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
              {visibleMeals.map((meal) => (
                <MealCard
                  key={meal.id}
                  meal={meal}
                  planned={dayIds.includes(meal.id)}
                  day={state.activeDay}
                  onAdd={() => addMeal(meal)}
                  onRemove={() => removeMeal(meal.id)}
                  onOpen={() => setOpenRecipeId(meal.id)}
                />
              ))}
            </div>
          )}
        </section>

        <aside className="md:col-span-1 lg:col-span-4">
          <div className="space-y-5 rounded-2xl border border-sage-100 bg-white p-5 shadow-sm md:sticky md:top-4">
            <div>
              <h2 className="text-lg font-bold">Allison’s week</h2>
              <p className="mt-1 text-sm text-slate-600">
                Estimated totals for {state.activeDay}. The week stays saved on this device.
              </p>
            </div>
            <div className="grid grid-cols-7 gap-1">
              {DAYS.map((day) => (
                <button
                  key={day}
                  type="button"
                  aria-pressed={state.activeDay === day}
                  onClick={() => update({ activeDay: day })}
                  className={`min-h-12 rounded-xl text-xs font-semibold ${
                    state.activeDay === day ? "bg-sage-800 text-white" : "bg-sage-50 text-sage-900"
                  }`}
                >
                  {day}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={autoFillDay}
              className="min-h-12 w-full rounded-xl bg-sage-800 px-4 py-3 text-sm font-semibold text-white"
            >
              Auto-fill balanced day
            </button>
            <div className="grid grid-cols-2 gap-3">
              <TotalCard label="Calories" value={`${totals.calories}`} unit="kcal" icon />
              <TotalCard label="Protein" value={`${totals.protein}`} unit="g" />
              <TotalCard label="Carbs" value={`${totals.carbs}`} unit="g" />
              <TotalCard label="Fat" value={`${totals.fat}`} unit="g" />
            </div>
            <div>
              <div className="mb-3 flex items-center justify-between">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                  {state.activeDay} meals ({plannedMeals.length})
                </h3>
                {plannedMeals.length > 0 && (
                  <button type="button" onClick={() => setDayMeals(state.activeDay, [])} className="min-h-12 text-sm text-rose-700">
                    Clear day
                  </button>
                )}
              </div>
              {plannedMeals.length === 0 ? (
                <p className="rounded-xl border border-dashed border-slate-200 p-4 text-sm text-slate-500">
                  Add a recipe, or auto-fill this day.
                </p>
              ) : (
                <ul className="space-y-2">
                  {plannedMeals.map((meal) => (
                    <li key={meal.id} className="flex items-center justify-between gap-3 rounded-xl bg-sage-50 p-3">
                      <div className="min-w-0">
                        <p className="text-xs font-bold uppercase text-sage-800">{meal.category}</p>
                        <p className="truncate text-sm font-semibold">{meal.title}</p>
                        <p className="text-xs text-slate-600">
                          {meal.calories} kcal · {meal.protein}g protein
                        </p>
                      </div>
                      <button
                        type="button"
                        aria-label={`Remove ${meal.title}`}
                        onClick={() => removeMeal(meal.id)}
                        className="min-h-12 min-w-12 rounded-lg p-2 text-slate-500"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <button
              type="button"
              onClick={() => setShowGrocery(true)}
              className="min-h-12 w-full rounded-xl bg-sage-50 px-4 py-3 text-sm font-semibold text-sage-900"
            >
              Open week grocery list
            </button>
          </div>
        </aside>
      </main>

      <footer className="mx-auto max-w-7xl px-4 pb-10 text-sm text-slate-600 sm:px-6 lg:px-8">
        Calorie, protein, carb, and fat numbers are estimates for planning. They are not lab
        measurements. This planner is not medical advice. Read every package label, because brands
        differ.
      </footer>

      {openRecipe && (
        <RecipeDialog
          meal={openRecipe}
          planned={dayIds.includes(openRecipe.id)}
          day={state.activeDay}
          onClose={() => setOpenRecipeId(null)}
          onAdd={() => {
            addMeal(openRecipe);
            setOpenRecipeId(null);
          }}
        />
      )}

      {showGrocery && (
        <GroceryDialog
          items={groceryList}
          checked={state.checkedGroceries}
          copyNote={copyNote}
          onToggle={toggleGrocery}
          onCopy={() => void copyGroceryList()}
          onClose={() => setShowGrocery(false)}
        />
      )}
    </div>
  );
}

function MealCard({
  meal,
  planned,
  day,
  onAdd,
  onRemove,
  onOpen,
}: {
  meal: Meal;
  planned: boolean;
  day: WeekDay;
  onAdd: () => void;
  onRemove: () => void;
  onOpen: () => void;
}) {
  return (
    <article className="flex flex-col overflow-hidden rounded-2xl border border-sage-100 bg-white shadow-sm">
      <div className="space-y-3 p-5">
        <div className="flex items-center justify-between gap-3">
          <span className="rounded-md bg-sage-50 px-2.5 py-1 text-xs font-bold uppercase tracking-wider text-sage-800">
            {meal.category}
          </span>
          <span className="inline-flex items-center gap-1 text-xs text-slate-500">
            <Clock className="h-3.5 w-3.5" />
            {meal.prepMinutes} mins
          </span>
        </div>
        <h3 className="text-lg font-bold leading-snug">{meal.title}</h3>
        <p className="inline-flex items-center gap-1 rounded-full bg-sage-100 px-2.5 py-1 text-xs font-semibold text-sage-900">
          <CheckCircle2 className="h-3.5 w-3.5" />
          100% dairy-free
        </p>
        <p className="rounded-xl bg-amber-50 p-2.5 text-xs text-amber-950">{meal.dairyFreeSwapNote}</p>
        <div className="grid grid-cols-4 gap-2 text-center">
          <Macro label="Calories" value={String(meal.calories)} />
          <Macro label="Protein" value={`${meal.protein}g`} />
          <Macro label="Carbs" value={`${meal.carbs}g`} />
          <Macro label="Fat" value={`${meal.fat}g`} />
        </div>
        <button type="button" onClick={onOpen} className="min-h-12 text-left text-sm font-semibold text-sage-800">
          Ingredients and steps
        </button>
      </div>
      <div className="mt-auto border-t border-sage-50 bg-sage-50 px-5 py-3">
        {planned ? (
          <button type="button" onClick={onRemove} className="min-h-12 w-full rounded-xl bg-white px-3.5 py-2 text-sm font-medium">
            Remove from {day}
          </button>
        ) : (
          <button
            type="button"
            onClick={onAdd}
            className="inline-flex min-h-12 w-full items-center justify-center gap-1.5 rounded-xl bg-sage-800 px-3.5 py-2 text-sm font-medium text-white"
          >
            <Plus className="h-4 w-4" />
            Add to {day}
          </button>
        )}
      </div>
    </article>
  );
}

function Macro({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-slate-50 p-2">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="text-sm font-bold">{value}</div>
    </div>
  );
}

function TotalCard({
  label,
  value,
  unit,
  icon = false,
}: {
  label: string;
  value: string;
  unit: string;
  icon?: boolean;
}) {
  return (
    <div className="rounded-xl bg-sage-50 p-3">
      <div className="flex items-center gap-1.5 text-xs font-medium text-sage-800">
        {icon && <Flame className="h-4 w-4" />}
        {label}
      </div>
      <div className="mt-1 text-2xl font-extrabold">
        {value} <span className="text-xs font-normal text-slate-500">{unit}</span>
      </div>
    </div>
  );
}

function RecipeDialog({
  meal,
  planned,
  day,
  onClose,
  onAdd,
}: {
  meal: Meal;
  planned: boolean;
  day: WeekDay;
  onClose: () => void;
  onAdd: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-slate-900/60 p-0 sm:items-center sm:p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="recipe-title"
        className="max-h-[92vh] w-full max-w-lg overflow-y-auto rounded-t-2xl bg-white p-6 shadow-xl sm:rounded-2xl"
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-xs font-bold uppercase text-sage-800">{meal.category} · 100% dairy-free</p>
            <h3 id="recipe-title" className="mt-2 text-xl font-bold">
              {meal.title}
            </h3>
          </div>
          <button type="button" aria-label="Close recipe" onClick={onClose} className="min-h-12 min-w-12 rounded-lg p-1.5">
            <X className="h-5 w-5" />
          </button>
        </div>
        <p className="mt-3 text-sm text-slate-600">{meal.dairyFreeSwapNote}</p>
        <p className="mt-2 text-sm text-slate-600">
          Estimated {meal.calories} kcal, {meal.protein}g protein, {meal.carbs}g carbs, {meal.fat}g fat.
          Prep about {meal.prepMinutes} minutes.
        </p>
        <h4 className="mt-5 text-sm font-bold">Ingredients</h4>
        <ul className="mt-2 space-y-1.5 text-sm text-slate-600">
          {meal.ingredients.map((ingredient) => (
            <li key={ingredient} className="flex items-start gap-2">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-sage-700" />
              {ingredient}
            </li>
          ))}
        </ul>
        <h4 className="mt-5 text-sm font-bold">Steps</h4>
        <ol className="mt-2 list-decimal space-y-2 pl-4 text-sm text-slate-600">
          {meal.instructions.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
        <div className="mt-6 flex justify-end gap-3">
          <button type="button" onClick={onClose} className="min-h-12 rounded-xl px-4 py-2 text-sm font-medium">
            Close
          </button>
          <button
            type="button"
            onClick={onAdd}
            disabled={planned}
            className="min-h-12 rounded-xl bg-sage-800 px-4 py-2 text-sm font-medium text-white disabled:opacity-60"
          >
            {planned ? `Already on ${day}` : `Add to ${day}`}
          </button>
        </div>
      </div>
    </div>
  );
}

function GroceryDialog({
  items,
  checked,
  copyNote,
  onToggle,
  onCopy,
  onClose,
}: {
  items: string[];
  checked: Record<string, boolean>;
  copyNote: string;
  onToggle: (item: string) => void;
  onCopy: () => void;
  onClose: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-slate-900/60 p-0 sm:items-center sm:p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="grocery-title"
        className="flex max-h-[92vh] w-full max-w-md flex-col rounded-t-2xl bg-white p-6 shadow-xl sm:rounded-2xl"
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <h3 id="grocery-title" className="text-lg font-bold">
              Week grocery list
            </h3>
            <p className="text-sm text-slate-600">Built from every meal planned Monday through Sunday.</p>
          </div>
          <button type="button" aria-label="Close grocery list" onClick={onClose} className="min-h-12 min-w-12 rounded-lg p-1.5">
            <X className="h-5 w-5" />
          </button>
        </div>
        <div className="mt-4 flex-1 space-y-2 overflow-y-auto">
          {items.length === 0 ? (
            <p className="py-6 text-center text-sm text-slate-500">Add meals to the week to build the grocery list.</p>
          ) : (
            items.map((item) => {
              const isChecked = Boolean(checked[item]);
              return (
                <button
                  key={item}
                  type="button"
                  onClick={() => onToggle(item)}
                  className={`flex min-h-12 w-full items-center gap-3 rounded-xl border p-2.5 text-left text-sm ${
                    isChecked ? "border-slate-100 bg-slate-50 text-slate-400 line-through" : "border-slate-200"
                  }`}
                >
                  <span
                    className={`flex h-5 w-5 items-center justify-center rounded-md border ${
                      isChecked ? "border-sage-700 bg-sage-700 text-white" : "border-slate-300"
                    }`}
                  >
                    {isChecked && <Check className="h-3.5 w-3.5" />}
                  </span>
                  {item}
                </button>
              );
            })
          )}
        </div>
        {copyNote && <p className="mt-3 text-sm text-sage-800">{copyNote}</p>}
        <button
          type="button"
          onClick={onCopy}
          className="mt-4 inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-xl bg-amber-300 py-2.5 text-sm font-semibold text-sage-900"
        >
          <Copy className="h-4 w-4" />
          Copy list for iPhone Notes
        </button>
        <button type="button" onClick={onClose} className="mt-2 min-h-12 w-full rounded-xl bg-sage-800 py-2.5 text-sm font-semibold text-white">
          Done
        </button>
      </div>
    </div>
  );
}

function StatusBar({
  dairyOk,
  syncSource,
  syncDetail,
  recipeUpdateOk,
  recipeUpdateDetail,
  searchOk,
  macrosReady,
  weekOk,
  groceryOk,
  savedOk,
}: {
  dairyOk: boolean;
  syncSource: SyncSource | "checking";
  syncDetail: string;
  recipeUpdateOk: boolean;
  recipeUpdateDetail: string;
  searchOk: boolean;
  macrosReady: boolean;
  weekOk: boolean;
  groceryOk: boolean;
  savedOk: boolean;
}) {
  const rows = [
    {
      name: "Dairy-free filter",
      ok: dairyOk,
      detail: dairyOk ? "Active and verified" : "A recipe failed the dairy check",
    },
    {
      name: "Meal catalog sync",
      ok: syncSource === "cloud",
      detail: syncSource === "cloud" ? "Connected and up to date" : syncSource === "checking" ? "Checking now" : syncDetail,
    },
    {
      name: "New recipes",
      ok: recipeUpdateOk,
      detail: recipeUpdateDetail,
    },
    {
      name: "Search and filters",
      ok: searchOk,
      detail: searchOk ? "Ready" : "Recipes are not loaded",
    },
    {
      name: "Macro and calorie totals",
      ok: macrosReady,
      detail: macrosReady ? "Calculating from the selected day" : "Totals are not ready",
    },
    {
      name: "Week planner",
      ok: weekOk,
      detail: weekOk ? "Monday through Sunday is ready" : "The week days did not load",
    },
    {
      name: "Grocery list",
      ok: groceryOk,
      detail: groceryOk ? "Ready to build from the week plan" : "The grocery list did not load",
    },
    {
      name: "Week plan save",
      ok: savedOk,
      detail: savedOk ? "Saved on this device" : "This device could not save the plan",
    },
  ];

  return (
    <section className="border-b border-sage-100 bg-white" aria-label="System and nutrition status">
      <div className="mx-auto grid max-w-7xl gap-3 px-4 py-4 sm:grid-cols-2 sm:px-6 lg:grid-cols-4 lg:px-8">
        {rows.map((row) => (
          <div key={row.name} className="flex items-start gap-2">
            <span
              className={`mt-1 h-2.5 w-2.5 shrink-0 rounded-full ${row.ok ? "bg-emerald-500 animate-pulse" : "bg-amber-400"}`}
              aria-hidden="true"
            />
            <div>
              <p className="text-sm font-semibold">{row.name}</p>
              <p className="text-xs text-slate-600">{row.detail}</p>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
