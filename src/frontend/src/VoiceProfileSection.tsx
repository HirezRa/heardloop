import { FormEvent, useEffect, useId, useState } from 'react';
import { ApiError, getVoiceProfile, saveVoiceProfile, type VoiceProfile } from './api';
import { t } from './i18n';
import VoiceProfileTransfer from './VoiceProfileTransfer';
import VoiceWizard, { loadProgress } from './VoiceWizard';
import { hasProgress } from './wizardProgress';
import { OPEN_WIZARD_EVENT, takeWizardOpen } from './voiceWizardOpen';

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 403) return t.errors.forbidden;
    if (err.status === 422) return t.errors.invalid;
  }
  return t.errors.generic;
}

function linesToList(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function listToLines(items: string[]): string {
  return items.join('\n');
}

function csvToList(text: string): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const part of text.split(/[,;\n]/)) {
    const s = part.trim();
    if (!s) continue;
    const key = s.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(s);
  }
  return out;
}

export default function VoiceProfileSection({ workspaceId, aiOn = false }: { workspaceId: string; aiOn?: boolean }) {
  const [profile, setProfile] = useState<VoiceProfile | null>(null);
  const [voice, setVoice] = useState('');
  const [audience, setAudience] = useState('');
  const [storyBank, setStoryBank] = useState('');
  const [topics, setTopics] = useState('');
  const [neverSay, setNeverSay] = useState('');
  const [privateNotes, setPrivateNotes] = useState('');
  const [shareWhatWorked, setShareWhatWorked] = useState(true);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok?: string; error?: string }>({});
  const [wizardOpen, setWizardOpen] = useState(false);
  const [resumable, setResumable] = useState(false);

  const voiceId = useId();
  const audienceId = useId();
  const storyId = useId();
  const topicsId = useId();
  const neverId = useId();
  const notesId = useId();
  const shareId = useId();

  function fill(p: VoiceProfile) {
    setProfile(p);
    setVoice(p.voice);
    setAudience(p.audience);
    setStoryBank(listToLines(p.story_bank));
    setTopics(p.topics.join(', '));
    setNeverSay(p.never_say.join(', '));
    setPrivateNotes(p.private_notes);
    setShareWhatWorked(p.share_what_worked);
  }

  useEffect(() => {
    let cancelled = false;
    setMsg({});
    void getVoiceProfile(workspaceId)
      .then((p) => {
        if (!cancelled) fill(p);
      })
      .catch((err) => {
        if (!cancelled) setMsg({ error: errorText(err) });
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId]);

  useEffect(() => {
    setResumable(hasProgress(loadProgress(workspaceId)));
    if (takeWizardOpen(workspaceId)) setWizardOpen(true);
    const onOpen = () => {
      if (takeWizardOpen(workspaceId)) setWizardOpen(true);
    };
    window.addEventListener(OPEN_WIZARD_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_WIZARD_EVENT, onOpen);
  }, [workspaceId]);

  async function onSave(e: FormEvent) {
    e.preventDefault();
    if (!profile?.can_edit) return;
    setBusy(true);
    setMsg({});
    try {
      const saved = await saveVoiceProfile(workspaceId, {
        voice,
        audience,
        story_bank: linesToList(storyBank),
        topics: csvToList(topics),
        never_say: csvToList(neverSay),
        private_notes: privateNotes,
        share_what_worked: shareWhatWorked,
      });
      setProfile(saved);
      setMsg({ ok: t.settings.voiceProfile.saved });
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  const canEdit = !!profile?.can_edit;
  const vp = t.settings.voiceProfile;

  return (
    <div className="stack voice-profile">
      <p className="muted">{vp.intro}</p>
      {profile?.ai_is_cloud && (
        <p className="banner warn" role="status">
          {vp.cloudWarning}
        </p>
      )}
      {!canEdit && profile && <p className="muted small">{vp.readOnly}</p>}
      {canEdit && profile && !wizardOpen && (
        <div className="actions">
          <button type="button" className="voice-wizard-open" onClick={() => setWizardOpen(true)}>
            {resumable ? t.voiceWizard.resume : t.voiceWizard.open}
          </button>
        </div>
      )}
      {canEdit && profile && wizardOpen && (
        <VoiceWizard
          workspaceId={workspaceId}
          profile={profile}
          aiOn={aiOn}
          onSaved={(p) => {
            fill(p);
            setWizardOpen(false);
            setResumable(false);
            setMsg({ ok: t.voiceWizard.saved });
          }}
          onClose={() => {
            setWizardOpen(false);
            setResumable(hasProgress(loadProgress(workspaceId)));
          }}
        />
      )}
      {profile?.is_empty && <p className="muted small">{vp.emptyHint}</p>}
      {msg.error && (
        <p className="error" role="alert">
          {msg.error}
        </p>
      )}
      {msg.ok && (
        <p className="ok" role="status">
          {msg.ok}
        </p>
      )}
      <form className="form wide" hidden={wizardOpen} onSubmit={(e) => void onSave(e)}>
        <label htmlFor={voiceId}>
          {vp.voice}
          <span className="muted small">{vp.voiceHint}</span>
          <textarea
            id={voiceId}
            rows={4}
            maxLength={10_000}
            value={voice}
            disabled={busy || !canEdit}
            dir="auto"
            onChange={(e) => setVoice(e.target.value)}
          />
        </label>
        <label htmlFor={audienceId}>
          {vp.audience}
          <span className="muted small">{vp.audienceHint}</span>
          <textarea
            id={audienceId}
            rows={3}
            maxLength={10_000}
            value={audience}
            disabled={busy || !canEdit}
            dir="auto"
            onChange={(e) => setAudience(e.target.value)}
          />
        </label>
        <label htmlFor={storyId}>
          {vp.storyBank}
          <span className="muted small">{vp.storyBankHint}</span>
          <textarea
            id={storyId}
            rows={5}
            maxLength={50 * 2_000}
            value={storyBank}
            disabled={busy || !canEdit}
            dir="auto"
            onChange={(e) => setStoryBank(e.target.value)}
          />
        </label>
        <label htmlFor={topicsId}>
          {vp.topics}
          <span className="muted small">{vp.topicsHint}</span>
          <input
            id={topicsId}
            type="text"
            maxLength={40 * 80}
            value={topics}
            disabled={busy || !canEdit}
            dir="auto"
            onChange={(e) => setTopics(e.target.value)}
          />
        </label>
        <label htmlFor={neverId}>
          {vp.neverSay}
          <span className="muted small">{vp.neverSayHint}</span>
          <input
            id={neverId}
            type="text"
            maxLength={100 * 64}
            value={neverSay}
            disabled={busy || !canEdit}
            dir="auto"
            onChange={(e) => setNeverSay(e.target.value)}
          />
        </label>
        <label htmlFor={notesId}>
          {vp.privateNotes}
          <span className="muted small">{vp.privateNotesHint}</span>
          <textarea
            id={notesId}
            rows={3}
            maxLength={10_000}
            value={privateNotes}
            disabled={busy || !canEdit}
            dir="auto"
            onChange={(e) => setPrivateNotes(e.target.value)}
          />
        </label>
        <label htmlFor={shareId} className="row gap">
          <input
            id={shareId}
            type="checkbox"
            checked={shareWhatWorked}
            disabled={busy || !canEdit}
            onChange={(e) => setShareWhatWorked(e.target.checked)}
          />
          <span>
            {vp.shareWhatWorked}
            <span className="muted small"> — {vp.shareWhatWorkedHint}</span>
          </span>
        </label>
        {canEdit && (
          <div className="actions">
            <button type="submit" className="primary" disabled={busy} style={{ minHeight: 44 }}>
              {vp.save}
            </button>
          </div>
        )}
      </form>
      {profile && !wizardOpen && <VoiceProfileTransfer workspaceId={workspaceId} canEdit={canEdit} onImported={fill} />}
    </div>
  );
}
