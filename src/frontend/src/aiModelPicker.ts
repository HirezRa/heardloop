/** Pure helpers for the AI settings model select (Prompt 53 / 53 follow-up). */

export type ModelOption = { id: string; label: string };

/** After a server list refresh: keep the current model selected when it is still listed. */
export function afterModelRefresh(
  listed: ModelOption[],
  currentModel: string,
): { models: ModelOption[]; model: string; manualModel: boolean } {
  const trimmed = currentModel.trim();
  if (!trimmed && listed.length === 1) {
    return { models: listed, model: listed[0].id, manualModel: false };
  }
  if (trimmed && listed.some((m) => m.id === trimmed)) {
    return { models: listed, model: trimmed, manualModel: false };
  }
  if (trimmed && listed.length > 0) {
    return { models: listed, model: trimmed, manualModel: true };
  }
  return { models: listed, model: trimmed, manualModel: false };
}

/** Filter the select options; empty query returns the full list (all visible). */
export function filterModels(models: ModelOption[], query: string): ModelOption[] {
  const q = query.trim().toLowerCase();
  if (!q) return models;
  return models.filter(
    (m) => m.id.toLowerCase().includes(q) || m.label.toLowerCase().includes(q),
  );
}
