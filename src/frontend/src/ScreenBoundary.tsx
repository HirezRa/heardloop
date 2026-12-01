import { Component, type ReactNode } from 'react';
import { t } from './i18n';

/**
 * A rendering error in one screen shows a message with a reload button instead of blanking the whole app
 * (menu included). Keyed by screen in App, so moving to another screen starts clean.
 */
export default class ScreenBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: unknown) {
    console.error('screen render failed', error);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <section className="card" role="alert">
        <p>{t.ux.screenFailed}</p>
        <button type="button" className="primary" onClick={() => window.location.reload()}>
          {t.ux.reload}
        </button>
      </section>
    );
  }
}
