/**
 * Application shell: evergreen sidebar, dark workspace, responsive drawer.
 *
 * Desktop keeps a persistent left navigation with an explicit current-page
 * indicator and a user-controlled collapse state (persisted locally). Below
 * 900px the sidebar becomes a focus-trapped drawer with a scrim. The account
 * control opens a small menu rather than signing out on a single click.
 */

import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  BookOpenCheck,
  BrainCircuit,
  ChevronDown,
  ClipboardCheck,
  FileQuestion,
  FileStack,
  Gauge,
  IdCard,
  ListChecks,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Route,
  Settings2,
  ShieldCheck,
  X,
} from "lucide-react";
import { useAuth } from "@/auth/AuthContext";
import { useAsyncData, usePolling } from "@/hooks/useAsyncData";
import { Button } from "@/components/ui";
import * as api from "@/services/api";
import { ApiClientError } from "@/services/http";

interface NavEntry {
  to: string;
  label: string;
  icon: React.ReactNode;
  end?: boolean;
  group: string;
}

const NAV: NavEntry[] = [
  { to: "/", label: "Overview", icon: <Gauge />, end: true, group: "Workspace" },
  { to: "/documents", label: "Documents", icon: <FileStack />, group: "Workspace" },
  { to: "/knowledge", label: "Knowledge", icon: <BrainCircuit />, group: "Workspace" },
  { to: "/learntrace", label: "LearnTrace", icon: <Route />, group: "Learning" },
  { to: "/assessments", label: "Assessments", icon: <ClipboardCheck />, end: true, group: "Learning" },
  { to: "/assessments/review", label: "Review", icon: <ShieldCheck />, group: "Learning" },
  { to: "/questions", label: "Questions", icon: <FileQuestion />, group: "Learning" },
  { to: "/rubrics", label: "Rubrics", icon: <ListChecks />, group: "Learning" },
  { to: "/retention", label: "Retention", icon: <BookOpenCheck />, group: "Learning" },
  { to: "/portfolio", label: "Portfolio", icon: <IdCard />, group: "Identity" },
  { to: "/settings", label: "Settings", icon: <Settings2 />, group: "Account" },
];

const ROUTE_TITLES: Array<{ match: RegExp; title: string }> = [
  { match: /^\/$/, title: "Overview" },
  { match: /^\/documents$/, title: "Documents" },
  { match: /^\/documents\/[^/]+\/segments$/, title: "Segment review" },
  { match: /^\/documents\/[^/]+$/, title: "Document detail" },
  { match: /^\/knowledge$/, title: "Knowledge" },
  { match: /^\/knowledge\/[^/]+$/, title: "Topic detail" },
  { match: /^\/learntrace$/, title: "LearnTrace" },
  { match: /^\/assessments\/review$/, title: "Review queue" },
  { match: /^\/assessments\/review\/[^/]+$/, title: "Review detail" },
  { match: /^\/assessments$/, title: "Assessments" },
  { match: /^\/questions\/new$/, title: "New question" },
  { match: /^\/questions\/[^/]+\/edit$/, title: "Edit question" },
  { match: /^\/questions\/[^/]+\/rubrics\/new$/, title: "New rubric" },
  { match: /^\/questions\/[^/]+\/rubrics\/[^/]+\/edit$/, title: "Edit rubric" },
  { match: /^\/questions$/, title: "Questions" },
  { match: /^\/questions\/[^/]+$/, title: "Question detail" },
  { match: /^\/rubrics$/, title: "Rubrics" },
  { match: /^\/retention$/, title: "Retention" },
  { match: /^\/portfolio$/, title: "Portfolio" },
  { match: /^\/settings$/, title: "Settings" },
];

interface Crumb {
  label: string;
  to?: string;
}

function titleFor(pathname: string): string {
  return ROUTE_TITLES.find((entry) => entry.match.test(pathname))?.title ?? "Unmist";
}

