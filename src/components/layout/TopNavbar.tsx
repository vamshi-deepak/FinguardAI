import {
  AlertTriangle,
  Bell,
  CheckCheck,
  ChevronDown,
  FileCheck2,
  LogOut,
  MessageSquareText,
  Moon,
  Search,
  ShieldAlert,
  SunMedium,
  UserCircle2,
} from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { useTheme } from '../../context/ThemeContext';
import { fetchOrgAlertSummary, markOrgAlertsRead } from '../../services/api/analystApi';
import {
  ANALYST_ISSUE_SYNC_EVENT,
  fetchMyIssueReports,
} from '../../services/api/issueApi';
import type { Alert, IssueReport } from '../../types';
import { ReportIssueModal } from '../issues/ReportIssueModal';

const pathMap: Record<string, string> = {
  '/dashboard': 'Dashboard',
  '/transactions': 'Transactions',
  '/fraud-transactions': 'Fraud Transactions',
  '/customers': 'Customers',
  '/investigations': 'Investigations',
  '/graph': 'Graph Explorer',
  '/assistant': 'AI Assistant',
  '/reports': 'Reports',
  '/alerts': 'Alerts',
  '/analytics': 'Analytics',
  '/my-reports': 'My Reports',
};

interface NavbarNotification {
  id: string;
  kind: 'report' | 'alert';
  title: string;
  subtitle: string;
  time: string;
  to: string;
}

