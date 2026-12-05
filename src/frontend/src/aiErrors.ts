/** Map AI HTTP / network failures to stable message keys for the Settings form (Prompt 52). */

export type AiErrorMessages = {
  slowUpstream: string;
  chooseModel: string;
  unreachable: string;
  tooMany: string;
  generic: string;
  byDetail: Record<string, string>;
};

export type AiErrorLike = {
  status?: number;
  detail?: string;
  network?: boolean;
};

/** Returns a user-facing string; never mentions .env variable names for the form flow. */
export function mapAiFormError(err: AiErrorLike, msgs: AiErrorMessages): string {
  if (err.network || err.status === 502 || err.status === 503 || err.status === 504) {
    return msgs.slowUpstream;
  }
  if (err.status === 429) return msgs.tooMany;
  const detail = err.detail ?? '';
  if (detail === 'not_configured' || detail === 'ai_model_required' || detail === 'choose_model') {
    return msgs.chooseModel;
  }
  if (detail === 'unreachable' || detail === 'timeout') {
    return msgs.unreachable;
  }
  const known = msgs.byDetail[detail];
  if (known) return known;
  return msgs.generic;
}
