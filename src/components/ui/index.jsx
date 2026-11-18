import React from 'react';
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Info,
  Loader2,
  X,
} from 'lucide-react';
import { cn } from '../../lib/utils';

/**
 * Shared interface primitives.
 *
 * One implementation each of the things every screen needs. Colours are
 * referenced by role (success, warning, info, destructive, brand) — never by
 * hue — so every screen states meaning and the palette lives in index.css.
 */

// --------------------------------------------------------------------- brand
/** The product mark: a voice waveform. Decorative; the name beside it carries meaning. */
export function Logo({ className }) {
  return (
    <span
      className={cn(
        'inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-primary text-brand dark:bg-secondary dark:ring-1 dark:ring-inset dark:ring-border',
        className,
      )}
      aria-hidden
    >
      <svg viewBox="0 0 20 20" className="h-4 w-4" fill="currentColor">
        <rect x="2" y="8" width="2.5" height="4" rx="1.25" />
        <rect x="6.25" y="5" width="2.5" height="10" rx="1.25" />
        <rect x="10.5" y="2.5" width="2.5" height="15" rx="1.25" />
        <rect x="14.75" y="6.5" width="2.5" height="7" rx="1.25" />
      </svg>
    </span>
  );
}

// ------------------------------------------------------------------ surfaces
export function Card({ className, children, ...props }) {
  return (
    <div
      className={cn(
        'min-w-0 max-w-full rounded-xl border border-border bg-card text-card-foreground shadow-xs',
        className,
      )}
      {...props}
    >
      {children}
    </div>
  );
}

export function CardHeader({ title, description, actions, className }) {
  return (
    <div
      className={cn(
        'flex flex-col gap-3 border-b border-border px-4 py-3.5 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between sm:px-5',
        className,
      )}
    >
      <div className="min-w-0">
        <h2 className="text-sm font-semibold tracking-tight">{title}</h2>
        {description && <p className="mt-0.5 text-sm text-muted-foreground">{description}</p>}
      </div>
      {actions && (
        <div className="flex w-full min-w-0 flex-wrap items-center gap-2 sm:w-auto sm:max-w-full [&>*]:min-w-0 [&>*]:max-w-full">
          {actions}
        </div>
      )}
    </div>
  );
}

export function PageHeader({ title, description, actions }) {
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-end sm:justify-between">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}
      </div>
      {actions && (
        <div className="flex w-full min-w-0 flex-wrap items-center gap-2 sm:w-auto [&>*]:min-w-0">
          {actions}
        </div>
      )}
    </div>
  );
}

/** A small heading that names a group inside a card or dialog. */
export function SectionLabel({ as: Component = 'h3', className, children }) {
  return (
    <Component className={cn('text-xs font-medium text-muted-foreground', className)}>{children}</Component>
  );
}

/** A recessed block for read-only detail: a summary, a value, a code snippet. */
export function Inset({ className, children, ...props }) {
  return (
    <div className={cn('rounded-lg bg-muted/60 p-3 text-sm', className)} {...props}>
      {children}
    </div>
  );
}

/**
 * A long page split into named sections, with a sticky index beside it on wide
 * screens. The index follows the reader: the section nearest the top of the
 * viewport is marked current. Each child section carries the matching `id`.
 */