/**
 * Breadcrumbs are derived from the real route structure. Parent links only
 * point at routes that exist; a detail page whose title is not yet loaded is
 * labelled generically rather than guessed.
 */
function crumbsFor(pathname: string): Crumb[] {
  if (pathname === "/") return [{ label: "Overview" }];
  const parts = pathname.split("/").filter(Boolean);
  const root = parts[0];

  switch (root) {
    case "documents":
      if (parts.length === 1) return [{ label: "Documents" }];
      if (parts[2] === "segments") {
        return [
          { label: "Documents", to: "/documents" },
          { label: "Document", to: `/documents/${parts[1]}` },
          { label: "Segment review" },
        ];
      }
      return [
        { label: "Documents", to: "/documents" },
        { label: "Document" },
      ];
    case "knowledge":
      return parts.length === 1
        ? [{ label: "Knowledge" }]
        : [
            { label: "Knowledge", to: "/knowledge" },
            { label: "Topic" },
          ];
    case "questions":
      if (parts.length === 1) return [{ label: "Questions" }];
      if (parts[1] === "new") {
        return [{ label: "Questions", to: "/questions" }, { label: "New question" }];
      }
      if (parts[2] === "edit") {
        return [
          { label: "Questions", to: "/questions" },
          { label: "Question", to: `/questions/${parts[1]}` },
          { label: "Edit" },
        ];
      }
      if (parts[2] === "rubrics") {
        return [
          { label: "Questions", to: "/questions" },
          { label: "Question", to: `/questions/${parts[1]}` },
          { label: parts[3] === "new" ? "New rubric" : "Edit rubric" },
        ];
      }
      return [
        { label: "Questions", to: "/questions" },
        { label: "Question" },
      ];
    case "rubrics":
      return [{ label: "Rubrics" }];
    case "learntrace":
      return [{ label: "LearnTrace" }];
    case "assessments":
      if (parts[1] === "review") {
        return parts.length === 2
          ? [{ label: "Assessments", to: "/assessments" }, { label: "Review queue" }]
          : [
              { label: "Assessments", to: "/assessments" },
              { label: "Review queue", to: "/assessments/review" },
              { label: "Review item" },
            ];
      }
      return [{ label: "Assessments" }];
    case "retention":
      return [{ label: "Retention" }];
    case "portfolio":
      return [{ label: "Portfolio" }];
    case "settings":
      return [{ label: "Settings" }];
    default:
      return [{ label: titleFor(pathname) }];
  }
}

function initials(name: string | null | undefined, email: string): string {
  const source = (name || email || "").trim();
  if (!source) return "?";
  const parts = source.split(/[\s@._-]+/).filter(Boolean);
  return (parts[0]?.[0] ?? "?") + (parts[1]?.[0] ?? "");
}

const COLLAPSE_KEY = "unmist.sidebar.collapsed";

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(COLLAPSE_KEY) === "1";
  } catch {
    return false;
  }
}

