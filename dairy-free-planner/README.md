# Allison Brummer’s Dairy-Free Meal Planner

A dairy-free meal planner with breakfast, lunch, dinner, and snack ideas, a daily plan, estimated macros, and a grocery list.

Calorie and macro numbers are estimates for planning. This is not medical advice. Check package labels, because brands differ.

## Run

```bash
npm install
npm run dev
```

Today’s plan, goals, and grocery checks save in the browser on this device.

**Sync & Update App** loads `meals.json` from the same site. If that file cannot be reached, the planner keeps the last saved meals, or the meals built into the app. The status lights turn green only when that check passes.

`npm run publish-live` builds the site. It does not commit or push.