export function PageSections({ sections, children, label = 'On this page' }) {
  const [current, setCurrent] = React.useState(sections[0]?.id);
  const ids = sections.map((section) => section.id).join(',');

  React.useEffect(() => {
    if (typeof window.IntersectionObserver !== 'function') return undefined;
    const visible = new Map();
    const observer = new window.IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => visible.set(entry.target.id, entry.isIntersecting));
        const first = ids.split(',').find((id) => visible.get(id));
        if (first) setCurrent(first);
      },
      // A section counts as current once it reaches the band under the sticky header.
      { rootMargin: '-64px 0px -60% 0px' },
    );
    ids.split(',').forEach((id) => {
      const node = document.getElementById(id);
      if (node) observer.observe(node);
    });
    return () => observer.disconnect();
  }, [ids]);

  return (
    <div className="lg:grid lg:grid-cols-[11rem_minmax(0,1fr)] lg:items-start lg:gap-8">
      <nav aria-label={label} className="hidden lg:sticky lg:top-20 lg:block">
        <p className="px-2 pb-2 text-2xs font-medium text-muted-foreground">{label}</p>
        <ul className="space-y-px border-l border-border">
          {sections.map((section) => (
            <li key={section.id}>
              <a
                href={`#${section.id}`}
                aria-current={current === section.id ? 'location' : undefined}
                onClick={() => setCurrent(section.id)}
                className={cn(
                  '-ml-px block border-l px-3 py-1.5 text-sm transition-colors',
                  current === section.id
                    ? 'border-foreground font-medium text-foreground'
                    : 'border-transparent text-muted-foreground hover:border-border hover:text-foreground',
                )}
              >
                {section.label}
              </a>
            </li>
          ))}
        </ul>
      </nav>
      <div className="min-w-0 space-y-5 [&>[id]]:scroll-mt-20">{children}</div>
    </div>
  );
}

// ------------------------------------------------------------------ controls
const BUTTON_VARIANTS = {
  primary: 'bg-primary text-primary-foreground shadow-xs hover:bg-primary/90',
  secondary: 'bg-secondary text-secondary-foreground hover:bg-secondary/70',
  outline: 'border border-input bg-card shadow-xs hover:bg-accent hover:text-accent-foreground',
  ghost: 'bg-transparent text-muted-foreground hover:bg-accent hover:text-foreground',
  danger: 'bg-destructive text-destructive-foreground shadow-xs hover:bg-destructive/90',
};

const BUTTON_SIZES = {
  sm: 'h-7 gap-1.5 px-2.5 text-xs [&_svg]:h-3.5 [&_svg]:w-3.5',
  md: 'h-8 gap-2 px-3 text-sm [&_svg]:h-4 [&_svg]:w-4',
  lg: 'h-10 gap-2 px-4 text-sm [&_svg]:h-4 [&_svg]:w-4',
};

/**
 * A button, or a link that looks like one.
 *
 * `as` exists so navigation renders a real anchor: an anchor nested inside a
 * button is invalid markup, and a button that navigates cannot be opened in a
 * new tab or middle-clicked.
 */
export function Button({
  as: Component = 'button',
  variant = 'primary',
  size = 'md',
  isPending = false,
  disabled,
  className,
  children,
  ...props
}) {
  const isNative = Component === 'button';
  const isDisabled = disabled || isPending;

  return (
    <Component
      // Prevented while pending, so a slow action cannot be submitted twice —
      // which for a dial button means two calls to the same person.
      {...(isNative ? { disabled: isDisabled } : { 'aria-disabled': isDisabled || undefined })}
      {...(isNative && !props.type ? { type: 'button' } : {})}
      className={cn(
        'inline-flex shrink-0 select-none items-center justify-center whitespace-nowrap rounded-md font-medium transition-colors [&_svg]:shrink-0',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 focus-visible:ring-offset-1 focus-visible:ring-offset-background',
        'disabled:pointer-events-none disabled:opacity-50',
        isDisabled && !isNative && 'pointer-events-none opacity-50',
        BUTTON_VARIANTS[variant],
        BUTTON_SIZES[size],
        className,
      )}
      {...props}
    >
      {isPending && <Loader2 className="animate-spin" aria-hidden />}
      {children}
    </Component>
  );
}

export function Field({ label, hint, error, required, children, className }) {
  return (
    <label className={cn('block space-y-1.5', className)}>
      <span className="text-sm font-medium">
        {label}
        {required && <span className="ml-0.5 text-destructive">*</span>}
      </span>
      {children}
      {error ? (
        <span className="block text-xs font-medium text-destructive">{error}</span>
      ) : (
        hint && <span className="block text-xs leading-relaxed text-muted-foreground">{hint}</span>
      )}
    </label>
  );
}

/**
 * A titled group of controls — several buttons, a row of selects.
 *
 * Not a `Field`: `Field` is a `<label>`, and a label names its first labelable
 * descendant, so a button inside one is announced by the field's title rather
 * than its own text. A `<fieldset>` with a legend groups without renaming.
 */
