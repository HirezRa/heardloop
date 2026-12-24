// Ask the profile screen to open the wizard (#84), whether it is already shown or loads next.

export const OPEN_WIZARD_EVENT = 'heardloop:open-voice-wizard';
const KEY = 'heardloop.openVoiceWizard';

export function requestWizardOpen(workspaceId: string): void {
  try {
    window.sessionStorage.setItem(KEY, workspaceId);
  } catch {
    /* storage blocked: the event below still reaches a mounted screen */
  }
  window.dispatchEvent(new Event(OPEN_WIZARD_EVENT));
}

/** True once when a request for this workspace is pending; the request is consumed. */
export function takeWizardOpen(workspaceId: string): boolean {
  try {
    if (window.sessionStorage.getItem(KEY) !== workspaceId) return false;
    window.sessionStorage.removeItem(KEY);
    return true;
  } catch {
    return false;
  }
}
