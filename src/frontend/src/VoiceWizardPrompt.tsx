import { useEffect, useState } from 'react';
import { getVoiceProfile, saveUiPrefs, type Me } from './api';
import { t } from './i18n';
import { applyPrefs } from './prefs';
import { markSeen, shouldPromptWizard } from './wizardProgress';
import { requestWizardOpen } from './voiceWizardOpen';

/**
 * One-time invitation to the voice-profile wizard (#84): editors and owners of a workspace with an empty
 * profile. Either button hides it for good in this workspace; the wizard stays on the profile screen.
 */
export default function VoiceWizardPrompt({
  me,
  workspaceId,
  role,
  onMeChange,
  onStart,
}: {
  me: Me;
  workspaceId: string | undefined;
  role: string | undefined;
  onMeChange: (me: Me) => void;
  onStart: () => void;
}) {
  const [empty, setEmpty] = useState(false);
  const eligible = shouldPromptWizard({
    role,
    workspaceId,
    profileEmpty: true,
    seen: me.ui_prefs.voice_wizard_seen,
  });

  useEffect(() => {
    setEmpty(false);
    if (!eligible || !workspaceId) return;
    let cancelled = false;
    void getVoiceProfile(workspaceId)
      .then((p) => {
        if (!cancelled) setEmpty(p.is_empty && p.can_edit);
      })
      .catch(() => {
        /* no prompt when the profile cannot be read */
      });
    return () => {
      cancelled = true;
    };
  }, [eligible, workspaceId]);

  if (!eligible || !empty || !workspaceId) return null;

  async function dismiss(start: boolean) {
    if (!workspaceId) return;
    setEmpty(false);
    if (start) {
      requestWizardOpen(workspaceId);
      onStart();
    }
    const next = { ...me.ui_prefs, voice_wizard_seen: markSeen(me.ui_prefs.voice_wizard_seen, workspaceId) };
    try {
      const saved = await saveUiPrefs(next);
      applyPrefs(saved);
      onMeChange({ ...me, ui_prefs: saved });
    } catch {
      /* hidden for this visit; it may show again next time */
    }
  }

  return (
    <div className="banner voice-wizard-prompt" role="status">
      <p>{t.voiceWizard.promptText}</p>
      <div className="actions">
        <button type="button" className="primary" onClick={() => void dismiss(true)}>
          {t.voiceWizard.promptStart}
        </button>
        <button type="button" onClick={() => void dismiss(false)}>
          {t.voiceWizard.promptLater}
        </button>
      </div>
    </div>
  );
}