export function FieldGroup({ label, hint, children, className }) {
  return (
    <fieldset className={cn('space-y-1.5 border-0 p-0', className)}>
      <legend className="text-sm font-medium">{label}</legend>
      {children}
      {hint && <span className="block text-xs leading-relaxed text-muted-foreground">{hint}</span>}
    </fieldset>
  );
}

export const inputClass = cn(
  'w-full rounded-md border border-input bg-card px-3 py-1.5 text-sm shadow-xs transition-[border-color,box-shadow]',
  'placeholder:text-muted-foreground/70',
  'focus:border-ring focus:outline-none focus:ring-[3px] focus:ring-ring/15',
  'disabled:cursor-not-allowed disabled:bg-muted/50 disabled:opacity-70',
  'aria-[invalid=true]:border-destructive aria-[invalid=true]:ring-destructive/15',
);

export function Input({ className, ...props }) {
  return <input className={cn(inputClass, 'h-8', className)} {...props} />;
}

/**
 * A native select, restyled.
 *
 * Native, because it is the accessible and mobile-friendly control. The
 * chevron is drawn by the `select-chevron` class in index.css.
 */
export function Select({ className, children, ...props }) {
  return (
    <select className={cn(inputClass, 'select-chevron h-8 appearance-none pr-8', className)} {...props}>
      {children}
    </select>
  );
}

/**
 * A small set of mutually exclusive options shown side by side — a period,
 * a view. A radio group underneath, so arrow keys and screen readers work.
 */
export function SegmentedControl({ options, value, onChange, label, className }) {
  const name = React.useId();
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className={cn('inline-flex h-8 items-center gap-0.5 rounded-md border border-input bg-muted/50 p-0.5', className)}
    >
      {options.map((option) => {
        const checked = option.value === value;
        return (
          <label
            key={option.value}
            className={cn(
              'relative flex h-full cursor-pointer select-none items-center rounded-[5px] px-2.5 text-xs font-medium transition-colors',
              'has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring/40',
              checked ? 'bg-card text-foreground shadow-xs ring-1 ring-border' : 'text-muted-foreground hover:text-foreground',
            )}
          >
            <input
              type="radio"
              name={name}
              value={option.value}
              checked={checked}
              onChange={() => onChange(option.value)}
              className="sr-only"
            />
            {option.label}
          </label>
        );
      })}
    </div>
  );
}

export const Textarea = React.forwardRef(function Textarea({ className, ...props }, ref) {
  return <textarea ref={ref} className={cn(inputClass, 'min-h-[96px] py-2 leading-relaxed', className)} {...props} />;
});

export function Toggle({ checked, onChange, label, description, disabled }) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div className="min-w-0">
        <p className="text-sm font-medium">{label}</p>
        {description && <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">{description}</p>}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cn(
          'relative mt-0.5 h-5 w-9 shrink-0 rounded-full border border-transparent transition-colors disabled:opacity-50',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 focus-visible:ring-offset-1 focus-visible:ring-offset-background',
          checked ? 'bg-primary' : 'bg-input',
        )}
      >
        <span
          className={cn(
            'absolute left-0.5 top-0.5 h-3.5 w-3.5 rounded-full bg-background shadow-sm transition-transform',
            checked ? 'translate-x-4' : 'translate-x-0',
          )}
        />
      </button>
    </div>
  );
}

/** A keyboard key, for shortcut hints. */
export function Kbd({ className, children }) {
  return (
    <kbd
      className={cn(
        'inline-flex h-5 min-w-5 items-center justify-center rounded border border-border bg-muted px-1 font-sans text-2xs font-medium text-muted-foreground',
        className,
      )}
    >
      {children}
    </kbd>
  );
}

export function Avatar({ label, className }) {
  return (
    <span
      className={cn(
        'inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-brand/25 to-chart-2/25 text-2xs font-semibold text-foreground',
        className,
      )}
      aria-hidden
    >
      {label}
    </span>
  );
}

