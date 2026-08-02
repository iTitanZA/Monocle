// @vitest-environment node
// Feature: install-folder-library, Property 36: Bridge errors carry the API message
// Validates: Requirements 8.7, 8.9
// Feature: install-folder-library, Property 37: local-file:// serves only files under configured folders
// Validates: Requirements 8.6, 8.8

import { describe, it, expect, vi, beforeEach } from "vitest";
import * as fc from "fast-check";

// Mock the 'path' module that installBridge.js requires
vi.mock("path", () => ({
  resolve: (p: string) => p,
  sep: "/",
}));

// Mock global fetch and AbortSignal.timeout before requiring the CJS module
const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);
vi.stubGlobal("AbortSignal", { timeout: (ms: number) => ({ ms }) });

describe("Property 36: Bridge errors carry the API message", async () => {
  // Import the module under test
  const { fetchApi } = await import("../../electron/installBridge.js") as any;

  beforeEach(() => {
    mockFetch.mockReset();
  });

  // Arbitrary for HTTP methods
  const httpMethodArb = fc.constantFrom("GET", "POST", "PUT", "DELETE", "PATCH");

  // Arbitrary for API paths (non-empty, starting with /)
  const apiPathArb = fc
    .stringOf(
      fc.constantFrom(..."abcdefghijklmnopqrstuvwxyz0123456789-_".split("")),
      { minLength: 1, maxLength: 50 }
    )
    .map((s) => "/" + s.replace(/^\/+/, ""));

  // Arbitrary for non-2xx status codes
  const errorStatusArb = fc.oneof(
    fc.integer({ min: 400, max: 499 }),
    fc.integer({ min: 500, max: 599 }),
    fc.integer({ min: 300, max: 399 })
  );

  // Arbitrary for error detail messages (non-empty strings)
  const detailMessageArb = fc
    .string({ minLength: 1, maxLength: 200 })
    .filter((s) => s.trim().length > 0);

  it("AC 8.7: non-2xx response with JSON detail field throws with that detail message", async () => {
    await fc.assert(
      fc.asyncProperty(
        httpMethodArb,
        apiPathArb,
        errorStatusArb,
        detailMessageArb,
        async (method, apiPath, status, detail) => {
          mockFetch.mockResolvedValueOnce({
            ok: false,
            status,
            json: async () => ({ detail }),
            text: async () => detail,
          });

          const error = await fetchApi(method, apiPath).catch((e: Error) => e);
          expect(error).toBeInstanceOf(Error);
          expect((error as Error).message).toBe(detail);
        }
      ),
      { numRuns: 100 }
    );
  });

  it("AC 8.7: non-2xx response with empty detail falls back to status message", async () => {
    await fc.assert(
      fc.asyncProperty(
        httpMethodArb,
        apiPathArb,
        errorStatusArb,
        async (method, apiPath, status) => {
          mockFetch.mockResolvedValueOnce({
            ok: false,
            status,
            json: async () => ({ detail: "" }),
            text: async () => "",
          });

          const error = await fetchApi(method, apiPath).catch((e: Error) => e);
          expect(error).toBeInstanceOf(Error);
          expect((error as Error).message).toBe(
            `${method} ${apiPath} failed with status ${status}`
          );
        }
      ),
      { numRuns: 100 }
    );
  });

  it("AC 8.7: non-2xx response with null detail falls back to status message", async () => {
    await fc.assert(
      fc.asyncProperty(
        httpMethodArb,
        apiPathArb,
        errorStatusArb,
        async (method, apiPath, status) => {
          mockFetch.mockResolvedValueOnce({
            ok: false,
            status,
            json: async () => ({ detail: null }),
            text: async () => "",
          });

          const error = await fetchApi(method, apiPath).catch((e: Error) => e);
          expect(error).toBeInstanceOf(Error);
          expect((error as Error).message).toBe(
            `${method} ${apiPath} failed with status ${status}`
          );
        }
      ),
      { numRuns: 100 }
    );
  });

  it("AC 8.7: non-2xx with unparseable JSON falls back to raw text body", async () => {
    await fc.assert(
      fc.asyncProperty(
        httpMethodArb,
        apiPathArb,
        errorStatusArb,
        detailMessageArb,
        async (method, apiPath, status, rawText) => {
          mockFetch.mockResolvedValueOnce({
            ok: false,
            status,
            json: async () => {
              throw new Error("not JSON");
            },
            text: async () => rawText,
          });

          const error = await fetchApi(method, apiPath).catch((e: Error) => e);
          expect(error).toBeInstanceOf(Error);
          expect((error as Error).message).toBe(rawText);
        }
      ),
      { numRuns: 100 }
    );
  });

  it("AC 8.9: transport failure throws with 'Monocle backend did not respond for <method> <path>'", async () => {
    await fc.assert(
      fc.asyncProperty(httpMethodArb, apiPathArb, async (method, apiPath) => {
        mockFetch.mockRejectedValueOnce(new Error("network error"));

        const error = await fetchApi(method, apiPath).catch((e: Error) => e);
        expect(error).toBeInstanceOf(Error);
        expect((error as Error).message).toBe(
          `Monocle backend did not respond for ${method} ${apiPath}`
        );
      }),
      { numRuns: 100 }
    );
  });

  it("AC 8.9: timeout failure (AbortError) throws with backend-did-not-respond message", async () => {
    await fc.assert(
      fc.asyncProperty(httpMethodArb, apiPathArb, async (method, apiPath) => {
        const abortError = new DOMException("signal timed out", "AbortError");
        mockFetch.mockRejectedValueOnce(abortError);

        const error = await fetchApi(method, apiPath).catch((e: Error) => e);
        expect(error).toBeInstanceOf(Error);
        expect((error as Error).message).toBe(
          `Monocle backend did not respond for ${method} ${apiPath}`
        );
      }),
      { numRuns: 100 }
    );
  });
});


