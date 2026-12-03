import { getWebApp } from './telegram';

// Each helper does nothing outside Telegram or on a client without haptics.
export const haptic = {
  tap: (): void => getWebApp()?.HapticFeedback?.impactOccurred('light'),
  select: (): void => getWebApp()?.HapticFeedback?.selectionChanged(),
  success: (): void => getWebApp()?.HapticFeedback?.notificationOccurred('success'),
  warning: (): void => getWebApp()?.HapticFeedback?.notificationOccurred('warning'),
  error: (): void => getWebApp()?.HapticFeedback?.notificationOccurred('error'),
};
