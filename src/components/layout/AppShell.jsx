import React, { useCallback, useState } from 'react';
import { Link, NavLink, useLocation } from 'react-router-dom';
import { Check, ChevronRight, ChevronsUpDown, LogOut, Menu as MenuIcon, Monitor, Moon, Search, Sun, X } from 'lucide-react';
import { useAuth } from '../../auth/AuthProvider';
import { useTheme } from '../../context/ThemeContext';
import { BRAND } from '../../lib/brand';
import { cn } from '../../lib/utils';
import { ROLE_LABELS, initials, labelFor } from '../../lib/format';
import { Avatar, Button, Kbd, Logo, Menu, MenuItem, MenuLabel, MenuSeparator } from '../ui';
import CommandPalette, { useCommandPaletteShortcut } from './CommandPalette';
import { billing as billingApi } from '../../api/endpoints';
import { useQuery } from '../../hooks/useApi';
import { isModuleEnabled } from '../../lib/productSurface';
import StandingNotice from '../billing/StandingNotice';
import { itemForPath, visibleSections } from './navigation';

/**
 * Application frame: sidebar, top bar, content.
 *
 * Navigation is a list of real routes (see ./navigation), filtered by role and
 * enabled module: an agent is not shown a link that would return 403.
 */

const THEME_OPTIONS = [
  { value: 'light', label: 'Light', icon: Sun },
  { value: 'dark', label: 'Dark', icon: Moon },
  { value: 'system', label: 'System', icon: Monitor },
];

export default function AppShell({ children }) {
  const { hasRole } = useAuth();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const location = useLocation();

  // Close the drawer when navigating, or it stays over the page just arrived at.
  React.useEffect(() => setMobileNavOpen(false), [location.pathname]);

  const openPalette = useCallback(() => setPaletteOpen(true), []);
  const closePalette = useCallback(() => setPaletteOpen(false), []);
  useCommandPaletteShortcut(openPalette);

  const sections = React.useMemo(() => visibleSections(hasRole), [hasRole]);
  const current = itemForPath(sections, location.pathname);
  const isDetail = Boolean(current && current.to !== location.pathname);

  return (
    <div className="flex min-h-screen min-w-0 bg-surface text-foreground">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[70] focus:rounded-md focus:bg-popover focus:px-3 focus:py-2 focus:text-sm focus:shadow-popover"
      >
        Skip to content
      </a>

      <Sidebar sections={sections} open={mobileNavOpen} onClose={() => setMobileNavOpen(false)} />

      <div className="flex min-w-0 flex-1 flex-col lg:py-2 lg:pr-2">
        <div className="flex min-h-screen min-w-0 flex-1 flex-col bg-background lg:min-h-0 lg:rounded-xl lg:border lg:border-border lg:shadow-xs">
          <header className="sticky top-0 z-30 flex h-12 shrink-0 items-center gap-2 border-b border-border bg-background/85 px-3 backdrop-blur supports-[backdrop-filter]:bg-background/70 sm:px-4 lg:rounded-t-xl lg:px-6">
            <Button
              variant="ghost"
              size="sm"
              className="-ml-1 h-8 w-8 px-0 lg:hidden"
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open navigation"
            >
              <MenuIcon aria-hidden />
            </Button>

            <nav aria-label="Breadcrumb" className="min-w-0 flex-1">
              <ol className="flex min-w-0 items-center gap-1.5 text-sm">
                {current ? (
                  <>
                    <li className="flex min-w-0 items-center gap-1.5">
                      {current.icon && <current.icon className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />}
                      {isDetail ? (
                        <Link to={current.to} className="truncate text-muted-foreground hover:text-foreground">
                          {current.label}
                        </Link>
                      ) : (
                        <span className="truncate font-medium" aria-current="page">
                          {current.label}
                        </span>
                      )}
                    </li>
                    {isDetail && (
                      <li className="flex items-center gap-1.5 font-medium" aria-current="page">
                        <ChevronRight className="h-3.5 w-3.5 text-muted-foreground/60" aria-hidden />
                        Details
                      </li>
                    )}
                  </>
                ) : (
                  <li className="font-medium">{BRAND.name}</li>
                )}
              </ol>
            </nav>

            <button
              type="button"
              onClick={openPalette}
              className="flex h-8 items-center gap-2 rounded-md border border-input bg-card px-2.5 text-sm text-muted-foreground shadow-xs transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 sm:w-56"
              aria-label="Search pages and actions"
            >
              <Search className="h-3.5 w-3.5 shrink-0" aria-hidden />
              <span className="hidden flex-1 text-left sm:inline">Search…</span>
              <Kbd className="hidden sm:inline-flex">⌘K</Kbd>
            </button>
          </header>

          <main id="main" className="min-w-0 flex-1 overflow-x-clip px-3 py-5 sm:px-5 sm:py-6 lg:px-8 lg:py-7">
            <div className="mx-auto w-full max-w-6xl space-y-5">
              {isModuleEnabled('billing') && location.pathname !== '/billing' && <BillingStanding />}
              {children}
            </div>
          </main>
        </div>
      </div>

      <CommandPalette open={paletteOpen} onClose={closePalette} sections={sections} />
    </div>
  );
}

