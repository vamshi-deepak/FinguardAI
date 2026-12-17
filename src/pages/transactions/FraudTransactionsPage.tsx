import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { fetchOrgFraudTransactions } from '../../services/api/analystApi';
import { extractApiError } from '../../services/api/client';
import type { Transaction } from '../../types';

const FraudTransactionsPage = () => {
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [loadError, setLoadError] = useState('');
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);

  const refresh = useCallback(async () => {
    try {
      setTransactions(await fetchOrgFraudTransactions());
      setLastUpdated(new Date());
      setLoadError('');
    } catch (error) {
      setLoadError(extractApiError(error, 'Unable to load confirmed fraud transactions.'));
    }
  }, []);

  useEffect(() => {
    void refresh();
    const intervalId = window.setInterval(() => void refresh(), 30000);
    window.addEventListener('focus', refresh);
    return () => {
      window.clearInterval(intervalId);
      window.removeEventListener('focus', refresh);
    };
  }, [refresh]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="text-xs uppercase tracking-[0.2em] text-red-500">Confirmed organization cases</div>
          <h1 className="mt-2 text-3xl font-semibold text-slate-900 dark:text-white">Fraud Transactions</h1>
          <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">Only transactions finalized as fraud by an assigned analyst appear here.</p>
        </div>
        <div className="text-sm text-slate-500 dark:text-slate-400">{lastUpdated ? `Updated ${lastUpdated.toLocaleTimeString()}` : 'Loading…'}</div>
      </div>

      {loadError && <div role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-300">{loadError}</div>}

      <div className="card-surface overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-slate-500 dark:bg-slate-900/60 dark:text-slate-400">
              <tr>
                <th className="px-4 py-3 font-medium">Transaction</th>
                <th className="px-4 py-3 font-medium">Customer</th>
                <th className="px-4 py-3 font-medium">Amount</th>
                <th className="px-4 py-3 font-medium">Location</th>
                <th className="px-4 py-3 font-medium">Fraud reason</th>
                <th className="px-4 py-3 font-medium">Finalized by</th>
                <th className="px-4 py-3 font-medium">Finalized at</th>
                <th className="px-4 py-3 font-medium">Details</th>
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
                    <td className="px-4 py-3">{transaction.country || transaction.location || '—'}</td>
                    <td className="max-w-sm px-4 py-3">{transaction.fraudOutcomeReason || transaction.manualFlagReason || '—'}</td>
                    <td className="px-4 py-3">{transaction.fraudOutcomeByName || '—'}</td>
                    <td className="px-4 py-3">{transaction.fraudOutcomeAt ? new Date(transaction.fraudOutcomeAt).toLocaleString() : '—'}</td>
                    <td className="px-4 py-3">
                      <div className="flex gap-3">
                        <Link to={`/transactions/${encodeURIComponent(id)}`} className="text-blue-500 hover:text-blue-400">Transaction</Link>
                        <Link to={`/investigations/${encodeURIComponent(id)}`} className="text-cyan-500 hover:text-cyan-400">Finding</Link>
                      </div>
                    </td>
                  </tr>
                );
              })}
              {transactions.length === 0 && !loadError && (
                <tr><td colSpan={8} className="px-4 py-8 text-center text-slate-500">No transactions have been confirmed as fraud.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

export default FraudTransactionsPage;