export const TopNavbar = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const [reportModalOpen, setReportModalOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [notifications, setNotifications] = useState<NavbarNotification[]>([]);
  const [readIds, setReadIds] = useState<string[]>(() => {
    try {
      const saved = sessionStorage.getItem('finguard-read-notifs');
      return saved ? JSON.parse(saved) : [];
    } catch {
      return [];
    }
  });

  const currentPage = pathMap[location.pathname] ?? 'Overview';

  const loadNotifications = useCallback(async () => {
    if (!user || user.role !== 'ANALYST') return;
    try {
      const [alertSummary, myReports] = await Promise.all([
        fetchOrgAlertSummary().catch(() => ({ alerts: [] as Alert[], unread_count: 0 })),
        fetchMyIssueReports().catch(() => [] as IssueReport[]),
      ]);

      const reportItems: NavbarNotification[] = myReports
        .filter((r) => Boolean(r.admin_response) || r.status !== 'NEW')
        .map((r) => ({
          id: `rep-${r.report_id}-${r.updated_at}`,
          kind: 'report',
          title: `Report ${r.report_id}: ${r.status}`,
          subtitle: r.admin_response || `Status updated for "${r.problem}"`,
          time: r.responded_at || r.updated_at,
          to: '/my-reports',
        }));

      const alertItems: NavbarNotification[] = alertSummary.alerts
        .filter((a) => !a.is_read)
        .slice(0, 6)
        .map((a) => ({
          id: `alt-${a.id}-${a.status}`,
          kind: 'alert',
          title: `${a.type} (${a.priority})`,
          subtitle: `${a.customer} · Tx ${a.transactionId}`,
          time: a.timestamp,
          to: '/alerts',
        }));

      const merged = [...reportItems, ...alertItems].sort(
        (a, b) => new Date(b.time).getTime() - new Date(a.time).getTime(),
      );
      setNotifications(merged);
    } catch {
      // Keep existing notifications on transient error
    }
  }, [user]);

  useEffect(() => {
    void loadNotifications();
    const intervalId = window.setInterval(() => {
      void loadNotifications();
    }, 10000);
    const onSync = () => void loadNotifications();
    window.addEventListener(ANALYST_ISSUE_SYNC_EVENT, onSync);
    return () => {
      window.clearInterval(intervalId);
      window.removeEventListener(ANALYST_ISSUE_SYNC_EVENT, onSync);
    };
  }, [loadNotifications]);

  const unreadNotifications = notifications.filter((n) => !readIds.includes(n.id));

  const markAllRead = () => {
    const next = Array.from(new Set([...readIds, ...notifications.map((n) => n.id)]));
    setReadIds(next);
    sessionStorage.setItem('finguard-read-notifs', JSON.stringify(next));
    if (notifications.some((item) => item.kind === 'alert')) {
      void markOrgAlertsRead().then(() => loadNotifications());
    }
  };

  const openNotificationItem = (item: NavbarNotification) => {
    const next = Array.from(new Set([...readIds, item.id]));
    setReadIds(next);
    sessionStorage.setItem('finguard-read-notifs', JSON.stringify(next));
    if (item.kind === 'alert') {
      void markOrgAlertsRead().then(() => loadNotifications());
    }
    setNotifOpen(false);
    navigate(item.to);
  };

  return (
    <header className="border-b border-slate-200/80 bg-white/75 backdrop-blur-md dark:border-slate-800 dark:bg-slate-950/75">
      <div className="flex items-center justify-between gap-4 px-4 py-3 lg:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-[0.2em] text-slate-500 dark:text-slate-400">
            <span className="h-2 w-2 rounded-full bg-emerald-400" />
            Operation Console
          </div>
          <nav className="hidden items-center gap-2 text-sm text-slate-500 md:flex dark:text-slate-400">
            <Link to="/dashboard" className="hover:text-blue-500">Home</Link>
            <span>/</span>
            <span className="font-medium text-slate-700 dark:text-slate-200">{currentPage}</span>
          </nav>
        </div>

        <div className="flex flex-1 items-center justify-end gap-2.5 sm:gap-3">
          <div className="hidden min-w-[200px] items-center gap-2 rounded-xl border border-slate-200 bg-slate-100/80 px-3 py-2 text-slate-500 dark:border-slate-700 dark:bg-slate-900/80 dark:text-slate-400 xl:flex">
            <Search className="h-4 w-4" />
            <input
              aria-label="Global search"
              placeholder="Search entities…"
              className="w-full bg-transparent text-sm outline-none placeholder:text-slate-400"
            />
          </div>

          <button
            type="button"
            onClick={() => setReportModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-500/35 bg-cyan-500/10 px-3 py-2 text-xs font-semibold text-cyan-600 transition hover:bg-cyan-500/20 dark:text-cyan-300"
          >
            <AlertTriangle className="h-3.5 w-3.5" />
            <span className="hidden md:inline">Report an Issue</span>
          </button>

          <NavLink
            to="/my-reports"
            className={({ isActive }) =>
              `inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-medium shadow-sm transition ${
                isActive
                  ? 'border-blue-500/50 bg-blue-500/15 text-blue-600 dark:text-blue-300'
                  : 'border-slate-200 bg-white text-slate-700 hover:border-blue-300 hover:text-blue-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200'
              }`
            }
          >
            <FileCheck2 className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">My Reports</span>
          </NavLink>

          <button
            type="button"
            onClick={toggleTheme}
            className="rounded-xl border border-slate-200 bg-white p-2 text-slate-600 shadow-sm transition hover:border-blue-300 hover:text-blue-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
            aria-label="Toggle theme"
          >
            {theme === 'dark' ? <SunMedium className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>

          <button
            type="button"
            aria-label="Notifications"
            onClick={() => {
              setNotifOpen((v) => !v);
              setProfileOpen(false);
            }}
            className="relative rounded-xl border border-slate-200 bg-white p-2 text-slate-600 shadow-sm transition hover:border-cyan-400/50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
          >
            <Bell className="h-4 w-4" />
            {unreadNotifications.length > 0 && (
              <span className="absolute -right-1 -top-1 inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-bold text-white">
                {unreadNotifications.length}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={() => {
              setProfileOpen((v) => !v);
              setNotifOpen(false);
            }}
            className="hidden items-center gap-3 rounded-xl border border-slate-200 bg-white px-3 py-2 text-left shadow-sm transition hover:border-slate-300 sm:flex dark:border-slate-700 dark:bg-slate-900 dark:hover:border-slate-600"
          >
            <UserCircle2 className="h-8 w-8 text-blue-500" />
            <div className="min-w-0">
              <div className="truncate text-sm font-semibold text-slate-800 dark:text-slate-100">{user?.name}</div>
              <div className="text-[11px] text-slate-500 dark:text-slate-400">
                Fraud Analyst{user?.organization_name ? ` · ${user.organization_name}` : ''}
              </div>
            </div>
            <ChevronDown className="h-4 w-4 text-slate-500" />
          </button>

          <button
            type="button"
            onClick={() => void logout()}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-700 shadow-sm transition hover:border-red-300 hover:text-red-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
          >
            <LogOut className="h-4 w-4" />
            <span className="hidden sm:inline">Logout</span>
          </button>
        </div>
      </div>

      {notifOpen &&
        createPortal(
          <div className="fixed inset-0 z-[90]" onClick={() => setNotifOpen(false)}>
            <div
              className="fixed right-4 top-16 w-96 max-w-[calc(100vw-2rem)] rounded-2xl border border-cyan-500/25 bg-[#071126] p-4 text-slate-100 shadow-2xl"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center justify-between border-b border-slate-800 pb-3">
                <div>
                  <div className="text-sm font-semibold text-white">Notifications</div>
                  <div className="text-xs text-slate-400">
                    {unreadNotifications.length} unread update{unreadNotifications.length === 1 ? '' : 's'}
                  </div>
                </div>
                {notifications.length > 0 && (
                  <button
                    type="button"
                    onClick={markAllRead}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1 text-xs text-cyan-300 hover:bg-slate-800"
                  >
                    <CheckCheck className="h-3.5 w-3.5" />
                    Mark all read
                  </button>
                )}
              </div>

              <div className="mt-3 max-h-80 space-y-2 overflow-y-auto">
                {notifications.length === 0 ? (
                  <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 text-center text-xs text-slate-400">
                    No notifications right now.
                  </div>
                ) : (
                  notifications.map((item) => {
                    const isUnread = !readIds.includes(item.id);
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => openNotificationItem(item)}
                        className={`flex w-full items-start gap-3 rounded-xl border p-3 text-left transition hover:bg-slate-800/60 ${
                          isUnread
                            ? 'border-cyan-500/30 bg-cyan-500/10'
                            : 'border-slate-800 bg-slate-950/50'
                        }`}
                      >
                        <div className="mt-0.5 rounded-lg bg-slate-900 p-1.5 text-cyan-400">
                          {item.kind === 'report' ? (
                            <MessageSquareText className="h-4 w-4" />
                          ) : (
                            <ShieldAlert className="h-4 w-4 text-amber-400" />
                          )}
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center justify-between gap-2">
                            <span className="truncate text-xs font-semibold text-white">{item.title}</span>
                            {isUnread && <span className="h-2 w-2 shrink-0 rounded-full bg-red-400" />}
                          </div>
                          <div className="mt-0.5 line-clamp-2 text-xs text-slate-300">{item.subtitle}</div>
                          <div className="mt-1 text-[10px] text-slate-500">
                            {new Date(item.time).toLocaleString()}
                          </div>
                        </div>
                      </button>
                    );
                  })
                )}
              </div>
            </div>
          </div>,
          document.body,
        )}

      {profileOpen &&
        createPortal(
          <div className="fixed inset-0 z-[90]" onClick={() => setProfileOpen(false)}>
            <div
              className="fixed right-4 top-16 w-64 rounded-2xl border border-slate-800 bg-[#071126] p-3 text-sm text-slate-100 shadow-2xl"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="border-b border-slate-800 px-2 pb-2.5">
                <div className="font-semibold text-white">{user?.name}</div>
                <div className="truncate text-xs text-slate-400">{user?.email}</div>
                <div className="mt-1 text-[11px] text-cyan-300">{user?.organization_name}</div>
              </div>
              <div className="mt-2 space-y-1">
                <button
                  type="button"
                  onClick={() => {
                    setProfileOpen(false);
                    navigate('/my-reports');
                  }}
                  className="flex w-full items-center gap-2 rounded-xl px-2.5 py-2 text-left text-xs text-slate-200 hover:bg-slate-800"
                >
                  <FileCheck2 className="h-4 w-4 text-cyan-400" /> My Reports
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setProfileOpen(false);
                    setReportModalOpen(true);
                  }}
                  className="flex w-full items-center gap-2 rounded-xl px-2.5 py-2 text-left text-xs text-slate-200 hover:bg-slate-800"
                >
                  <AlertTriangle className="h-4 w-4 text-amber-400" /> Report an Issue
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setProfileOpen(false);
                    void logout();
                  }}
                  className="flex w-full items-center gap-2 rounded-xl px-2.5 py-2 text-left text-xs text-red-300 hover:bg-red-500/10"
                >
                  <LogOut className="h-4 w-4" /> Logout
                </button>
              </div>
            </div>
          </div>,
          document.body,
        )}

      <ReportIssueModal open={reportModalOpen} onClose={() => setReportModalOpen(false)} />
    </header>
  );
};