/**
 * Says on every screen when calling is paused or about to be, because the
 * people it stops are usually not on the billing page.
 */
function BillingStanding() {
  const { hasRole } = useAuth();
  const account = useQuery(({ signal }) => billingApi.account({ signal }));
  return (
    <StandingNotice
      account={account.data}
      isAdmin={hasRole('admin')}
      size="sm"
      action={
        <Button as={Link} to="/billing" variant="outline" size="sm">
          Billing
        </Button>
      }
    />
  );
}

function Sidebar({ sections, open, onClose }) {
  const { user } = useAuth();

  return (
    <>
      {open && (
        <div className="fixed inset-0 z-40 animate-fade-in bg-black/50 lg:hidden" onClick={onClose} aria-hidden />
      )}
      <aside
        className={cn(
          // Phone: an overlay drawer, slid in and out.
          'fixed inset-y-0 left-0 z-50 flex w-64 shrink-0 flex-col border-r border-border bg-surface transition-transform duration-200',
          open ? 'translate-x-0' : '-translate-x-full',
          // Desktop: pinned to the viewport while the page scrolls past it.
          // `self-start` keeps it one viewport tall inside the flex row, so
          // `sticky top-0` has somewhere to hold it.
          'lg:sticky lg:top-0 lg:h-screen lg:w-60 lg:self-start lg:translate-x-0 lg:border-r-0',
        )}
        aria-label="Primary"
      >
        <div className="flex h-14 items-center justify-between gap-2 px-3">
          <Link
            to="/"
            className="flex min-w-0 items-center gap-2.5 rounded-md px-1.5 py-1 transition-colors hover:bg-accent"
          >
            <Logo />
            <div className="min-w-0 leading-tight">
              <p className="truncate text-sm font-semibold tracking-tight">{BRAND.name}</p>
              {user?.organisation_name && (
                <p className="truncate text-2xs text-muted-foreground">{user.organisation_name}</p>
              )}
            </div>
          </Link>
          <Button
            variant="ghost"
            size="sm"
            className="h-8 w-8 px-0 lg:hidden"
            onClick={onClose}
            aria-label="Close navigation"
          >
            <X aria-hidden />
          </Button>
        </div>

        <nav className="flex-1 space-y-5 overflow-y-auto px-3 pb-4 pt-2" aria-label="Main">
          {sections.map((section) => (
            <div key={section.label}>
              <p className="px-2 pb-1 text-2xs font-medium text-muted-foreground/80">{section.label}</p>
              <ul className="space-y-px">
                {section.items.map((item) => (
                  <li key={item.to}>
                    <NavLink
                      to={item.to}
                      end={item.end}
                      className={({ isActive }) =>
                        cn(
                          'group flex h-8 items-center gap-2.5 rounded-md px-2 text-sm transition-colors',
                          isActive
                            ? 'bg-card font-medium text-foreground shadow-xs ring-1 ring-border'
                            : 'text-muted-foreground hover:bg-accent hover:text-foreground',
                        )
                      }
                    >
                      {({ isActive }) => (
                        <>
                          <item.icon
                            className={cn('h-4 w-4 shrink-0', isActive ? 'text-brand' : 'text-muted-foreground group-hover:text-foreground')}
                            aria-hidden
                          />
                          <span className="truncate">{item.label}</span>
                        </>
                      )}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>

        <div className="border-t border-border p-2">
          <UserMenu />
        </div>
      </aside>
    </>
  );
}

function UserMenu() {
  const { user, logout } = useAuth();
  const { preference, setPreference } = useTheme();
  const name = user?.full_name || user?.email;

  return (
    <Menu
      side="top"
      className="w-[calc(15rem-1rem)]"
      trigger={(props) => (
        <button
          type="button"
          {...props}
          aria-label="Account menu"
          className="flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
        >
          <Avatar label={initials(name)} />
          <div className="min-w-0 flex-1 leading-tight">
            <p className="truncate text-sm font-medium">{name}</p>
            <p className="truncate text-2xs text-muted-foreground">{labelFor(ROLE_LABELS, user?.role)}</p>
          </div>
          <ChevronsUpDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden />
        </button>
      )}
    >
      <div className="px-2 py-1.5">
        <p className="truncate text-sm font-medium">{name}</p>
        {user?.full_name && <p className="truncate text-xs text-muted-foreground">{user.email}</p>}
      </div>
      <MenuSeparator />
      <MenuLabel>Theme</MenuLabel>
      {THEME_OPTIONS.map((option) => (
        <MenuItem
          key={option.value}
          icon={option.icon}
          role="menuitemradio"
          aria-checked={preference === option.value}
          onClick={() => setPreference(option.value)}
        >
          <span className="flex-1">{option.label}</span>
          {preference === option.value && <Check className="h-3.5 w-3.5 text-foreground" aria-hidden />}
        </MenuItem>
      ))}
      <MenuSeparator />
      <MenuItem icon={LogOut} onClick={logout}>
        Sign out
      </MenuItem>
    </Menu>
  );
}
