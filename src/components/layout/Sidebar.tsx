import { NavLink } from 'react-router-dom';
import { BarChart3, Bell, BriefcaseBusiness, ChevronLeft, Database, FileText, LayoutDashboard, ShieldAlert, ShieldCheck, Sparkles, Users, WalletCards } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { useAuth } from '../../context/AuthContext';
import { fetchOrgAlertSummary, ORG_ALERTS_READ_EVENT } from '../../services/api/analystApi';

const navItems = [
  { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/transactions', label: 'Transactions', icon: WalletCards },
  { to: '/fraud-transactions', label: 'Fraud Transactions', icon: ShieldAlert },
  { to: '/customers', label: 'Customers', icon: Users },
  { to: '/investigations', label: 'Investigations', icon: BriefcaseBusiness },
  { to: '/graph', label: 'Graph Explorer', icon: Database },
  { to: '/assistant', label: 'AI Assistant', icon: Sparkles },
  { to: '/reports', label: 'Fraud Reports', icon: FileText },
  { to: '/alerts', label: 'Alerts', icon: Bell },
  { to: '/analytics', label: 'Analytics', icon: BarChart3 },
];

export const Sidebar = () => {
  const [collapsed, setCollapsed] = useState(false);
  const [unreadAlerts, setUnreadAlerts] = useState(0);
  const { user } = useAuth();

  const visibleItems = useMemo(() => navItems, []);

  useEffect(() => {
    if (user?.role !== 'ANALYST') {
      setUnreadAlerts(0);
      return;
    }

    let active = true;
    const refresh = async () => {
      try {
        const summary = await fetchOrgAlertSummary();
        if (active) setUnreadAlerts(summary.unread_count);
      } catch {
        // Keep the last known badge count on transient API failures.
      }
    };
    const onAlertsRead = () => setUnreadAlerts(0);
    void refresh();
    const intervalId = window.setInterval(() => void refresh(), 10000);
    window.addEventListener('focus', refresh);
    window.addEventListener(ORG_ALERTS_READ_EVENT, onAlertsRead);
    return () => {
      active = false;
      window.clearInterval(intervalId);
      window.removeEventListener('focus', refresh);
      window.removeEventListener(ORG_ALERTS_READ_EVENT, onAlertsRead);
    };
  }, [user]);

  return (
    <aside className={`hidden border-r border-slate-200/80 bg-slate-950/95 text-slate-100 shadow-2xl transition-all duration-300 lg:flex lg:flex-col ${collapsed ? 'w-20' : 'w-72'}`}>
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-5">
        <div className={`flex items-center gap-3 ${collapsed ? 'justify-center w-full' : ''}`}>
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-blue-500 to-cyan-400 text-lg font-bold text-white shadow-lg shadow-blue-500/30">
            F
          </div>
          {!collapsed && <div>
            <div className="text-sm text-slate-400">Fraud intelligence</div>
            <div className="text-lg font-semibold text-white">FinGuard AI</div>
          </div>}
        </div>
        <button
          type="button"
          aria-label="Toggle sidebar"
          onClick={() => setCollapsed((value) => !value)}
          className="hidden rounded-lg border border-slate-700 p-1.5 text-slate-300 hover:bg-slate-800 lg:block"
        >
          <ChevronLeft className={`h-4 w-4 transition-transform ${collapsed ? 'rotate-180' : ''}`} />
        </button>
      </div>

      <nav className="mt-4 flex-1 space-y-2 px-3">
        {visibleItems.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={label}
            to={to}
            title={collapsed ? label : undefined}
            className={({ isActive }) =>
              `group relative flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm transition-all duration-200 ${
                isActive
                  ? 'bg-blue-500/20 text-blue-200 ring-1 ring-blue-400/30'
                  : 'text-slate-300 hover:bg-slate-800/80 hover:text-white'
              } ${collapsed ? 'justify-center' : ''}`
            }
          >
            <Icon className="h-4 w-4 shrink-0" />
            {!collapsed && <span>{label}</span>}
            {label === 'Alerts' && unreadAlerts > 0 && (
              <span className={`ml-auto inline-flex min-w-5 items-center justify-center rounded-full bg-red-500 px-1.5 py-0.5 text-[10px] font-semibold text-white ${collapsed ? 'absolute ml-0 -mt-7 translate-x-4' : ''}`}>
                {unreadAlerts > 99 ? '99+' : unreadAlerts}
              </span>
            )}
          </NavLink>
        ))}
      </nav>

      <div className={`border-t border-slate-800 p-4 ${collapsed ? 'px-2' : ''}`}>
        <div className={`rounded-xl border border-cyan-500/20 bg-cyan-500/10 p-3 ${collapsed ? 'text-center' : ''}`}>
          <div className="flex items-center gap-2 text-cyan-200">
            <ShieldCheck className="h-4 w-4" />
            {!collapsed && <span className="text-xs font-medium uppercase tracking-[0.18em]">Risk posture</span>}
          </div>
          {!collapsed && <div className="mt-2 text-xl font-semibold text-white">93.4%</div>}
          {!collapsed && <div className="mt-1 text-xs text-slate-300">Systems healthy / no critical breach</div>}
        </div>
      </div>
    </aside>
  );
};
