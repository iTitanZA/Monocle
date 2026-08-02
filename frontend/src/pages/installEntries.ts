/**
 * Pure helpers for install entry filtering, sorting, and URL construction.
 * Extracted from Library.tsx so they are testable without a DOM.
 */

/**
 * Builds a `local-file://` URL for the entry's icon image,
 * normalizing backslashes to forward slashes.
 */
export function iconUrl(entryPath: string, iconFile: string): string {
  return `local-file://${entryPath.replace(/\\/g, "/")}/${iconFile}`;
}

/**
 * Returns true when the title contains the search query (case-insensitive).
 * A query that is empty or all whitespace matches everything.
 */
export function matchesSearch(title: string, search: string): boolean {
  const trimmed = search.trim();
  if (trimmed === "") return true;
  return title.toLowerCase().includes(trimmed.toLowerCase());
}

/**
 * Returns a new array sorted by title using locale-aware, case-insensitive comparison.
 */
export function sortByTitle<T extends { title: string }>(entries: T[]): T[] {
  return [...entries].sort((a, b) =>
    a.title.localeCompare(b.title, undefined, { sensitivity: "base" })
  );
}
