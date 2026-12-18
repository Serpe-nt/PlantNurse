import type { JSX } from 'preact';
import { render } from 'preact';
import { useState } from 'preact/hooks';
import { act } from 'preact/test-utils';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { mod360 } from '../geometry/frame';
import { ListRow } from './ListRow';
import { NumberField } from './NumberField';
import { ErrorState, Loading } from './States';

let host: HTMLElement | null = null;
const tick = (): Promise<void> => act(() => new Promise((resolve) => setTimeout(resolve, 0)));

async function mount(node: JSX.Element): Promise<HTMLElement> {
  host = document.createElement('div');
  document.body.append(host);
  await act(() => render(node, host!));
  await tick();
  return host;
}

afterEach(async () => {
  if (host) {
    await act(() => render(null, host!));
    host.remove();
    host = null;
  }
});

function typeInto(input: HTMLInputElement, text: string): void {
  input.value = text;
  input.dispatchEvent(new Event('input', { bubbles: true }));
}

describe('Q41 NumberField typing', () => {
  it('a typed -15 degrees is stored as 345 even though -1 wraps to 359 mid-typing', async () => {
    let stored: number | null = null;
    function Harness(): JSX.Element {
      const [facing, setFacing] = useState<number | null>(180);
      stored = facing;
      return (
        <NumberField label="Azimuth" step={1} min={0} max={359} value={facing} onChange={(v) => setFacing(v === null ? null : mod360(v))} />
      );
    }
    const root = await mount(<Harness />);
    const input = root.querySelector('input')!;
    await act(() => typeInto(input, '-'));
    await act(() => typeInto(input, '-1'));
    expect(input.value).toBe('-1');
    await act(() => typeInto(input, '-15'));
    expect(stored).toBe(345);
    await act(() => {
      input.dispatchEvent(new Event('blur'));
    });
    expect(input.value).toBe('345');
  });

  it('still follows a value changed from outside', async () => {
    const root = await mount(<NumberField label="W" value={1} onChange={() => undefined} />);
    await act(() => render(<NumberField label="W" value={7} onChange={() => undefined} />, root));
    expect(root.querySelector('input')!.value).toBe('7');
  });
});

describe('Q41 NumberField stepper', () => {
  it('moves exactly one step from an off-grid value, both ways', async () => {
    const onChange = vi.fn();
    const root = await mount(<NumberField label="Height" value={0.83} step={0.05} min={0.05} unit="m" onChange={onChange} />);
    const [minus, plus] = root.querySelectorAll('button');
    await act(() => plus!.click());
    expect(onChange).toHaveBeenLastCalledWith(0.88);
    await act(() => minus!.click());
    expect(onChange).toHaveBeenLastCalledWith(0.78);
  });

  it('still clamps to min and max', async () => {
    const onChange = vi.fn();
    const root = await mount(<NumberField label="H" value={0.07} step={0.05} min={0.05} max={2} onChange={onChange} />);
    await act(() => root.querySelectorAll('button')[0]!.click());
    expect(onChange).toHaveBeenLastCalledWith(0.05);
  });
});

describe('Q41 accessible names', () => {
  it('the input label holds the label text and unit but no stepper button', async () => {
    const root = await mount(<NumberField label="Width" unit="m" value={2} onChange={() => undefined} />);
    const input = root.querySelector<HTMLInputElement>('input')!;
    const label = input.closest('label')!;
    expect(label.querySelector('button')).toBeNull();
    expect(label.textContent).toBe('Widthm');
    expect(root.querySelectorAll('button')).toHaveLength(2);
    expect(root.querySelector('button')!.getAttribute('aria-label')).toBe('Decrease Width');
  });

  it('keeps focus in the app when Try again swaps the error for the loading state', async () => {
    function Harness(): JSX.Element {
      const [status, setStatus] = useState<'error' | 'loading'>('error');
      return status === 'error' ? <ErrorState error={new Error('boom')} onRetry={() => setStatus('loading')} /> : <Loading />;
    }
    const root = await mount(<Harness />);
    const retry = root.querySelector('button')!;
    retry.focus();
    await act(() => retry.click());
    await tick();
    expect(document.activeElement).toBe(root.querySelector('[role="status"]'));
  });

  it('a Loading mounted without a retry does not take the focus', async () => {
    await mount(<Loading />);
    expect(document.activeElement).toBe(document.body);
  });

  it('the row chevron is hidden from assistive technology', async () => {
    const root = await mount(<ListRow title="Rooms" trailing="›" onClick={() => undefined} />);
    expect(root.querySelector('.row-trailing')!.getAttribute('aria-hidden')).toBe('true');
  });
});
