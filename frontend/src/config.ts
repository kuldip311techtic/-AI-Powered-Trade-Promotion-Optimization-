// The mock switch (the API base URL lives in src/api.ts: VITE_API_URL).
// VITE_USE_MOCKS defaults to false (real API); set VITE_USE_MOCKS=true to run on the built-in mock data.
const FALSY = new Set(["false", "0", "no", "off"]);

export const USE_MOCKS: boolean = !FALSY.has(String(import.meta.env.VITE_USE_MOCKS ?? "false").trim().toLowerCase());
