import { useEffect, useState } from 'react';
import { Activity, AlertTriangle, BadgeAlert, BellRing, CircleDollarSign, FileCheck2, Shield, ShieldAlert, Users } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ComposedChart, Legend, Line, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ReportIssueModal } from '../../components/issues/ReportIssueModal';
import { StatCard } from '../../components/ui/StatCard';
import { fetchDashboardSummary, type DashboardSummaryResponse } from '../../services/api/analystApi';
import { extractApiError } from '../../services/api/client';

const COLORS = ['#22c55e', '#f59e0b', '#ef4444', '#8b5cf6', '#94a3b8'];
const refreshIntervalMs = 30_000;

const DashboardPage = () => {
  const [data, setData] = useState<DashboardSummaryResponse | null>(null);
  const [issueModalOpen, setIssueModalOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);

  useEffect(() => {
    let active = true;
    let refreshing = false;

    const refresh = async () => {
      if (!active || refreshing) return;
      refreshing = true;
      try {
        const result = await fetchDashboardSummary();
        if (active) {
          setData(result);
          setLoadError('');
          setLastUpdated(new Date());
        }
      } catch (error) {
        if (active) setLoadError(extractApiError(error, 'Unable to refresh dashboard data.'));
      } finally {
        refreshing = false;
        if (active) setLoading(false);
      }
    };

    const refreshWhenVisible = () => {
      if (document.visibilityState === 'visible') void refresh();
    };

    void refresh();
    const intervalId = window.setInterval(() => void refresh(), refreshIntervalMs);
    window.addEventListener('focus', refreshWhenVisible);
    document.addEventListener('visibilitychange', refreshWhenVisible);
    return () => {
      active = false;
      window.clearInterval(intervalId);
      window.removeEventListener('focus', refreshWhenVisible);
      document.removeEventListener('visibilitychange', refreshWhenVisible);
    };
  }, []);

  const summary = data?.summary;
  const statCards = [
    {
      title: 'Total Transactions',
      value: summary ? String(summary.total_transactions) : loading ? '…' : '—',
      subtitle: 'Stored for this organization',
      icon: <CircleDollarSign className="h-5 w-5" />,
    },
    {
      title: 'High-Risk Transactions',
      value: summary ? String(summary.high_risk_transactions) : loading ? '…' : '—',
      subtitle: 'Scored high-risk or marked suspicious',
      icon: <ShieldAlert className="h-5 w-5" />,
    },
    {
      title: 'Confirmed Fraud',
      value: summary ? String(summary.confirmed_fraud_transactions) : loading ? '…' : '—',
      subtitle: 'Finalized as fraud by an analyst',
      icon: <ShieldAlert className="h-5 w-5" />,
    },
    {
      title: 'High-Risk Customers',
      value: summary ? String(summary.high_risk_customers) : loading ? '…' : '—',
      subtitle: 'Based on recorded customer risk scores',
      icon: <Users className="h-5 w-5" />,
    },
    {
      title: 'Active Investigations',
      value: summary ? String(summary.active_cases) : loading ? '…' : '—',
      subtitle: 'Open, investigating, or escalated',
      icon: <BadgeAlert className="h-5 w-5" />,
    },
    {
      title: 'Flagged Transactions',
      value: summary ? String(summary.flagged_transactions) : loading ? '…' : '—',
      subtitle: 'Transactions explicitly marked flagged',
      icon: <Activity className="h-5 w-5" />,
    },
    {
      title: 'Analyzed Transactions',
      value: summary ? String(summary.analyzed_transactions) : loading ? '…' : '—',
      subtitle: 'Transactions with recorded analysis results',
      icon: <Shield className="h-5 w-5" />,
    },
    {
      title: 'Alerts',
      value: summary ? String(summary.total_alerts) : loading ? '…' : '—',
      subtitle: 'Alerts recorded for this organization',
      icon: <BellRing className="h-5 w-5" />,
    },
  ];

  const riskDistribution = data?.risk_distribution ?? [];
  const transactionTrend = data?.transaction_trend ?? [];
  const fraudByCountry = data?.fraud_by_country ?? [];
  const fraudByMerchant = data?.fraud_by_merchant ?? [];
  const recentAlerts = data?.recent_alerts ?? [];
  const recentInvestigations = data?.recent_investigations ?? [];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-3">
        <div>
          <div className="text-xs font-medium uppercase tracking-[0.22em] text-blue-500">
            Threat overview{data?.organization_name ? ` • ${data.organization_name}` : ''}
          </div>
          <h1 className="mt-2 text-3xl font-semibold text-slate-900 dark:text-white">Investigator Dashboard</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={() => setIssueModalOpen(true)}
            className="inline-flex items-center gap-2 rounded-xl border border-cyan-500/35 bg-cyan-500/15 px-3.5 py-2 text-sm font-medium text-cyan-600 transition hover:bg-cyan-500/25 dark:text-cyan-200"
          >
            <AlertTriangle className="h-4 w-4" />
            Report an Issue
          </button>
          <Link
            to="/my-reports"
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
          >
            <FileCheck2 className="h-4 w-4" />
            My Reports
          </Link>
          <div className="rounded-xl border border-blue-500/20 bg-blue-500/10 px-3 py-2 text-sm text-blue-600 dark:text-blue-300">
            {lastUpdated ? `Updated ${lastUpdated.toLocaleTimeString()}` : 'Waiting for data'}
          </div>
        </div>
      </div>

      {loadError && (
        <div role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-300">
          {loadError}
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4 2xl:grid-cols-4">
        {statCards.map((item) => (
          <StatCard key={item.title} title={item.title} value={item.value} subtitle={item.subtitle} icon={item.icon} />
        ))}
      </div>

      <div className="grid gap-6 xl:grid-cols-3">
        <div className="card-surface p-5 xl:col-span-2">
          <div className="mb-4 flex items-center justify-between">
            <h3 className="text-lg font-semibold text-slate-900 dark:text-white">Transactions and high-risk activity</h3>
            <span className="text-xs uppercase tracking-[0.18em] text-slate-500">Last 30 days</span>
          </div>
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={transactionTrend}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.25)" />
                <XAxis dataKey="label" stroke="#94a3b8" minTickGap={20} />
                <YAxis stroke="#94a3b8" allowDecimals={false} />
                <Tooltip />
                <Legend />
                <Area type="monotone" dataKey="transactions" fill="#3b82f6" fillOpacity={0.2} stroke="#3b82f6" name="Transactions" />
                <Line type="monotone" dataKey="high_risk" stroke="#ef4444" strokeWidth={3} name="High-risk transactions" />
                <Line type="monotone" dataKey="confirmed_fraud" stroke="#a855f7" strokeWidth={3} name="Confirmed fraud" />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="card-surface p-5">
          <div className="mb-4 flex items-center justify-between">
            <h3 className="text-lg font-semibold text-slate-900 dark:text-white">Transaction risk distribution</h3>
            <Shield className="h-5 w-5 text-blue-500" />
          </div>
          <div className="h-72">
            {riskDistribution.some((entry) => entry.value > 0) ? (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={riskDistribution} dataKey="value" nameKey="name" innerRadius={52} outerRadius={86} paddingAngle={2}>
                    {riskDistribution.map((entry, index) => (
                      <Cell key={entry.name} fill={COLORS[index % COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip />
                </PieChart>
              </ResponsiveContainer>
            ) : <div className="flex h-full items-center justify-center text-sm text-slate-500">No transaction data yet.</div>}
          </div>
          <div className="mt-2 grid gap-2 text-sm">
            {riskDistribution.map((entry, index) => (
              <div key={entry.name} className="flex items-center justify-between">
                <div className="flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-full" style={{ background: COLORS[index % COLORS.length] }} /> {entry.name}</div>
                <span className="font-medium text-slate-700 dark:text-slate-200">{entry.value}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        <div className="card-surface p-5">
          <h3 className="mb-4 text-lg font-semibold text-slate-900 dark:text-white">Confirmed fraud transactions by country</h3>
          <div className="h-72">
            {fraudByCountry.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={fraudByCountry}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.2)" />
                  <XAxis dataKey="country" stroke="#94a3b8" />
                  <YAxis stroke="#94a3b8" allowDecimals={false} />
                  <Tooltip />
                  <Bar dataKey="fraud" name="Confirmed fraud transactions" radius={[8, 8, 0, 0]} fill="#60a5fa" />
                </BarChart>
              </ResponsiveContainer>
            ) : <div className="flex h-full items-center justify-center text-sm text-slate-500">No confirmed fraud transactions recorded.</div>}
          </div>
        </div>

        <div className="card-surface p-5">
          <h3 className="mb-4 text-lg font-semibold text-slate-900 dark:text-white">Confirmed fraud transactions by merchant</h3>
          <div className="h-72">
            {fraudByMerchant.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart layout="vertical" data={fraudByMerchant}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.2)" />
                  <XAxis type="number" stroke="#94a3b8" allowDecimals={false} />
                  <YAxis type="category" dataKey="merchant" width={120} stroke="#94a3b8" />
                  <Tooltip />
                  <Bar dataKey="value" name="Confirmed fraud transactions" radius={[0, 8, 8, 0]} fill="#22d3ee" />
                </BarChart>
              </ResponsiveContainer>
            ) : <div className="flex h-full items-center justify-center text-sm text-slate-500">No confirmed fraud transactions recorded.</div>}
          </div>
        </div>
      </div>

      <div className="grid gap-6 xl:grid-cols-[1.5fr_1fr]">
        <div className="card-surface p-5">
          <h3 className="mb-4 text-lg font-semibold text-slate-900 dark:text-white">Recent alerts</h3>
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500 dark:border-slate-800 dark:text-slate-400">
                  <th className="pb-3 pr-4 font-medium">Alert ID</th>
                  <th className="pb-3 pr-4 font-medium">Severity</th>
                  <th className="pb-3 pr-4 font-medium">Transaction</th>
                  <th className="pb-3 pr-4 font-medium">Customer</th>
                  <th className="pb-3 pr-4 font-medium">Risk score</th>
                  <th className="pb-3 pr-4 font-medium">Status</th>
                </tr>
              </thead>
              <tbody>
                {recentAlerts.map((alert) => (
                  <tr key={alert.id} className="border-b border-slate-100 dark:border-slate-800">
                    <td className="py-3 pr-4 font-medium text-slate-800 dark:text-slate-200">{alert.id}</td>
                    <td className="py-3 pr-4"><span className="rounded-full bg-red-500/10 px-2 py-1 text-xs font-medium text-red-500">{alert.priority}</span></td>
                    <td className="py-3 pr-4">{alert.transactionId}</td>
                    <td className="py-3 pr-4">{alert.customer}</td>
                    <td className="py-3 pr-4">{alert.riskScore ?? '—'}</td>
                    <td className="py-3 pr-4"><span className="rounded-full bg-amber-500/10 px-2 py-1 text-xs text-amber-500">{alert.status}</span></td>
                  </tr>
                ))}
                {recentAlerts.length === 0 && <tr><td colSpan={6} className="py-6 text-center text-slate-500">No alerts recorded.</td></tr>}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card-surface p-5">
          <h3 className="mb-4 text-lg font-semibold text-slate-900 dark:text-white">Recent investigations</h3>
          <div className="space-y-3">
            {recentInvestigations.map((item) => (
              <div key={item.id} className="rounded-2xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-900/60">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <div className="font-medium text-slate-800 dark:text-slate-100">{item.id}</div>
                    <div className="text-xs text-slate-500 dark:text-slate-400">{item.customer}</div>
                  </div>
                  <span className="rounded-full bg-cyan-500/10 px-2 py-1 text-xs text-cyan-500">{item.status}</span>
                </div>
                <div className="mt-3 flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
                  <span>{item.transactionId}</span>
                  <span>{item.analyst}</span>
                </div>
                <div className="mt-2 flex items-center justify-between text-xs">
                  <span className="text-amber-500">Risk {item.risk}</span>
                  <span className="text-slate-500 dark:text-slate-400">{new Date(item.timestamp).toLocaleDateString()}</span>
                </div>
              </div>
            ))}
            {recentInvestigations.length === 0 && <div className="py-6 text-center text-sm text-slate-500">No investigations recorded.</div>}
          </div>
        </div>
      </div>
      <ReportIssueModal open={issueModalOpen} onClose={() => setIssueModalOpen(false)} />
    </div>
  );
};

export default DashboardPage;
