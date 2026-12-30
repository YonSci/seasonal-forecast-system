// Safe to use in client components: no Node imports.

/** Observed rather than forecast: a target already complete at the issue (decision of 2026-12-30). */
export function isObserved(meta: { kind?: string }): boolean {
  return meta.kind === "observed";
}

/** Skill judged on what the forecast adds to the months already measured (phase 6, question 1). */
export function scoresAdded(meta: { skill_mask?: { score: string } }): boolean {
  return meta.skill_mask?.score === "rpss_added";
}
