// Safe to use in client components: no Node imports.

/** Observed rather than forecast: a target already complete at the issue (decision of 2026-12-30). */
export function isObserved(meta: { kind?: string }): boolean {
  return meta.kind === "observed";
}
