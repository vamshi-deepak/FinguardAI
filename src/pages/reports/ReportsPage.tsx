import { useCallback, useEffect, useState } from 'react';
import { Download, Printer, RefreshCw } from 'lucide-react';
import { Link } from 'react-router-dom';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  fetchDashboardSummary,
  fetchOrgAnalytics,
  fetchOrgFraudTransactions,
  type DashboardSummaryResponse,
  type OrgAnalyticsResponse,
} from '../../services/api/analystApi';
import { extractApiError } from '../../services/api/client';
import type { Transaction } from '../../types';

const refreshIntervalMs = 30_000;

const escapeCsv = (value: string | number | undefined): string => {
  const text = String(value ?? '');
  const safeText = /^[\t\r ]*[=+\-@]/.test(text) ? `'${text}` : text;
  return `"${safeText.replace(/"/g, '""')}"`;
};

const ReportsPage = () => {
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [analytics, setAnalytics] = useState<OrgAnalyticsResponse | null>(null);
  const [dashboard, setDashboard] = useState<DashboardSummaryResponse | null>(null);
  const [loadError, setLoadError] = useState('');
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    try {
      const [fraudTransactions, analyticsResult, dashboardResult] = await Promise.all([
        fetchOrgFraudTransactions(),
        fetchOrgAnalytics(),
        fetchDashboardSummary(),
      ]);
      setTransactions(fraudTransactions);
      setAnalytics(analyticsResult);
      setDashboard(dashboardResult);
      setLastUpdated(new Date());
      setLoadError('');
    } catch (error) {
      setLoadError(extractApiError(error, 'Unable to load the organization fraud report.'));
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const intervalId = window.setInterval(() => void refresh(), refreshIntervalMs);
    const refreshWhenVisible = () => {
      if (document.visibilityState === 'visible') void refresh();
    };
    window.addEventListener('focus', refreshWhenVisible);
    document.addEventListener('visibilitychange', refreshWhenVisible);
    return () => {
      window.clearInterval(intervalId);
      window.removeEventListener('focus', refreshWhenVisible);
      document.removeEventListener('visibilitychange', refreshWhenVisible);
    };
  }, [refresh]);

  const downloadCsv = () => {
    const header = [
      'Transaction ID',
      'Customer',
      'Amount',
      'Currency',
      'Merchant',
      'Country',
      'Fraud finding',
      'Finalized by',
      'Finalized at',
    ];
    const rows = transactions.map((transaction) => [
      transaction.transaction_id || transaction.id,
      transaction.customerName,
      transaction.amount,
      transaction.currency,
      transaction.merchantName,
      transaction.country || transaction.customerCountry || transaction.location,
      transaction.fraudOutcomeReason || transaction.manualFlagReason,
      transaction.fraudOutcomeByName,
      transaction.fraudOutcomeAt || transaction.timestamp || transaction.date,
    ]);
    const csv = [header, ...rows].map((row) => row.map(escapeCsv).join(',')).join('\r\n');
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'organization-confirmed-fraud-report.csv';
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const transactionCount = analytics?.transaction_count ?? 0;
  const confirmedCount = transactions.length;
  const confirmedRate = transactionCount > 0
    ? `${((confirmedCount / transactionCount) * 100).toFixed(1)}%`
    : '0.0%';
  const trend = analytics?.transaction_trend ?? [];
  const countries = analytics?.fraud_by_country ?? [];
  const merchants = analytics?.fraud_by_merchant ?? [];

  return (
    <div className="space-y-6 print:space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="text-xs uppercase tracking-[0.2em] text-blue-500">Organization monitoring report</div>
          <h1 className="mt-2 text-3xl font-semibold text-slate-900 dark:text-white">Fraud Reports</h1>
          <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">
            {dashboard?.organization_name || 'Your organization'} · Confirmed analyst findings and transaction trends
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 print:hidden">
          <button
            type="button"
            onClick={() => void refresh()}
            disabled={refreshing}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
          >
            <RefreshCw className={`h-4 w-4 ${refreshing ? 'animate-spin' : ''}`} />
            Refresh
          </button>
          <button
            type="button"
            onClick={downloadCsv}
            disabled={transactions.length === 0}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
          >
            <Download className="h-4 w-4" />
            Download CSV
          </button>
          <button
            type="button"
            onClick={() => window.print()}
            className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-500 to-cyan-500 px-3 py-2 text-sm font-medium text-white"
          >
            <Printer className="h-4 w-4" />
            Print / Save PDF
          </button>
        </div>
      </header>

      <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-slate-500 dark:text-slate-400">
        <span>Confirmed cases are based only on analyst-finalized fraud outcomes.</span>
        <span>{lastUpdated ? `Updated ${lastUpdated.toLocaleString()}` : loading ? 'Loading organization data…' : ''}</span>
      </div>

      {loadError && (
        <div role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-300">
          {loadError}
        </div>
      )}

      <section aria-label="Organization fraud summary" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[
          { label: 'Total transactions', value: analytics?.transaction_count },
          { label: 'Confirmed fraud cases', value: transactions.length },
          { label: 'Confirmed fraud rate', value: confirmedRate },
          { label: 'Active investigations', value: dashboard?.summary.active_cases },
        ].map((item) => (
          <div key={item.label} className="card-surface p-5">
            <div className="text-sm text-slate-500 dark:text-slate-400">{item.label}</div>
            <div className="mt-3 text-3xl font-semibold text-slate-900 dark:text-white">
              {item.value === undefined ? (loading ? '…' : '—') : item.value}
            </div>
          </div>
        ))}
      </section>

      <section className="grid gap-6 xl:grid-cols-2">
        <div className="card-surface p-5">
          <h2 className="mb-1 text-lg font-semibold text-slate-900 dark:text-white">Confirmed fraud by transaction month</h2>
          <p className="mb-4 text-sm text-slate-500 dark:text-slate-400">Organization totals by transaction date for the latest 12 months</p>
          <div className="h-72">
            {trend.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={trend}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.2)" />
                  <XAxis dataKey="month" stroke="#94a3b8" />
                  <YAxis stroke="#94a3b8" allowDecimals={false} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="confirmed_fraud" name="Confirmed fraud cases" fill="#ef4444" radius={[8, 8, 0, 0]} />
                  <Line type="monotone" dataKey="transactions" name="All transactions" stroke="#3b82f6" strokeWidth={2} />
                </ComposedChart>
              </ResponsiveContainer>
            ) : <div className="flex h-full items-center justify-center text-sm text-slate-500">No trend data available.</div>}
          </div>
        </div>

        <div className="card-surface p-5">
          <h2 className="mb-1 text-lg font-semibold text-slate-900 dark:text-white">Confirmed cases by country</h2>
          <p className="mb-4 text-sm text-slate-500 dark:text-slate-400">Counts are grouped by recorded transaction country</p>
          <div className="h-72">
            {countries.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={countries}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.2)" />
                  <XAxis dataKey="country" stroke="#94a3b8" />
                  <YAxis stroke="#94a3b8" allowDecimals={false} />
                  <Tooltip />
                  <Bar dataKey="fraud" name="Confirmed fraud cases" fill="#8b5cf6" radius={[8, 8, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            ) : <div className="flex h-full items-center justify-center text-sm text-slate-500">No confirmed cases to group.</div>}
          </div>
        </div>

        <div className="card-surface p-5 xl:col-span-2">
          <h2 className="mb-1 text-lg font-semibold text-slate-900 dark:text-white">Confirmed cases by merchant</h2>
          <p className="mb-4 text-sm text-slate-500 dark:text-slate-400">Top recorded merchants in confirmed organization cases</p>
          <div className="h-72">
            {merchants.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart layout="vertical" data={merchants}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.2)" />
                  <XAxis type="number" stroke="#94a3b8" allowDecimals={false} />
                  <YAxis type="category" dataKey="merchant" width={140} stroke="#94a3b8" />
                  <Tooltip />
                  <Bar dataKey="value" name="Confirmed fraud cases" fill="#14b8a6" radius={[0, 8, 8, 0]} />
                </BarChart>
              </ResponsiveContainer>
            ) : <div className="flex h-full items-center justify-center text-sm text-slate-500">No confirmed cases to group.</div>}
          </div>
        </div>
      </section>

      <section className="card-surface overflow-hidden">
        <div className="border-b border-slate-200 px-5 py-4 dark:border-slate-800">
          <h2 className="text-lg font-semibold text-slate-900 dark:text-white">Confirmed fraud transactions</h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            {confirmedCount} analyst-confirmed {confirmedCount === 1 ? 'case' : 'cases'} for this organization
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-slate-500 dark:bg-slate-900/60 dark:text-slate-400">
              <tr>
                <th className="px-4 py-3 font-medium">Transaction</th>
                <th className="px-4 py-3 font-medium">Customer</th>
                <th className="px-4 py-3 font-medium">Amount</th>
                <th className="px-4 py-3 font-medium">Merchant / country</th>
                <th className="px-4 py-3 font-medium">Analyst finding</th>
                <th className="px-4 py-3 font-medium">Finalized by / at</th>
                <th className="px-4 py-3 font-medium print:hidden">Details</th>
              </tr>
            </thead>
            <tbody>
              {transactions.map((transaction) => {
                const id = transaction.transaction_id || transaction.id;
                return (
                  <tr key={id} className="border-t border-slate-200 dark:border-slate-800">
                    <td className="px-4 py-3 font-medium">{id}</td>
                    <td className="px-4 py-3">{transaction.customerName || '—'}</td>
                    <td className="px-4 py-3">{transaction.amount} {transaction.currency}</td>
                    <td className="px-4 py-3">
                      <div>{transaction.merchantName || '—'}</div>
                      <div className="text-xs text-slate-500">{transaction.country || transaction.customerCountry || transaction.location || '—'}</div>
                    </td>
                    <td className="max-w-sm px-4 py-3">{transaction.fraudOutcomeReason || transaction.manualFlagReason || '—'}</td>
                    <td className="px-4 py-3">
                      <div>{transaction.fraudOutcomeByName || '—'}</div>
                      <div className="text-xs text-slate-500">
                        {transaction.fraudOutcomeAt ? new Date(transaction.fraudOutcomeAt).toLocaleString() : '—'}
                      </div>
                    </td>
                    <td className="px-4 py-3 print:hidden">
                      <Link to={`/transactions/${encodeURIComponent(id)}`} className="text-blue-500 hover:text-blue-400">
                        View
                      </Link>
                    </td>
                  </tr>
                );
              })}
              {transactions.length === 0 && !loading && !loadError && (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                    No transactions have been confirmed as fraud for this organization.
                  </td>
                </tr>
              )}
              {loading && transactions.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-slate-500">Loading confirmed fraud cases…</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
};

export default ReportsPage;
