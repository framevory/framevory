import type { Schemas } from "../../lib/api/client";

export type SearchSettings = Schemas["SearchSettingsOut"];
export type SearchMethod = Schemas["SearchMethod"];

export const SEARCH_KEY = ["admin-search"] as const;
export const MIN_FILES = 5;
export const MAX_FILES = 200;
export const TOKENS_PER_FILE = 350; // average description with its name, date and size

/** What speaks for and against each method; the names are keys of the texts. */
export const METHODS = [
  {
    method: "combined",
    pros: ["checked", "language", "percent", "resilient"],
    cons: ["twoModels", "cost", "slow", "sends"],
  },
  {
    method: "embeddings",
    pros: ["fast", "cheap", "complete"],
    cons: ["embeddingModel", "loose", "noPercent"],
  },
  {
    method: "ai",
    pros: ["oneModel", "language", "percent"],
    cons: ["limit", "cost", "slow", "sends"],
  },
] as const;

/** Return what a method can use now with the models that are configured. */
export function activeMethod(
  settings: SearchSettings,
  method: SearchMethod,
): SearchMethod | "words" {
  const embeddings = method !== "ai" && settings.embeddings_ready;
  const ai = method !== "embeddings" && settings.ai_ready;
  if (embeddings && ai) return "combined";
  if (embeddings) return "embeddings";
  return ai ? "ai" : "words";
}

/** Return whether the AI model alone must search a library that it cannot compare completely. */
export function missesFiles(
  settings: SearchSettings,
  method: SearchMethod,
  files: number,
): boolean {
  return activeMethod(settings, method) === "ai" && settings.largest_library > files;
}
