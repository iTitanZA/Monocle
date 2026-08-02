const path = require("path");

const API_PORT = 38473;
const API_BASE = `http://127.0.0.1:${API_PORT}`;

let allowedRoots = []; // normalized, lower-cased on win32

/**
 * Normalize a folder path for comparison.
 * On Windows, the result is lower-cased so that path checks are
 * case-insensitive.
 */
function normalizeRoot(p) {
  const resolved = path.resolve(p);
  return process.platform === "win32" ? resolved.toLowerCase() : resolved;
}

/**
 * Refresh the set of allowed roots by fetching both install and offline
 * folder lists from the backend.  On failure the existing allowedRoots
 * are preserved.
 */
async function refreshAllowedRoots() {
  try {
    const [install, offline] = await Promise.all([
      fetchApi("GET", "/install/folders").catch(() => []),
      fetchApi("GET", "/offline/folders").catch(() => []),
    ]);
    allowedRoots = [...install, ...offline].map((f) => normalizeRoot(f.path));
  } catch {
    // keep existing roots on failure
  }
  return allowedRoots.length;
}

/**
 * Check whether a given file path falls under one of the configured
 * allowed roots (install folders or offline folders).
 */
function isAllowed(filePath) {
  const p = normalizeRoot(path.resolve(filePath));
  return allowedRoots.some((root) => {
    if (p === root) return true;
    // A drive root ("G:" -> "G:\") already ends with a separator; appending
    // another one would produce "g:\\" and never match a real child path.
    const prefix = root.endsWith(path.sep) ? root : root + path.sep;
    return p.startsWith(prefix);
  });
}

/**
 * Enhanced fetch wrapper for the Monocle backend API.
 *
 * - Uses AbortSignal.timeout for per-request deadlines (AC 8.9).
 * - On transport failure (network error, timeout), throws with
 *   "Monocle backend did not respond for <method> <path>" (AC 8.9).
 * - On non-2xx responses, throws with the response detail JSON field,
 *   then raw text body, then a status-based message (AC 8.7).
 *
 * @param {string} method - HTTP method (GET, POST, DELETE, etc.)
 * @param {string} apiPath - API path (e.g. "/install/folders")
 * @param {object|undefined} body - Optional request body (will be JSON-serialized)
 * @param {number} timeoutMs - Request timeout in milliseconds (default 30000)
 * @returns {Promise<any>} Parsed JSON response body
 */
async function fetchApi(method, apiPath, body, timeoutMs = 30000) {
  const opts = { method, signal: AbortSignal.timeout(timeoutMs) };
  if (body) {
    opts.body = JSON.stringify(body);
    opts.headers = { "Content-Type": "application/json" };
  }
  let res;
  try {
    res = await fetch(`${API_BASE}${apiPath}`, opts);
  } catch (e) {
    throw new Error(
      `Monocle backend did not respond for ${method} ${apiPath}`
    );
  }
  if (!res.ok) {
    let detail = "";
    try {
      detail = (await res.json())?.detail ?? "";
    } catch {
      detail = await res.text().catch(() => "");
    }
    throw new Error(
      detail || `${method} ${apiPath} failed with status ${res.status}`
    );
  }
  return res.json();
}

module.exports = { fetchApi, normalizeRoot, refreshAllowedRoots, isAllowed };
