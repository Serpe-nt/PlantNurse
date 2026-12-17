import { render } from 'preact';
import { act } from 'preact/test-utils';
import { afterEach, describe, expect, it } from 'vitest';
import { compassText, mm, roundRotation } from '../geometry/frame';
import { setLanguage } from '../i18n';
import { NumberField } from '../ui/NumberField';
import { shortLabel } from './RoomCanvas';
import { clipChars } from './sheets';
import { draftOf, saveBody } from './model';
import { roomOut } from './testing';
import { firstProblem } from './validate';

const noLoneSurrogate = (text: string): boolean => {
  try {
    encodeURIComponent(text); // throws on a lone surrogate
    return true;
  } catch {
    return false;
  }
};

describe('text is cut on characters, not UTF-16 units', () => {
  it('keeps an emoji whole when the plan label is shortened', () => {
    const label = shortLabel('a'.repeat(10) + '🌵🌵🌵');
    expect(noLoneSurrogate(label)).toBe(true);
    expect(label).toBe('a'.repeat(10) + '🌵…');
    expect(shortLabel('Monstera')).toBe('Monstera');
  });

  it('lets a room name of 21 emoji be typed and cuts it at 40 characters', () => {
    expect(clipChars('🌵'.repeat(21), 40)).toBe('🌵'.repeat(21));
    expect(Array.from(clipChars('🌵'.repeat(45), 40))).toHaveLength(40);
  });
});

describe('sizes', () => {
  it('refuses a width the JSON body could not carry', () => {
    const room = draftOf(roomOut());
    room.width_m = Number('1e308');
    expect(firstProblem(room)).toContain('too big');
    expect(firstProblem({ ...room, width_m: 5 })).toBeNull();
    expect(Number.isFinite(saveBody({ ...room, width_m: 5 }, 1).room.width_m)).toBe(true);
  });
});

describe('millimetres and compass degrees match the server', () => {
  it('rounds a half millimetre to the even one, as Python does', () => {
    expect([mm(0.0125), mm(0.0135), mm(2.8125), mm(1.1875)]).toEqual([12, 14, 2812, 1188]);
    expect(mm(2.8125) + mm(1.1875)).toBe(4000); // the window the server accepts on a 4 m wall
    expect([mm(-0.0025), mm(-0.0035)]).toEqual([-2, -4]);
  });

  it('never shows 360 degrees, and keeps a typed rotation below 360', () => {
    expect(compassText(359.7)).toBe('N 0°');
    expect(compassText(359.4)).toBe('N 359°');
    expect(roundRotation(359.996)).toBe(0);
    expect(roundRotation(359.7)).toBe(359.7);
    expect(roundRotation(-0.004)).toBe(0);
  });
});

describe('NumberField in Ukrainian', () => {
  afterEach(() => setLanguage('en'));
  it('shows and nudges with a decimal comma', async () => {
    setLanguage('uk');
    const host = document.createElement('div');
    document.body.append(host);
    let seen: number | null = null;
    await act(() => render(<NumberField label="Dist" value={2.5} step={0.25} onChange={(v) => (seen = v)} />, host));
    const input = host.querySelector('input') as HTMLInputElement;
    expect(input.value).toBe('2,5');
    await act(() => (host.querySelectorAll('button')[1] as HTMLButtonElement).click());
    expect(seen).toBe(2.75);
    expect(input.value).toBe('2,75');
    await act(() => render(null, host));
    host.remove();
  });
});
