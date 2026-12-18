import type { ComponentChildren, JSX } from 'preact';
import { Link } from '../shell/router';

interface Props {
  title: ComponentChildren;
  subtitle?: ComponentChildren;
  /** Decorative only (a chevron, a count the title already says): hidden from assistive technology. */
  trailing?: ComponentChildren;
  /** An in-app path: the row is a link. */
  href?: string;
  /** The row is a button. */
  onClick?: () => void;
}

export function ListRow({ title, subtitle, trailing, href, onClick }: Props): JSX.Element {
  const body = (
    <>
      <span class="row-text">
        <span class="row-title">{title}</span>
        {subtitle && <span class="row-subtitle">{subtitle}</span>}
      </span>
      {trailing && <span class="row-trailing" aria-hidden="true">{trailing}</span>}
    </>
  );
  if (href) {
    return (
      <Link href={href} class="row">
        {body}
      </Link>
    );
  }
  if (onClick) {
    return (
      <button type="button" class="row" onClick={onClick}>
        {body}
      </button>
    );
  }
  return <div class="row">{body}</div>;
}