// -------------------------------------------------------------------- status
const BADGE_TONES = {
  neutral: 'border-border bg-muted/60 text-muted-foreground',
  positive: 'border-success/20 bg-success/10 text-success',
  caution: 'border-warning/25 bg-warning/10 text-warning',
  critical: 'border-destructive/20 bg-destructive/10 text-destructive',
  info: 'border-info/20 bg-info/10 text-info',
};

const DOT_TONES = {
  neutral: 'bg-muted-foreground/60',
  positive: 'bg-success',
  caution: 'bg-warning',
  critical: 'bg-destructive',
  info: 'bg-info',
};

export function Badge({ tone = 'neutral', dot = false, className, children }) {
  return (
    <span
      className={cn(
        'inline-flex max-w-full items-center gap-1.5 whitespace-normal break-words rounded-md border px-1.5 py-px text-left text-xs font-medium leading-5',
        BADGE_TONES[tone] || BADGE_TONES.neutral,
        className,
      )}
    >
      {dot && <StatusDot tone={tone} />}
      {children}
    </span>
  );
}

/** A coloured dot; `pulse` marks something happening right now. */
export function StatusDot({ tone = 'neutral', pulse = false, className }) {
  return (
    <span className={cn('relative inline-flex h-1.5 w-1.5 shrink-0', className)} aria-hidden>
      {pulse && (
        <span
          className={cn('absolute inline-flex h-full w-full animate-ping rounded-full opacity-60', DOT_TONES[tone])}
        />
      )}
      <span className={cn('relative inline-flex h-1.5 w-1.5 rounded-full', DOT_TONES[tone])} />
    </span>
  );
}

export function Spinner({ label = 'Loading', className }) {
  return (
    <div className={cn('flex items-center justify-center gap-2 py-12', className)} role="status">
      <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" aria-hidden />
      <span className="text-sm text-muted-foreground">{label}…</span>
    </div>
  );
}

// ------------------------------------------------------------------ callouts
const CALLOUT_TONES = {
  neutral: { box: 'border-border bg-muted/40', icon: 'text-muted-foreground', Icon: Info },
  info: { box: 'border-info/25 bg-info/5', icon: 'text-info', Icon: Info },
  success: { box: 'border-success/25 bg-success/5', icon: 'text-success', Icon: CheckCircle2 },
  warning: { box: 'border-warning/30 bg-warning/5', icon: 'text-warning', Icon: AlertTriangle },
  critical: { box: 'border-destructive/30 bg-destructive/5', icon: 'text-destructive', Icon: AlertCircle },
};

/**
 * A notice inside the flow of a page: a warning to act on, a note about how
 * something behaves, a confirmation. One component, so the same kind of
 * message looks the same on every screen.
 */
export function Callout({ tone = 'neutral', title, icon, action, size = 'md', className, children, ...props }) {
  const style = CALLOUT_TONES[tone] || CALLOUT_TONES.neutral;
  const Icon = icon === undefined ? style.Icon : icon;
  const compact = size === 'sm';

  return (
    <div
      className={cn(
        'flex flex-wrap items-start gap-x-3 gap-y-2 rounded-lg border',
        compact ? 'px-3 py-2 text-xs' : 'p-3.5 text-sm',
        style.box,
        className,
      )}
      {...props}
    >
      {Icon && <Icon className={cn('mt-0.5 shrink-0', compact ? 'h-3.5 w-3.5' : 'h-4 w-4', style.icon)} aria-hidden />}
      <div className="min-w-0 flex-1 basis-60">
        {title && <p className="font-medium text-foreground">{title}</p>}
        {children && (
          <div className={cn('leading-relaxed text-muted-foreground', title && 'mt-0.5')}>{children}</div>
        )}
      </div>
      {action && <div className="flex shrink-0 items-center gap-2">{action}</div>}
    </div>
  );
}

/**
 * Error display.
 *
 * Shows the message the API wrote for the user. Where the server supplied a
 * support reference, it is shown too — that is the string that joins this
 * screen to the server log entry.
 */
