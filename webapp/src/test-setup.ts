import { options } from 'preact';

// Preact runs effects after the next frame: requestAnimationFrame, with a 100 ms timer as a fallback
// that then calls cancelAnimationFrame. A timer still pending when a test file ends fires after jsdom
// is torn down and fails the run with "cancelAnimationFrame is not defined". In tests, effects are
// flushed on a plain timer instead; act() still flushes them synchronously.
options.requestAnimationFrame = (callback: () => void): void => {
  setTimeout(callback, 0);
};
