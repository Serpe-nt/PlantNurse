import { useEffect } from 'preact/hooks';
import { getWebApp } from './telegram';

export interface MainButtonOptions {
  text: string;
  onClick: () => void;
  disabled?: boolean;
  loading?: boolean;
}

/** Show Telegram's MainButton while the caller is mounted; pass null to hide it. */
export function useMainButton(options: MainButtonOptions | null): void {
  const text = options?.text;
  const disabled = options?.disabled ?? false;
  const loading = options?.loading ?? false;
  const onClick = options?.onClick;
  const on = options !== null;
  useEffect(() => {
    const button = getWebApp()?.MainButton;
    if (!button || !on || !onClick || text === undefined) return undefined;
    button.setParams({ text, is_active: !disabled, is_visible: true });
    if (loading) button.showProgress(false);
    else button.hideProgress();
    button.onClick(onClick);
    return () => {
      button.offClick(onClick);
      button.hideProgress();
      button.hide();
    };
  }, [on, text, disabled, loading, onClick]);
}