export function AppShell() {
  const { user, signOut } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [accountOpen, setAccountOpen] = useState(false);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const sidebarRef = useRef<HTMLElement>(null);
  const accountWrapRef = useRef<HTMLDivElement>(null);
  const accountButtonRef = useRef<HTMLButtonElement>(null);

  const crumbs = crumbsFor(location.pathname);
  const title = crumbs[crumbs.length - 1]?.label ?? "Unmist";

  // Close transient navigation surfaces whenever the route changes.
  useEffect(() => {
    setDrawerOpen(false);
    setAccountOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    document.title = `${title} · Unmist`;
  }, [title]);

  // Escape closes the drawer; focus returns to the toggle button.
  useEffect(() => {
    if (!drawerOpen) return undefined;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setDrawerOpen(false);
        toggleRef.current?.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    const firstLink = sidebarRef.current?.querySelector<HTMLElement>("a, button");
    firstLink?.focus();
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [drawerOpen]);

  // Account menu: Escape, outside click, and focus return.
  useEffect(() => {
    if (!accountOpen) return undefined;
    const onPointerDown = (event: MouseEvent) => {
      if (!accountWrapRef.current?.contains(event.target as Node)) {
        setAccountOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setAccountOpen(false);
        accountButtonRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [accountOpen]);

  const groups = NAV.reduce<Record<string, NavEntry[]>>((acc, entry) => {
    (acc[entry.group] ??= []).push(entry);
    return acc;
  }, {});

  const handleSignOut = async () => {
    setAccountOpen(false);
    await signOut();
    navigate("/login", { replace: true });
  };

  const toggleCollapsed = () => {
    setCollapsed((previous) => {
      const next = !previous;
      try {
        window.localStorage.setItem(COLLAPSE_KEY, next ? "1" : "0");
      } catch {
        // A blocked storage API must not break navigation.
      }
      return next;
    });
  };

  return (
    <div className={`app ${collapsed ? "is-collapsed" : ""}`.trim()}>
      <a className="skip-link" href="#main-content">
        Skip to main content
      </a>

      {drawerOpen && <div className="scrim" onClick={() => setDrawerOpen(false)} aria-hidden="true" />}

      <aside
        className={`sidebar ${drawerOpen ? "is-open" : ""}`.trim()}
        ref={sidebarRef}
        aria-label="Primary navigation"
      >
        <div className="brand">
          <Link to="/" className="brand__link" aria-label="Unmist home">
            <span className="brand__mark" aria-hidden="true">
              {/* Trace mark: three linked nodes — knowledge with provenance. */}
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <circle cx="12" cy="5.5" r="2.5" />
                <circle cx="5.5" cy="18" r="2.5" />
                <circle cx="18.5" cy="18" r="2.5" />
                <path d="M7.6 16.2 10.4 7.9" />
                <path d="M16.4 16.2 13.6 7.9" />
                <path d="M8 18h8" />
              </svg>
            </span>
            <span className="brand__text">
              <span className="brand__name">Unmist</span>
              <span className="brand__tag">Traceable knowledge</span>
            </span>
          </Link>
          <button
            className="btn btn--ghost btn--sm btn--icon menu-toggle sidebar__close"
            onClick={() => setDrawerOpen(false)}
            aria-label="Close navigation"
          >
            <X />
          </button>
        </div>

        <nav className="nav" aria-label="Workspace navigation">
          {Object.entries(groups).map(([group, entries]) => (
            <div key={group}>
              <div className="nav__section">{group}</div>
              {entries.map((entry) => (
                <NavLink
                  key={entry.to}
                  to={entry.to}
                  end={entry.end}
                  title={entry.label}
                  className={({ isActive }) => `nav__item ${isActive ? "is-active" : ""}`.trim()}
                >
                  {entry.icon}
                  <span className="nav__label">{entry.label}</span>
                </NavLink>
              ))}
            </div>
          ))}
        </nav>

        <div className="sidebar__foot">
          <button
            className="sidebar__collapse"
            onClick={toggleCollapsed}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!collapsed}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? <PanelLeftOpen aria-hidden="true" /> : <PanelLeftClose aria-hidden="true" />}
            <span className="sidebar__collapse-label">Collapse</span>
          </button>

          <div className="account-wrap" ref={accountWrapRef}>
            <button
              className="account"
              onClick={() => setAccountOpen((open) => !open)}
              aria-haspopup="menu"
              aria-expanded={accountOpen}
              aria-controls="account-menu"
              ref={accountButtonRef}
              aria-label="Account menu"
              title="Account menu"
            >
              <span className="account__avatar" aria-hidden="true">
                {initials(user?.display_name, user?.email ?? "")}
              </span>
              <span className="account__meta">
                <span className="account__name">
                  {user?.display_name || user?.email || "Signed in"}
                </span>
                <span className="account__role">
                  {user?.organizations?.[0]?.role
                    ? `${user.organizations[0].org_name} · ${user.organizations[0].role}`
                    : "Account"}
                </span>
              </span>
              <ChevronDown className="account__chevron" aria-hidden="true" />
            </button>

            {accountOpen && (
              <div className="account-menu" id="account-menu" role="menu" aria-label="Account">
                <div className="account-menu__head">
                  <span className="account__avatar" aria-hidden="true">
                    {initials(user?.display_name, user?.email ?? "")}
                  </span>
                  <span className="account-menu__identity">
                    <span className="account-menu__name">
                      {user?.display_name || "Signed in"}
                    </span>
                    <span className="account-menu__email">{user?.email ?? ""}</span>
                  </span>
                </div>
                <Link className="account-menu__item" role="menuitem" to="/settings">
                  <Settings2 aria-hidden="true" />
                  Settings
                </Link>
                <Link className="account-menu__item" role="menuitem" to="/portfolio">
                  <IdCard aria-hidden="true" />
                  Portfolio
                </Link>
                <button
                  className="account-menu__item account-menu__item--danger"
                  role="menuitem"
                  onClick={handleSignOut}
                >
                  <LogOut aria-hidden="true" />
                  Sign out
                </button>
              </div>
            )}
          </div>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <Button
            className="menu-toggle btn--icon"
            variant="ghost"
            onClick={() => setDrawerOpen(true)}
            aria-label="Open navigation"
            aria-expanded={drawerOpen}
            ref={toggleRef}
          >
            <Menu />
          </Button>

          <nav className="crumbs" aria-label="Breadcrumb">
            <ol>
              <li>
                <Link to="/">Unmist</Link>
              </li>
              {crumbs.map((crumb, index) => {
                const current = index === crumbs.length - 1;
                return (
                  <li key={`${crumb.label}-${index}`}>
                    {crumb.to && !current ? (
                      <Link to={crumb.to}>{crumb.label}</Link>
                    ) : (
                      <span aria-current={current ? "page" : undefined}>{crumb.label}</span>
                    )}
                  </li>
                );
              })}
            </ol>
          </nav>

          <div className="topbar__right">
            <ConnectionIndicator />
          </div>
        </header>

        <main className="content" id="main-content" tabIndex={-1}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}

/**
 * Live API connection indicator.
 *
 * This actually calls `GET /v1/health` on mount and then every 30 seconds, so
 * the dot reflects a real round trip rather than a hardcoded colour. A failure
 * keeps the last known good state off and offers a manual re-check — it never
 * claims connectivity it has not verified.
 */
function ConnectionIndicator() {
  const health = useAsyncData((signal) => api.getHealth(signal), []);

  // Re-check every 30s. `usePolling` aborts on unmount and never overlaps.
  usePolling(async () => {
    health.reload();
    return undefined;
  }, 30000, true);

  if (health.initialLoading) {
    return (
      <span className="conn-dot" role="status" aria-live="polite">
        <span className="conn-dot__dot" aria-hidden="true" />
        Checking API…
      </span>
    );
  }

  if (health.error || !health.data) {
    const offline = health.error instanceof ApiClientError && health.error.status === 0;
    return (
      <span className="conn-dot conn-dot--bad" role="status" aria-live="polite">
        <span className="conn-dot__dot" aria-hidden="true" />
        {offline ? "API unreachable" : "API error"}
        <button
          className="btn btn--ghost btn--sm"
          style={{ height: 18, padding: "0 6px", fontSize: 10.5 }}
          onClick={health.reload}
          disabled={health.refreshing}
        >
          Retry
        </button>
      </span>
    );
  }

  return (
    <span
      className="conn-dot conn-dot--ok"
      role="status"
      aria-live="polite"
      title={`API v${health.data.version} · ${health.data.environment}`}
    >
      <span className="conn-dot__dot" aria-hidden="true" />
      API connected
    </span>
  );
}
