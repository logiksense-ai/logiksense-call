import React from 'react';
import { useNavigate } from 'react-router-dom';
import { CornerDownLeft, Monitor, Moon, Search, Sun } from 'lucide-react';
import { useTheme } from '../../context/ThemeContext';
import { cn } from '../../lib/utils';
import { Kbd } from '../ui';

/**
 * Jump anywhere: ⌘K / Ctrl+K.
 *
 * Lists the places this person may open (the same filtered navigation as the
 * sidebar) plus a few app-wide actions. Typing narrows by label and keywords;
 * arrows move, Enter opens.
 */

const THEME_ACTIONS = [
  { id: 'theme:light', label: 'Use light theme', icon: Sun, preference: 'light', keywords: 'appearance' },
  { id: 'theme:dark', label: 'Use dark theme', icon: Moon, preference: 'dark', keywords: 'appearance' },
  { id: 'theme:system', label: 'Match system theme', icon: Monitor, preference: 'system', keywords: 'appearance auto' },
];

function matches(entry, query) {
  if (!query) return true;
  const haystack = `${entry.label} ${entry.group} ${entry.keywords || ''}`.toLowerCase();
  return query
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every((term) => haystack.includes(term));
}

export function useCommandPaletteShortcut(onOpen) {
  React.useEffect(() => {
    const onKeyDown = (event) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        onOpen();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [onOpen]);
}

export default function CommandPalette({ open, onClose, sections }) {
  const navigate = useNavigate();
  const { setPreference } = useTheme();
  const [query, setQuery] = React.useState('');
  const [active, setActive] = React.useState(0);
  const listRef = React.useRef(null);

  const entries = React.useMemo(() => {
    const places = sections.flatMap((section) =>
      section.items.map((item) => ({
        id: item.to,
        label: item.label,
        icon: item.icon,
        group: section.label,
        keywords: item.keywords,
        run: () => navigate(item.to),
      })),
    );
    const actions = THEME_ACTIONS.map((action) => ({
      ...action,
      group: 'Preferences',
      run: () => setPreference(action.preference),
    }));
    return [...places, ...actions].filter((entry) => matches(entry, query));
  }, [sections, query, navigate, setPreference]);

  React.useEffect(() => {
    if (!open) {
      setQuery('');
      setActive(0);
    }
  }, [open]);

  React.useEffect(() => setActive(0), [query]);

  React.useEffect(() => {
    if (!open) return undefined;
    const { overflow } = document.body.style;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = overflow;
    };
  }, [open]);

  React.useEffect(() => {
    listRef.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [active]);

  if (!open) return null;

  const choose = (entry) => {
    if (!entry) return;
    onClose();
    entry.run();
  };

  const onKeyDown = (event) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setActive((index) => Math.min(index + 1, entries.length - 1));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActive((index) => Math.max(index - 1, 0));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      choose(entries[active]);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      onClose();
    }
  };

  let lastGroup = null;

  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center px-4 pt-[12vh]">
      <div className="absolute inset-0 animate-fade-in bg-black/50 backdrop-blur-[2px]" onClick={onClose} aria-hidden />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Go to"
        className="relative z-10 w-full max-w-xl animate-pop-in overflow-hidden rounded-xl border border-border bg-popover text-popover-foreground shadow-popover"
      >
        <div className="flex items-center gap-2 border-b border-border px-3.5">
          <Search className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
          <input
            autoFocus
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Search pages and actions…"
            aria-label="Search pages and actions"
            role="combobox"
            aria-expanded="true"
            aria-controls="command-palette-list"
            aria-activedescendant={entries[active] ? `command-${entries[active].id}` : undefined}
            className="h-12 w-full bg-transparent text-sm outline-none placeholder:text-muted-foreground"
          />
          <Kbd>Esc</Kbd>
        </div>

        <ul id="command-palette-list" ref={listRef} role="listbox" className="max-h-[50vh] overflow-y-auto p-1.5">
          {entries.length === 0 && (
            <li className="px-3 py-8 text-center text-sm text-muted-foreground">Nothing matches “{query}”.</li>
          )}
          {entries.map((entry, index) => {
            const heading = entry.group !== lastGroup ? entry.group : null;
            lastGroup = entry.group;
            const Icon = entry.icon;
            return (
              <React.Fragment key={entry.id}>
                {heading && (
                  <li role="presentation" className="px-2 pb-1 pt-2 text-2xs font-medium text-muted-foreground">
                    {heading}
                  </li>
                )}
                <li
                  id={`command-${entry.id}`}
                  role="option"
                  aria-selected={index === active}
                  data-index={index}
                  onMouseMove={() => setActive(index)}
                  onClick={() => choose(entry)}
                  className={cn(
                    'flex cursor-pointer items-center gap-2.5 rounded-md px-2 py-2 text-sm',
                    index === active ? 'bg-accent text-accent-foreground' : 'text-foreground',
                  )}
                >
                  {Icon && <Icon className="h-4 w-4 text-muted-foreground" aria-hidden />}
                  <span className="flex-1 truncate">{entry.label}</span>
                  {index === active && <CornerDownLeft className="h-3.5 w-3.5 text-muted-foreground" aria-hidden />}
                </li>
              </React.Fragment>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