// Feature: install-folder-library, Property 37: local-file:// serves only files under configured folders
// Validates: Requirements 8.6, 8.8
describe("Property 37: local-file:// serves only files under configured folders", async () => {
  const { normalizeRoot, refreshAllowedRoots, isAllowed } = await import(
    "../../electron/installBridge.js"
  ) as any;

  // Arbitrary for root folder names (simple alphabetic to avoid path issues)
  const folderNameArb = fc
    .stringOf(fc.constantFrom(..."abcdefghijklmnopqrstuvwxyz".split("")), {
      minLength: 1,
      maxLength: 20,
    });

  // Arbitrary for a list of unique root paths (unix-style absolute paths)
  const rootsArb = fc
    .uniqueArray(folderNameArb, { minLength: 1, maxLength: 5 })
    .map((names) => names.map((n) => "/" + n));

  // Arbitrary for a child filename/subfolder segment
  const childSegmentArb = fc
    .stringOf(fc.constantFrom(..."abcdefghijklmnopqrstuvwxyz0123456789".split("")), {
      minLength: 1,
      maxLength: 15,
    });

  beforeEach(() => {
    mockFetch.mockReset();
  });

  /**
   * Helper: configure allowedRoots by mocking the fetch responses
   * that refreshAllowedRoots calls internally (GET /install/folders and GET /offline/folders).
   */
  async function configureRoots(roots: string[]) {
    // refreshAllowedRoots calls fetchApi("GET", "/install/folders") and fetchApi("GET", "/offline/folders")
    // Each call triggers mockFetch, which should return the folder list
    const installFolders = roots.map((p) => ({ path: p }));
    mockFetch
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => installFolders,
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => [],
      });
    await refreshAllowedRoots();
  }

  it("AC 8.6: a file path directly under a configured root is allowed", async () => {
    await fc.assert(
      fc.asyncProperty(rootsArb, childSegmentArb, async (roots, child) => {
        await configureRoots(roots);
        // Pick the first root and construct a child path under it
        const root = roots[0];
        const filePath = root + "/" + child;
        expect(isAllowed(filePath)).toBe(true);
      }),
      { numRuns: 100 }
    );
  });

  it("AC 8.6: a nested file path under a configured root is allowed", async () => {
    await fc.assert(
      fc.asyncProperty(
        rootsArb,
        childSegmentArb,
        childSegmentArb,
        async (roots, sub, file) => {
          await configureRoots(roots);
          const root = roots[0];
          const filePath = root + "/" + sub + "/" + file;
          expect(isAllowed(filePath)).toBe(true);
        }
      ),
      { numRuns: 100 }
    );
  });

  it("AC 8.8: a path not under any configured root is denied", async () => {
    await fc.assert(
      fc.asyncProperty(
        rootsArb,
        folderNameArb,
        childSegmentArb,
        async (roots, outsideName, child) => {
          // Ensure the outside folder is not in the configured roots
          const outsideRoot = "/" + outsideName + "outside";
          fc.pre(!roots.some((r) => outsideRoot.startsWith(r + "/") || outsideRoot === r));
          await configureRoots(roots);
          const filePath = outsideRoot + "/" + child;
          expect(isAllowed(filePath)).toBe(false);
        }
      ),
      { numRuns: 100 }
    );
  });

  it("AC 8.8: a path that is a prefix of a root name but not a child is denied", async () => {
    await fc.assert(
      fc.asyncProperty(rootsArb, childSegmentArb, async (roots, suffix) => {
        await configureRoots(roots);
        // Construct a path like /root1extra/file — shares prefix with /root1 but is NOT a child
        const root = roots[0];
        const trickPath = root + suffix + "/somefile";
        // Only valid if trickPath root portion differs from actual root
        fc.pre(!roots.some((r) => (root + suffix).startsWith(r + "/") || (root + suffix) === r));
        expect(isAllowed(trickPath)).toBe(false);
      }),
      { numRuns: 100 }
    );
  });

  it("AC 8.8: the root path itself (without a child segment) is allowed", async () => {
    await fc.assert(
      fc.asyncProperty(rootsArb, async (roots) => {
        await configureRoots(roots);
        // The root directory itself should be allowed (p === root)
        for (const root of roots) {
          expect(isAllowed(root)).toBe(true);
        }
      }),
      { numRuns: 100 }
    );
  });

  it("normalizeRoot is idempotent", async () => {
    await fc.assert(
      fc.asyncProperty(folderNameArb, async (name) => {
        const p = "/" + name;
        const once = normalizeRoot(p);
        const twice = normalizeRoot(once);
        expect(twice).toBe(once);
      }),
      { numRuns: 100 }
    );
  });
});
