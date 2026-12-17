import { useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, Cell, ComposedChart, Legend, Line, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { fetchOrgAnalytics, type OrgAnalyticsResponse } from '../../services/api/analystApi';
import { extractApiError } from '../../services/api/client';

const pieColors = ['#22c55e', '#f59e0b', '#ef4444', '#8b5cf6', '#94a3b8'];
const refreshIntervalMs = 30_000;

const AnalyticsPage = () => {
  const [data, setData] = useState<OrgAnalyticsResponse | null>(null);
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
        const result = await fetchOrgAnalytics();
        if (active) {
          setData(result);
          setLoadError('');
          setLastUpdated(new Date());
        }
      } catch (error) {
        if (active) setLoadError(extractApiError(error, 'Unable to refresh analytics.'));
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

  const transactionTrend = data?.transaction_trend ?? [];
  const riskDistribution = data?.risk_distribution ?? [];
  const fraudByCountry = data?.fraud_by_country ?? [];
  const fraudByMerchant = data?.fraud_by_merchant ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="text-xs uppercase tracking-[0.22em] text-blue-500">Organization transaction and risk analytics</div>
          <h1 className="mt-2 text-3xl font-semibold text-slate-900 dark:text-white">Analytics</h1>
        </div>
        <div className="text-sm text-slate-500 dark:text-slate-400">
          {lastUpdated ? `Updated ${lastUpdated.toLocaleTimeString()}` : 'Waiting for data'}
        </div>
      </div>

      {loadError && (
        <div role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-300">
          {loadError}
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="card-surface p-5">
          <div className="text-sm text-slate-500 dark:text-slate-400">Total transactions</div>
          <div className="mt-3 text-3xl font-semibold text-slate-900 dark:text-white">{data ? data.transaction_count : loading ? '…' : '—'}</div>
          <div className="mt-2 text-xs text-slate-500">Organization records</div>
        </div>
        <div className="card-surface p-5">
          <div className="text-sm text-slate-500 dark:text-slate-400">Analyzed transactions</div>
          <div className="mt-3 text-3xl font-semibold text-slate-900 dark:text-white">{data ? data.analyzed_count : loading ? '…' : '—'}</div>
          <div className="mt-2 text-xs text-slate-500">Have an analysis result or risk score</div>
        </div>
        <div className="card-surface p-5">
          <div className="text-sm text-slate-500 dark:text-slate-400">High-risk transactions</div>
          <div className="mt-3 text-3xl font-semibold text-slate-900 dark:text-white">{data ? data.high_risk_count : loading ? '…' : '—'}</div>
          <div className="mt-2 text-xs text-slate-500">Scored high-risk or marked suspicious</div>
        </div>
        <div className="card-surface p-5">
          <div className="text-sm text-slate-500 dark:text-slate-400">Confirmed fraud</div>
          <div className="mt-3 text-3xl font-semibold text-slate-900 dark:text-white">{data ? data.confirmed_fraud_count : loading ? '…' : '—'}</div>
          <div className="mt-2 text-xs text-slate-500">Finalized as fraud by an analyst</div>
        </div>
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        <div className="card-surface p-5">
          <h3 className="mb-4 text-lg font-semibold text-slate-900 dark:text-white">Monthly transaction volume and high-risk transactions</h3>
          <div className="h-72">
            {transactionTrend.some((entry) => entry.transactions > 0) ? (
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={transactionTrend}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.2)" />
                  <XAxis dataKey="month" stroke="#94a3b8" />
                  <YAxis stroke="#94a3b8" allowDecimals={false} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="transactions" name="Transactions" fill="#60a5fa" radius={[8, 8, 0, 0]} />
                  <Line type="monotone" dataKey="high_risk" name="High-risk transactions" stroke="#ef4444" strokeWidth={3} />
                  <Line type="monotone" dataKey="confirmed_fraud" name="Confirmed fraud" stroke="#a855f7" strokeWidth={3} />
                </ComposedChart>
              </ResponsiveContainer>
            ) : <div className="flex h-full items-center justify-center text-sm text-slate-500">No transaction data for this period.</div>}
          </div>
        </div>

        <div className="card-surface p-5">
          <h3 className="mb-4 text-lg font-semibold text-slate-900 dark:text-white">Transaction risk distribution</h3>
          <div className="h-72">
            {riskDistribution.some((entry) => entry.value > 0) ? (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={riskDistribution} dataKey="value" nameKey="name" innerRadius={52} outerRadius={88} paddingAngle={3}>
                    {riskDistribution.map((entry, index) => (
                      <Cell key={entry.name} fill={pieColors[index % pieColors.length]} />
                    ))}
                  </Pie>
                  <Tooltip />
                </PieChart>
              </ResponsiveContainer>
            ) : <div className="flex h-full items-center justify-center text-sm text-slate-500">No transaction data to classify.</div>}
          </div>
          <div className="mt-2 grid gap-2 text-sm sm:grid-cols-2">
            {riskDistribution.map((entry, index) => (
              <div key={entry.name} className="flex items-center justify-between">
                <div className="flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-full" style={{ background: pieColors[index % pieColors.length] }} /> {entry.name}</div>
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
                  <Bar dataKey="fraud" name="Confirmed fraud transactions" fill="#2563eb" radius={[8, 8, 0, 0]} />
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
                  <Bar dataKey="value" name="Confirmed fraud transactions" fill="#14b8a6" radius={[0, 8, 8, 0]} />
                </BarChart>
              </ResponsiveContainer>
            ) : <div className="flex h-full items-center justify-center text-sm text-slate-500">No confirmed fraud transactions recorded.</div>}
          </div>
        </div>
      </div>
    </div>
  );
};

export default AnalyticsPage;