export function ErrorState({ error, onRetry, className }) {
  if (!error) return null;
  const isConfiguration = error.isNotConfigured;

  return (
    <Callout
      role="alert"
      tone={isConfiguration ? 'warning' : 'critical'}
      icon={isConfiguration ? Info : AlertCircle}
      className={className}
      title={error.message}
      action={
        onRetry && (
          <Button variant="outline" size="sm" onClick={onRetry}>
            Try again
          </Button>
        )
      }
    >
      {(Array.isArray(error.details?.fields) && error.details.fields.length > 0) || error.reference ? (
        <>
          {Array.isArray(error.details?.fields) && error.details.fields.length > 0 && (
            <ul className="list-disc space-y-0.5 pl-4 text-xs">
              {error.details.fields.map(({ field, message }) => (
                <li key={`${field}:${message}`}>
                  {field ? <span className="font-medium text-foreground">{field}: </span> : null}
                  {message}
                </li>
              ))}
            </ul>
          )}
          {error.reference && (
            <p className="mt-1 text-xs">
              Reference <code className="font-mono">{error.reference}</code>
            </p>
          )}
        </>
      ) : null}
    </Callout>
  );
}

export function EmptyState({ icon: Icon, title, description, action, className }) {
  return (
    <div className={cn('flex flex-col items-center justify-center gap-3 px-6 py-14 text-center', className)}>
      {Icon && (
        <div className="flex h-10 w-10 items-center justify-center rounded-lg border border-border bg-card shadow-xs">
          <Icon className="h-[18px] w-[18px] text-muted-foreground" aria-hidden />
        </div>
      )}
      <div>
        <p className="text-sm font-medium">{title}</p>
        {description && <p className="mx-auto mt-1 max-w-sm text-sm text-muted-foreground">{description}</p>}
      </div>
      {action}
    </div>
  );
}

// --------------------------------------------------------------------- table
const NARROW_TABLE = '(max-width: 1023px)';

function useNarrowTable() {
  const [narrow, setNarrow] = React.useState(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
    return window.matchMedia(NARROW_TABLE).matches;
  });

  React.useEffect(() => {
    if (typeof window.matchMedia !== 'function') return undefined;
    const query = window.matchMedia(NARROW_TABLE);
    const apply = () => setNarrow(query.matches);
    apply();
    query.addEventListener('change', apply);
    return () => query.removeEventListener('change', apply);
  }, []);

  return narrow;
}

function cellValue(column, row) {
  return column.render ? column.render(row) : row[column.key];
}

