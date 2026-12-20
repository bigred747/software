import type { LisaDay, LisaSlot, LisaState, LisaWeek } from "./types";

const KEY = "lisa-brummer-kitchen.v1";

export const LISA_DAYS: LisaDay[] = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export const LISA_SLOTS: LisaSlot[] = ["Breakfast", "Mid-morning", "Lunch", "Afternoon", "Dinner", "Evening"];

function emptyWeek(): LisaWeek {
  return { Mon: {}, Tue: {}, Wed: {}, Thu: {}, Fri: {}, Sat: {}, Sun: {} };
}

export function emptyLisaState(): LisaState {
  return {
    week: emptyWeek(),
    activeDay: "Mon",
    category: "All",
    query: "",
    under20: false,
    flareMode: false,
    groceryIds: [],
    checkedGroceries: {},
  };
}

export function loadLisaState(): LisaState {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return emptyLisaState();
    const parsed = JSON.parse(raw) as Partial<LisaState>;
    return { ...emptyLisaState(), ...parsed, week: { ...emptyWeek(), ...parsed.week } };
  } catch {
    return emptyLisaState();
  }
}

export function saveLisaState(state: LisaState): boolean {
  try {
    localStorage.setItem(KEY, JSON.stringify(state));
    return localStorage.getItem(KEY) !== null;
  } catch {
    return false;
  }
}
