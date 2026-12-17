import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { claimOrgInvestigation, fetchOrgInvestigations } from '../../services/api/analystApi';
import { extractApiError } from '../../services/api/client';
import type { Investigation } from '../../types';

const InvestigationsPage = () => {
  const [investigations, setInvestigations] = useState<Investigation[]>([]);
  const [loadError, setLoadError] = useState('');
  const [actionError, setActionError] = useState('');
  const [busyTransaction, setBusyTransaction] = useState('');
  const { user } = useAuth();

  const refresh = useCallback(async () => {
    try {
      setInvestigations(await fetchOrgInvestigations());
      setLoadError('');
    } catch (error) {
      setLoadError(extractApiError(error, 'Unable to load organization investigations.'));
    }
  }, []);

  useEffect(() => {
    void refresh();
    const intervalId = window.setInterval(() => void refresh(), 10000);
    window.addEventListener('focus', refresh);
    return () => {
      window.clearInterval(intervalId);
      window.removeEventListener('focus', refresh);
    };
  }, [refresh]);

  const handleClaim = async (item: Investigation) => {
    const transactionId = item.transactionId;
    const takeOver = item.status === 'Investigating' && item.assigned_analyst_id !== user?.user_id;
    setBusyTransaction(transactionId);
    setActionError('');
    try {
      await claimOrgInvestigation(transactionId, takeOver);
      await refresh();
    } catch (error) {
      setActionError(extractApiError(error, 'Unable to assign this investigation.'));
    } finally {
      setBusyTransaction('');
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <div className="text-xs uppercase tracking-[0.2em] text-blue-500">Investigation workflow</div>
        <h1 className="mt-2 text-3xl font-semibold text-slate-900 dark:text-white">Investigations</h1>
        <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">Active flagged transactions for your organization. Changes sync across analysts automatically.</p>
      </div>

      {loadError && <div role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-300">{loadError}</div>}
      {actionError && <div role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-300">{actionError}</div>}

      <div className="card-surface overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-slate-500 dark:bg-slate-900/60 dark:text-slate-400">
              <tr>
                <th className="px-4 py-3 font-medium">Investigation ID</th>
                <th className="px-4 py-3 font-medium">Transaction ID</th>
                <th className="px-4 py-3 font-medium">Customer</th>
                <th className="px-4 py-3 font-medium">Flag reason</th>
                <th className="px-4 py-3 font-medium">Assigned analyst</th>
                <th className="px-4 py-3 font-medium">Risk</th>
                <th className="px-4 py-3 font-medium">Status</th>
                <th className="px-4 py-3 font-medium">Timestamp</th>
                <th className="px-4 py-3 font-medium">Actions</th>
              </tr>
            </thead>
            <tbody>
              {investigations.map((item) => {
                const isAssignedToCurrentUser = item.assigned_analyst_id === user?.user_id;
                const isBeingInvestigated = item.status === 'Investigating';
                return (
                  <tr key={item.id} className="border-t border-slate-200 dark:border-slate-800">
                    <td className="px-4 py-3 font-medium text-blue-500"><Link to={`/investigations/${encodeURIComponent(item.transactionId)}`}>{item.id}</Link></td>
                    <td className="px-4 py-3">{item.transactionId}</td>
                    <td className="px-4 py-3">{item.customer}</td>
                    <td className="max-w-xs px-4 py-3">{item.reason || '—'}</td>
                    <td className="px-4 py-3">{item.analyst || 'Unassigned'}</td>
                    <td className="px-4 py-3">{item.risk ?? '—'}</td>
                    <td className="px-4 py-3"><span className="rounded-full bg-cyan-500/10 px-2 py-1 text-xs text-cyan-500">{item.status}</span></td>
                    <td className="px-4 py-3">{new Date(item.updated_at || item.timestamp).toLocaleString()}</td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-3">
                        <Link to={`/investigations/${encodeURIComponent(item.transactionId)}`} className="text-blue-500 hover:text-blue-400">View</Link>
                        <button
                          type="button"
                          disabled={busyTransaction === item.transactionId || (isBeingInvestigated && isAssignedToCurrentUser)}
                          onClick={() => void handleClaim(item)}
                          className="text-cyan-500 hover:text-cyan-400 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          {busyTransaction === item.transactionId
                            ? 'Saving…'
                            : isBeingInvestigated && isAssignedToCurrentUser
                              ? 'Assigned to you'
                              : isBeingInvestigated
                                ? 'Take over'
                                : 'Investigate'}
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
              {investigations.length === 0 && !loadError && (
                <tr><td colSpan={9} className="px-4 py-8 text-center text-slate-500">No active flagged transactions need investigation.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
      <Link to="/fraud-transactions" className="inline-flex rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-2.5 text-sm font-medium text-red-500 hover:bg-red-500/15">
        View confirmed fraud transactions
      </Link>
    </div>
  );
};

export default InvestigationsPage;
