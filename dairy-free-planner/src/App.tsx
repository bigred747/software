import { useEffect, useMemo, useState } from "react";
import {
  Check,
  CheckCircle2,
  ChefHat,
  Clock,
  Flame,
  Leaf,
  Plus,
  ShoppingCart,
  Trash2,
  X,
} from "lucide-react";
import { GOALS, mealMatchesGoals } from "./goals";
import { blockedCount, currentMeals, mealById } from "./meals";
import { loadPlannerState, savePlannerState } from "./storage";
import { loadStartingMeals, readSyncRecord, syncCatalog, type SyncSource } from "./sync";
import type { Goal, Meal, MealCategory, PlannerState } from "./types";
import { APP_VERSION } from "./version";

const CATEGORIES: Array<"All" | MealCategory> = ["All", "Breakfast", "Lunch", "Dinner", "Snacks"];

export default function App() {
  const [state, setState] = useState<PlannerState>(() => loadPlannerState());
  const [meals, setMeals] = useState<Meal[]>(() => loadStartingMeals());
  const [openRecipeId, setOpenRecipeId] = useState<string | null>(null);
  const [showGrocery, setShowGrocery] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [syncSource, setSyncSource] = useState<SyncSource | "checking">("checking");
  const [syncDetail, setSyncDetail] = useState("Checking the meal catalog.");
  const [lastSync, setLastSync] = useState<string | null>(() => readSyncRecord()?.at ?? null);
  const [savedOk, setSavedOk] = useState(true);

  useEffect(() => {
    setSavedOk(savePlannerState(state));
  }, [state]);

  useEffect(() => {
    void runSync();
  }, []);

  async function runSync() {
    setSyncing(true);
    setSyncSource("checking");
    setSyncDetail("Checking the meal catalog.");
    const result = await syncCatalog();
    if (result.reloaded) return;
    setMeals(result.meals);
    setSyncSource(result.source);
    setSyncDetail(result.detail);
    setLastSync(result.at);
    setSyncing(false);
  }

  const plannedMeals = useMemo(
    () => state.plannedIds.map((id) => mealById(id)).filter((meal): meal is Meal => Boolean(meal)),
    [state.plannedIds, meals],
  );

  const visibleMeals = useMemo(() => {
    return meals.filter((meal) => {
      const categoryOk = state.category === "All" || meal.category === state.category;
      return categoryOk && mealMatchesGoals(meal, state.goals);
    });
  }, [meals, state.category, state.goals]);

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
    return [...new Set(plannedMeals.flatMap((meal) => meal.ingredients))].sort((a, b) =>
      a.localeCompare(b),
    );
  }, [plannedMeals]);

  const openRecipe = openRecipeId ? mealById(openRecipeId) ?? null : null;

  function update(patch: Partial<PlannerState>) {
    setState((current) => ({ ...current, ...patch }));
  }

  function toggleGoal(goal: Goal) {
    setState((current) => ({
      ...current,
      goals: current.goals.includes(goal)
        ? current.goals.filter((item) => item !== goal)
        : [...current.goals, goal],
    }));
  }

  function addMeal(meal: Meal) {
    setState((current) =>
      current.plannedIds.includes(meal.id)
        ? current
        : { ...current, plannedIds: [...current.plannedIds, meal.id] },
    );
  }

  function removeMeal(id: string) {
    setState((current) => ({
      ...current,
      plannedIds: current.plannedIds.filter((plannedId) => plannedId !== id),
    }));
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

  return (
    <div className="min-h-screen text-ink">
      <header className="bg-sage-900 text-white">
        <div className="mx-auto flex max-w-7xl flex-col gap-4 px-4 py-6 sm:px-6 lg:flex-row lg:items-center lg:justify-between lg:px-8">
          <div>
            <p className="mb-2 inline-flex items-center gap-2 rounded-full bg-sage-800 px-3 py-1 text-xs font-semibold text-sage-100">
              <Leaf className="h-3.5 w-3.5" />
              Dairy-free meal planner
            </p>
            <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">
              Allison Brummer’s Dairy-Free Meal Planner
            </h1>
            <p className="mt-2 max-w-2xl text-sm text-emerald-100">
              Welcome, Allison. Choose today’s goals, add meals to the plan, and the grocery list
              builds itself. Every recipe here is written without cow’s milk, cheese, butter, cream,
              whey, casein, or dairy yogurt.
            </p>
          </div>
          <div className="flex flex-col gap-2 sm:flex-row">
            <button
              type="button"
              onClick={() => void runSync()}
              disabled={syncing}
              className="inline-flex items-center justify-center gap-2 rounded-xl bg-white px-5 py-3 font-semibold text-sage-900 disabled:opacity-70"
            >
              {syncing ? "Syncing…" : "Sync & Update App"}
            </button>
            <button
              type="button"
              onClick={() => setShowGrocery(true)}
              className="inline-flex items-center justify-center gap-2 rounded-xl bg-amber-300 px-5 py-3 font-semibold text-sage-900"
            >
              <ShoppingCart className="h-5 w-5" />
              Grocery list ({groceryList.length})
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
        dairyOk={meals.length > 0 && blockedCount(meals) === 0 && currentMeals().length === meals.length}
        syncSource={syncSource}
        syncDetail={syncDetail}
        macrosReady={Number.isFinite(totals.calories)}
        savedOk={savedOk}
      />

      <main className="mx-auto grid max-w-7xl grid-cols-1 gap-8 px-4 py-8 sm:px-6 lg:grid-cols-12 lg:px-8">
        <section className="space-y-6 lg:col-span-8">
          <div className="rounded-2xl border border-sage-100 bg-white p-4 shadow-sm">
            <p className="text-xs font-bold uppercase tracking-wider text-slate-500">Allison’s goals</p>
            <div className="mt-3 flex flex-wrap gap-2">
              {GOALS.map((goal) => {
                const selected = state.goals.includes(goal);
                return (
                  <button
                    key={goal}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => toggleGoal(goal)}
                    className={`rounded-xl px-4 py-2 text-sm font-medium ${
                      selected ? "bg-sage-800 text-white" : "bg-sage-50 text-sage-900"
                    }`}
                  >
                    {goal === "Quick Prep" ? "Quick prep under 20 mins" : goal}
                  </button>
                );
              })}
            </div>
            <p className="mt-3 text-sm text-slate-600">
              {state.goals.length === 0
                ? "No goal is selected, so every dairy-free meal is showing."
                : `Showing meals that match: ${state.goals.join(", ")}.`}
            </p>
          </div>

          <div className="flex flex-wrap gap-2" role="tablist" aria-label="Meal categories">
            {CATEGORIES.map((category) => (
              <button
                key={category}
                type="button"
                role="tab"
                aria-selected={state.category === category}
                onClick={() => update({ category })}
                className={`rounded-xl px-4 py-2 text-sm font-medium ${
                  state.category === category ? "bg-sage-800 text-white" : "bg-white text-slate-700"
                }`}
              >
                {category === "All" ? "All Meals" : category}
              </button>
            ))}
          </div>

          <p className="text-sm text-slate-600">
            {visibleMeals.length} dairy-free {visibleMeals.length === 1 ? "meal" : "meals"}
            {blockedCount(meals) === 0
              ? ". Every recipe in the library passed the dairy check."
              : `. ${blockedCount(meals)} recipe was held back by the dairy check.`}
          </p>

          {visibleMeals.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-sage-200 bg-white p-8 text-center text-slate-600">
              No meals match those goals. Turn a goal off to see more options.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
              {visibleMeals.map((meal) => (
                <MealCard
                  key={meal.id}
                  meal={meal}
                  planned={state.plannedIds.includes(meal.id)}
                  onAdd={() => addMeal(meal)}
                  onRemove={() => removeMeal(meal.id)}
                  onOpen={() => setOpenRecipeId(meal.id)}
                />
              ))}
            </div>
          )}
        </section>

        <aside className="lg:col-span-4">
          <div className="space-y-5 rounded-2xl border border-sage-100 bg-white p-5 shadow-sm lg:sticky lg:top-6">
            <div>
              <h2 className="text-lg font-bold">Allison’s daily plan</h2>
              <p className="mt-1 text-sm text-slate-600">
                Estimated totals for the meals added today. Saved on this device.
              </p>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <TotalCard label="Calories" value={`${totals.calories}`} unit="kcal" icon />
              <TotalCard label="Protein" value={`${totals.protein}`} unit="g" />
              <TotalCard label="Carbs" value={`${totals.carbs}`} unit="g" />
              <TotalCard label="Fat" value={`${totals.fat}`} unit="g" />
            </div>
            <div>
              <div className="mb-3 flex items-center justify-between">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                  Selected meals ({plannedMeals.length})
                </h3>
                {plannedMeals.length > 0 && (
                  <button
                    type="button"
                    onClick={() => update({ plannedIds: [] })}
                    className="text-sm text-rose-700"
                  >
                    Clear all
                  </button>
                )}
              </div>
              {plannedMeals.length === 0 ? (
                <p className="rounded-xl border border-dashed border-slate-200 p-4 text-sm text-slate-500">
                  Add a breakfast, lunch, dinner, or snack to start today’s plan.
                </p>
              ) : (
                <ul className="space-y-2">
                  {plannedMeals.map((meal) => (
                    <li
                      key={meal.id}
                      className="flex items-center justify-between gap-3 rounded-xl bg-sage-50 p-3"
                    >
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
                        className="rounded-lg p-2 text-slate-500"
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
              className="w-full rounded-xl bg-sage-800 px-4 py-3 text-sm font-semibold text-white"
            >
              Generate grocery list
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
          planned={state.plannedIds.includes(openRecipe.id)}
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
          onToggle={toggleGrocery}
          onClose={() => setShowGrocery(false)}
        />
      )}
    </div>
  );
}

function MealCard({
  meal,
  planned,
  onAdd,
  onRemove,
  onOpen,
}: {
  meal: Meal;
  planned: boolean;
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
        <div>
          <h4 className="text-sm font-bold">Ingredients</h4>
          <ul className="mt-1 space-y-1 text-sm text-slate-600">
            {meal.ingredients.map((ingredient) => (
              <li key={ingredient}>{ingredient}</li>
            ))}
          </ul>
        </div>
        <div>
          <h4 className="text-sm font-bold">Steps</h4>
          <ol className="mt-1 list-decimal space-y-1 pl-4 text-sm text-slate-600">
            {meal.instructions.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
        </div>
      </div>
      <div className="mt-auto flex items-center justify-between gap-2 border-t border-sage-50 bg-sage-50 px-5 py-3">
        <button
          type="button"
          onClick={onOpen}
          className="inline-flex items-center gap-1.5 text-sm font-medium text-sage-800"
        >
          <ChefHat className="h-4 w-4" />
          View recipe
        </button>
        {planned ? (
          <button
            type="button"
            onClick={onRemove}
            className="rounded-xl bg-white px-3.5 py-2 text-sm font-medium text-sage-900"
          >
            Remove from plan
          </button>
        ) : (
          <button
            type="button"
            onClick={onAdd}
            className="inline-flex items-center gap-1.5 rounded-xl bg-sage-800 px-3.5 py-2 text-sm font-medium text-white"
          >
            <Plus className="h-4 w-4" />
            Add to today’s plan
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
  onClose,
  onAdd,
}: {
  meal: Meal;
  planned: boolean;
  onClose: () => void;
  onAdd: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="recipe-title"
        className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-2xl bg-white p-6 shadow-xl"
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-xs font-bold uppercase text-sage-800">{meal.category} · 100% dairy-free</p>
            <h3 id="recipe-title" className="mt-2 text-xl font-bold">
              {meal.title}
            </h3>
          </div>
          <button type="button" aria-label="Close recipe" onClick={onClose} className="rounded-lg p-1.5">
            <X className="h-5 w-5" />
          </button>
        </div>
        <p className="mt-3 text-sm text-slate-600">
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
          <button type="button" onClick={onClose} className="rounded-xl px-4 py-2 text-sm font-medium">
            Close
          </button>
          <button
            type="button"
            onClick={onAdd}
            disabled={planned}
            className="rounded-xl bg-sage-800 px-4 py-2 text-sm font-medium text-white disabled:opacity-60"
          >
            {planned ? "Already in today’s plan" : "Add to Allison’s plan"}
          </button>
        </div>
      </div>
    </div>
  );
}

function GroceryDialog({
  items,
  checked,
  onToggle,
  onClose,
}: {
  items: string[];
  checked: Record<string, boolean>;
  onToggle: (item: string) => void;
  onClose: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="grocery-title"
        className="flex max-h-[85vh] w-full max-w-md flex-col rounded-2xl bg-white p-6 shadow-xl"
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <h3 id="grocery-title" className="text-lg font-bold">
              Allison’s dairy-free grocery list
            </h3>
            <p className="text-sm text-slate-600">Built from the meals in today’s plan.</p>
          </div>
          <button type="button" aria-label="Close grocery list" onClick={onClose} className="rounded-lg p-1.5">
            <X className="h-5 w-5" />
          </button>
        </div>
        <div className="mt-4 flex-1 space-y-2 overflow-y-auto">
          {items.length === 0 ? (
            <p className="py-6 text-center text-sm text-slate-500">
              Add meals to today’s plan to build the grocery list.
            </p>
          ) : (
            items.map((item) => {
              const isChecked = Boolean(checked[item]);
              return (
                <button
                  key={item}
                  type="button"
                  onClick={() => onToggle(item)}
                  className={`flex w-full items-center gap-3 rounded-xl border p-2.5 text-left text-sm ${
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
        <button
          type="button"
          onClick={onClose}
          className="mt-4 w-full rounded-xl bg-sage-800 py-2.5 text-sm font-semibold text-white"
        >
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
  macrosReady,
  savedOk,
}: {
  dairyOk: boolean;
  syncSource: SyncSource | "checking";
  syncDetail: string;
  macrosReady: boolean;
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
      detail:
        syncSource === "cloud"
          ? "Connected and up to date"
          : syncSource === "checking"
            ? "Checking now"
            : syncDetail,
    },
    {
      name: "Macro and calorie totals",
      ok: macrosReady,
      detail: macrosReady ? "Calculating from today’s plan" : "Totals are not ready",
    },
    {
      name: "Plan and grocery save",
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
              className={`mt-1 h-2.5 w-2.5 shrink-0 rounded-full ${
                row.ok ? "bg-emerald-500 animate-pulse" : "bg-amber-400"
              }`}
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
