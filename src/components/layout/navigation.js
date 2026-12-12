import {
  BarChart3,
  CreditCard,
  Hash,
  Inbox,
  KeyRound,
  LayoutDashboard,
  Megaphone,
  PhoneOutgoing,
  Radio,
  Settings,
  ShieldBan,
  Users,
  UsersRound,
  Workflow,
  Zap,
} from 'lucide-react';
import { isModuleEnabled, placeCallLabel } from '../../lib/productSurface';

/**
 * The application's places, in one list.
 *
 * The sidebar, the breadcrumb and the command palette all read from here, so
 * a screen is added, renamed or gated by role or module in exactly one place.
 * `keywords` widen what the command palette matches on.
 */
const NAV_SECTIONS = [
  {
    label: 'Build',
    items: [
      { to: '/', label: 'Overview', icon: LayoutDashboard, end: true, keywords: 'dashboard home stats' },
      { to: '/assistants', label: 'Assistants', icon: Workflow, keywords: 'agents bots system prompts scripts structured outputs' },
      { to: '/campaigns', label: 'Campaigns', icon: Megaphone, keywords: 'outbound batch dialler' },
      { to: '/numbers', label: 'Phone numbers', icon: Hash, keywords: 'caller id did trunk carrier telephony' },
      { to: '/dialer', label: placeCallLabel(), icon: PhoneOutgoing, keywords: 'call dial phone test' },
    ],
  },
  {
    label: 'Observe',
    items: [
      { to: '/calls', label: 'Call logs', icon: BarChart3, keywords: 'history recordings transcripts' },
      { to: '/supervision', label: 'Live calls', icon: Radio, role: 'supervisor', module: 'supervision', keywords: 'monitor listen whisper' },
      { to: '/inbox', label: 'Shared inbox', icon: Inbox, module: 'inbox', keywords: 'messages chatwoot' },
    ],
  },
  {
    label: 'Audience',
    items: [
      { to: '/contacts', label: 'Contacts', icon: Users, keywords: 'leads customers import crm' },
      { to: '/suppressions', label: 'Do-not-call list', icon: ShieldBan, keywords: 'dnc suppression block' },
    ],
  },
  {
    label: 'Manage',
    items: [
      { to: '/automations', label: 'Automations', icon: Zap, role: 'supervisor', module: 'automations', keywords: 'rules triggers workflows' },
      { to: '/members', label: 'Members', icon: UsersRound, role: 'admin', module: 'team', keywords: 'team users invite roles' },
      { to: '/api-keys', label: 'API keys', icon: KeyRound, module: 'api_keys', keywords: 'developers tokens' },
      { to: '/billing', label: 'Billing', icon: CreditCard, module: 'billing', keywords: 'credits invoices balance' },
      { to: '/settings', label: 'Org settings', icon: Settings, keywords: 'settings organisation integrations engines webhooks voice' },
    ],
  },
];

/** The sections this person may see: modules enabled, roles held. */
export function visibleSections(hasRole) {
  return NAV_SECTIONS.map((section) => ({
    ...section,
    items: section.items.filter(
      (item) => (!item.module || isModuleEnabled(item.module)) && (!item.role || hasRole(item.role)),
    ),
  })).filter((section) => section.items.length > 0);
}

/**
 * The navigation item a path belongs to: an exact match, else the deepest
 * item whose path prefixes it (so /calls/42 belongs to Call logs).
 */
export function itemForPath(sections, pathname) {
  const items = sections.flatMap((section) => section.items);
  return (
    items.find((item) => item.to === pathname) ||
    items
      .filter((item) => item.to !== '/' && pathname.startsWith(`${item.to}/`))
      .sort((a, b) => b.to.length - a.to.length)[0] ||
    null
  );
}