export function DataTable({ columns, rows, keyField = 'id', onRowClick, emptyState }) {
  const narrow = useNarrowTable();
  if (!rows?.length) return emptyState || null;

  if (narrow) {
    // The first labelled column is the row's name (a campaign, a number, a
    // person): on a card it is the title, not one more labelled line.
    const title = columns.find((column) => column.header);
    const lead = columns.filter((column) => !column.header && column.align !== 'right');
    const body = columns.filter((column) => column.header && column !== title);
    const trail = columns.filter((column) => !column.header && column.align === 'right');

    return (
      <ul className="divide-y divide-border">
        {rows.map((row) => (
          <li key={row[keyField]}>
            <div
              className={cn('space-y-2.5 px-4 py-3.5', onRowClick && 'cursor-pointer active:bg-accent/60')}
              onClick={onRowClick ? () => onRowClick(row) : undefined}
            >
              {lead.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {lead.map((column) => (
                    <div key={column.key} className="min-w-0 max-w-full">
                      {cellValue(column, row)}
                    </div>
                  ))}
                </div>
              )}
              {title && <div className="min-w-0 break-words text-sm">{cellValue(title, row)}</div>}
              {body.map((column) => (
                <div key={column.key} className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
                  <span className="text-xs text-muted-foreground">{column.header}</span>
                  <div className="min-w-0 max-w-full break-words text-right text-sm">{cellValue(column, row)}</div>
                </div>
              ))}
              {trail.length > 0 && (
                <div className="flex flex-wrap justify-end gap-2" onClick={(event) => event.stopPropagation()}>
                  {trail.map((column) => (
                    <div key={column.key}>{cellValue(column, row)}</div>
                  ))}
                </div>
              )}
            </div>
          </li>
        ))}
      </ul>
    );
  }

  return (
    <div className="max-w-full overflow-x-auto">
      <table className="w-full min-w-[36rem] text-left text-sm">
        <thead>
          <tr className="border-b border-border bg-muted/40">
            {columns.map((column) => (
              <th
                key={column.key}
                scope="col"
                className={cn(
                  'h-9 whitespace-nowrap px-3 text-xs font-medium text-muted-foreground first:pl-5 last:pr-5',
                  column.align === 'right' && 'text-right',
                  column.className,
                )}
              >
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {rows.map((row) => (
            <tr
              key={row[keyField]}
              onClick={onRowClick ? () => onRowClick(row) : undefined}
              className={cn('transition-colors hover:bg-muted/40', onRowClick && 'cursor-pointer')}
            >
              {columns.map((column) => (
                <td
                  key={column.key}
                  className={cn(
                    'px-3 py-2.5 align-middle first:pl-5 last:pr-5',
                    column.align === 'right' && 'text-right',
                    column.cellClassName,
                  )}
                >
                  {cellValue(column, row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Pagination({ total, limit, offset, onNext, onPrevious }) {
  if (!total) return null;

  const from = offset + 1;
  const to = Math.min(offset + limit, total);
  const hasPrevious = offset > 0;
  const hasNext = to < total;

  if (!hasPrevious && !hasNext) {
    return (
      <div className="border-t border-border px-4 py-2.5 text-xs text-muted-foreground sm:px-5">
        {total.toLocaleString()} {total === 1 ? 'result' : 'results'}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3 border-t border-border px-4 py-2.5 sm:flex-row sm:items-center sm:justify-between sm:px-5">
      <p className="text-xs tabular-nums text-muted-foreground">
        {from.toLocaleString()}–{to.toLocaleString()} of {total.toLocaleString()}
      </p>
      <div className="flex gap-2">
        <Button variant="outline" size="sm" onClick={onPrevious} disabled={!hasPrevious}>
          <ChevronLeft aria-hidden /> Previous
        </Button>
        <Button variant="outline" size="sm" onClick={onNext} disabled={!hasNext}>
          Next <ChevronRight aria-hidden />
        </Button>
      </div>
    </div>
  );
}

// -------------------------------------------------------------------- layers
const FOCUSABLE =
  'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';

/**
 * Keeps keyboard focus inside a layer while it is open and returns it to
 * whatever opened the layer when it closes.
 */
function useFocusTrap(ref, active) {
  React.useEffect(() => {
    if (!active || !ref.current) return undefined;
    const container = ref.current;
    const opener = document.activeElement;

    const first = container.querySelector('[data-autofocus]') || container.querySelector(FOCUSABLE);
    (first || container).focus({ preventScroll: true });

    const onKeyDown = (event) => {
      if (event.key !== 'Tab') return;
      const items = [...container.querySelectorAll(FOCUSABLE)].filter((node) => node.offsetParent !== null);
      if (!items.length) return;
      const head = items[0];
      const tail = items[items.length - 1];
      if (event.shiftKey && document.activeElement === head) {
        event.preventDefault();
        tail.focus();
      } else if (!event.shiftKey && document.activeElement === tail) {
        event.preventDefault();
        head.focus();
      }
    };
    container.addEventListener('keydown', onKeyDown);
    return () => {
      container.removeEventListener('keydown', onKeyDown);
      if (opener && typeof opener.focus === 'function') opener.focus({ preventScroll: true });
    };
  }, [ref, active]);
}

/** Escape closes, and the page behind does not scroll under the layer. */
function useModalBehaviour(open, onClose) {
  React.useEffect(() => {
    if (!open) return undefined;
    const onKeyDown = (event) => {
      if (event.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKeyDown);
    const { overflow } = document.body.style;
    document.body.style.overflow = 'hidden';
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      document.body.style.overflow = overflow;
    };
  }, [open, onClose]);
}

export function Dialog({ open, onClose, title, description, children, footer, size = 'md' }) {
  const panelRef = React.useRef(null);
  useModalBehaviour(open, onClose);
  useFocusTrap(panelRef, open);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center p-0 sm:items-center sm:p-4">
      <div className="absolute inset-0 animate-fade-in bg-black/50 backdrop-blur-[2px]" onClick={onClose} aria-hidden />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        className={cn(
          'relative z-10 flex max-h-[92vh] w-full animate-pop-in flex-col overflow-hidden rounded-t-xl border border-border bg-popover text-popover-foreground shadow-popover outline-none sm:rounded-xl',
          size === 'lg' ? 'sm:max-w-3xl' : 'sm:max-w-lg',
        )}
      >
        <div className="flex items-start justify-between gap-4 px-5 pb-3 pt-4">
          <div className="min-w-0">
            <h2 className="text-base font-semibold tracking-tight">{title}</h2>
            {description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="-mr-1.5 -mt-0.5 rounded-md p-1.5 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
          >
            <X className="h-4 w-4" aria-hidden />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto px-5 pb-5">{children}</div>
        {footer && (
          <div className="flex flex-wrap justify-end gap-2 border-t border-border bg-muted/30 px-5 py-3 [&>*]:min-w-0">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}

/**
 * A menu anchored to a trigger.
 *
 * `trigger` is rendered as given and receives the toggle props; items close
 * the menu when chosen. Outside clicks and Escape close it too.
 */
export function Menu({ trigger, align = 'start', side = 'bottom', className, children }) {
  const [open, setOpen] = React.useState(false);
  const rootRef = React.useRef(null);
  const menuId = React.useId();

  React.useEffect(() => {
    if (!open) return undefined;
    const onPointer = (event) => {
      if (!rootRef.current?.contains(event.target)) setOpen(false);
    };
    const onKey = (event) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onPointer);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onPointer);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  return (
    <div ref={rootRef} className="relative">
      {trigger({
        'aria-haspopup': 'menu',
        'aria-expanded': open,
        'aria-controls': open ? menuId : undefined,
        onClick: () => setOpen((value) => !value),
      })}
      {open && (
        <div
          id={menuId}
          role="menu"
          className={cn(
            'absolute z-50 min-w-[14rem] animate-pop-in rounded-lg border border-border bg-popover p-1 text-popover-foreground shadow-popover',
            side === 'top' ? 'bottom-full mb-1.5' : 'top-full mt-1.5',
            align === 'end' ? 'right-0' : 'left-0',
            className,
          )}
          onClick={(event) => {
            if (event.target.closest('[role="menuitem"],[role="menuitemradio"]')) setOpen(false);
          }}
        >
          {children}
        </div>
      )}
    </div>
  );
}

export function MenuItem({ as: Component = 'button', icon: Icon, className, children, ...props }) {
  return (
    <Component
      role="menuitem"
      {...(Component === 'button' ? { type: 'button' } : {})}
      className={cn(
        'flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm text-foreground transition-colors hover:bg-accent focus-visible:bg-accent focus-visible:outline-none',
        className,
      )}
      {...props}
    >
      {Icon && <Icon className="h-4 w-4 text-muted-foreground" aria-hidden />}
      {children}
    </Component>
  );
}

export function MenuLabel({ children }) {
  return <div className="px-2 pb-1 pt-1.5 text-xs font-medium text-muted-foreground">{children}</div>;
}

export function MenuSeparator() {
  return <div className="-mx-1 my-1 h-px bg-border" role="separator" />;
}

// ------------------------------------------------------------------ metrics
/**
 * A single figure.
 *
 * `value` of `null` renders an em dash rather than a zero: "we have not
 * measured this" and "this is zero" are different statements.
 */
export function Stat({ label, value, hint, tone = 'neutral', icon: Icon }) {
  const isUnknown = value === null || value === undefined;

  return (
    <Card className="relative p-4">
      {Icon && <Icon className="absolute right-4 top-4 h-4 w-4 text-muted-foreground/70" aria-hidden />}
      <p className={cn('text-xs font-medium text-muted-foreground', Icon && 'pr-6')}>{label}</p>
      <p
        className={cn(
          'mt-2 break-words text-2xl font-semibold tabular-nums tracking-tight',
          isUnknown && 'text-muted-foreground',
          tone === 'positive' && 'text-success',
          tone === 'critical' && 'text-destructive',
        )}
      >
        {isUnknown ? '—' : value}
      </p>
      {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
    </Card>
  );
}
