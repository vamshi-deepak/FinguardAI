import { ArrowLeft } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { claimOrgInvestigation, resolveOrgInvestigation } from '../../services/api/analystApi';
import apiClient, { extractApiError } from '../../services/api/client';
import type { GraphEdge, GraphNode, Investigation, Transaction } from '../../types';

interface InvestigationDetails {
  transaction: Transaction;
  investigation: Investigation | null;
  connected_entities: GraphNode[];
  connected_edges: GraphEdge[];
}

const InvestigationDetailPage = () => {
  const { transactionId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const [details, setDetails] = useState<InvestigationDetails | null>(null);
  const [loadError, setLoadError] = useState('');
  const [actionError, setActionError] = useState('');
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<'Fraud' | 'Not Fraud'>('Fraud');
  const [outcomeReason, setOutcomeReason] = useState('');
  const [showResolution, setShowResolution] = useState(false);

  const refresh = useCallback(async () => {
    if (!transactionId) return;
    try {
      const { data } = await apiClient.get<InvestigationDetails>(
        `/api/investigations/${encodeURIComponent(transactionId)}`,
      );
      setDetails(data);
      setLoadError('');
    } catch (error) {
      setLoadError(extractApiError(error, 'Unable to load this investigation.'));
    }
  }, [transactionId]);

  useEffect(() => {
    void refresh();
    const intervalId = window.setInterval(() => void refresh(), 10000);
    window.addEventListener('focus', refresh);
    return () => {
      window.clearInterval(intervalId);
      window.removeEventListener('focus', refresh);
    };
  }, [refresh]);

  const investigation = details?.investigation;
  const isAssignedToCurrentUser = investigation?.assigned_analyst_id === user?.user_id;
  const isActive = investigation && !['Resolved', 'Closed'].includes(investigation.status);
  const isInvestigating = investigation?.status === 'Investigating';

  const handleClaim = async (takeOver: boolean) => {
    if (!transactionId) return;
    setBusy(true);
    setActionError('');
    try {
      await claimOrgInvestigation(transactionId, takeOver);
      await refresh();
    } catch (error) {
      setActionError(extractApiError(error, 'Unable to assign this investigation.'));
    } finally {
      setBusy(false);
    }
  };

  const handleResolve = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!transactionId) return;
    setBusy(true);
    setActionError('');
    try {
      await resolveOrgInvestigation(transactionId, outcome, outcomeReason.trim());
      if (outcome === 'Fraud') {
        navigate('/fraud-transactions');
      } else {
        navigate('/investigations');
      }
    } catch (error) {
      setActionError(extractApiError(error, 'Unable to complete this investigation.'));
    } finally {
      setBusy(false);
    }
  };

  if (!details && loadError) {
    return (
      <div className="space-y-4">
        <Link to="/investigations" className="inline-flex items-center gap-2 text-sm text-blue-500"><ArrowLeft className="h-4 w-4" /> Back</Link>
        <div role="alert" className="card-surface p-6 text-red-500">{loadError}</div>
      </div>
    );
  }
  if (!details) return <div className="card-surface p-6 text-slate-400">Loading investigation workspace…</div>;

  const { transaction, connected_entities: nodes, connected_edges: edges } = details;
  const transactionKey = transaction.transaction_id || transaction.id;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link to="/investigations" className="inline-flex items-center gap-2 text-sm text-blue-500"><ArrowLeft className="h-4 w-4" /> Back to investigations</Link>
        <div className="flex flex-wrap gap-2">
          {isActive && investigation?.status !== 'Investigating' && (
            <button type="button" disabled={busy} onClick={() => void handleClaim(false)} className="rounded-xl bg-gradient-to-r from-blue-500 to-cyan-500 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">
              {busy ? 'Saving…' : 'Investigate'}
            </button>
          )}
          {isInvestigating && !isAssignedToCurrentUser && (
            <button type="button" disabled={busy} onClick={() => void handleClaim(true)} className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2 text-sm font-medium text-amber-500 disabled:opacity-50">
              {busy ? 'Saving…' : 'Take over investigation'}
            </button>
          )}
          {isInvestigating && isAssignedToCurrentUser && (
            <button type="button" onClick={() => setShowResolution((value) => !value)} className="rounded-xl bg-gradient-to-r from-blue-500 to-cyan-500 px-4 py-2 text-sm font-medium text-white">
              {showResolution ? 'Cancel resolution' : 'Complete investigation'}
            </button>
          )}
        </div>
      </div>

      {loadError && <div role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-300">{loadError}</div>}
      {actionError && <div role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-300">{actionError}</div>}

      {showResolution && (
        <form onSubmit={handleResolve} className="card-surface space-y-4 p-5">
          <h2 className="text-lg font-semibold text-slate-900 dark:text-white">Complete investigation</h2>
          <label className="block text-sm text-slate-600 dark:text-slate-300">
            Finding
            <select value={outcome} onChange={(event) => setOutcome(event.target.value as 'Fraud' | 'Not Fraud')} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white">
              <option value="Fraud">Confirmed fraud</option>
              <option value="Not Fraud">Not fraud</option>
            </select>
          </label>
          <label className="block text-sm text-slate-600 dark:text-slate-300">
            Investigation findings / reason *
            <textarea required minLength={3} maxLength={2000} value={outcomeReason} onChange={(event) => setOutcomeReason(event.target.value)} rows={4} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
          </label>
          <button type="submit" disabled={busy || outcomeReason.trim().length < 3} className="rounded-xl bg-gradient-to-r from-blue-500 to-cyan-500 px-4 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-50">
            {busy ? 'Saving finding…' : 'Save finding'}
          </button>
        </form>
      )}

      <section className="card-surface space-y-4 p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="text-xs uppercase tracking-[0.2em] text-blue-500">Investigation workspace</div>
            <h1 className="mt-2 text-3xl font-semibold text-slate-900 dark:text-white">{transactionKey}</h1>
            <p className="mt-1 text-slate-500 dark:text-slate-400">{transaction.customerName || 'Unknown customer'} · {transaction.merchantName || 'Merchant not recorded'}</p>
          </div>
          <span className="rounded-full bg-cyan-500/10 px-3 py-1.5 text-sm text-cyan-500">{investigation?.status || 'No investigation record'}</span>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-xl border border-slate-200 p-4 dark:border-slate-800"><div className="text-xs text-slate-500">Amount</div><div className="mt-1 font-semibold">{transaction.amount} {transaction.currency}</div></div>
          <div className="rounded-xl border border-slate-200 p-4 dark:border-slate-800"><div className="text-xs text-slate-500">Transaction status</div><div className="mt-1 font-semibold">{transaction.status_label || transaction.status}</div></div>
          <div className="rounded-xl border border-slate-200 p-4 dark:border-slate-800"><div className="text-xs text-slate-500">Fraud status / risk score</div><div className="mt-1 font-semibold">{transaction.fraudStatus} · {transaction.riskScore ?? 'No score'}</div></div>
          <div className="rounded-xl border border-slate-200 p-4 dark:border-slate-800"><div className="text-xs text-slate-500">Assigned analyst</div><div className="mt-1 font-semibold">{investigation?.analyst || 'Unassigned'}</div></div>
        </div>

        <div className="grid gap-3 md:grid-cols-2">
          <div className="rounded-xl border border-amber-500/20 bg-amber-500/5 p-4">
            <h2 className="font-semibold text-slate-900 dark:text-white">Reason for flagging</h2>
            <p className="mt-2 whitespace-pre-wrap text-sm text-slate-600 dark:text-slate-300">{investigation?.reason || transaction.manualFlagReason || 'No manual flag reason was recorded.'}</p>
            {investigation?.flagged_by_name && <p className="mt-2 text-xs text-slate-500">Flagged by {investigation.flagged_by_name}</p>}
          </div>
          <div className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
            <h2 className="font-semibold text-slate-900 dark:text-white">Investigation finding</h2>
            {investigation?.outcome ? (
              <>
                <p className="mt-2 font-medium">{investigation.outcome}</p>
                <p className="mt-1 whitespace-pre-wrap text-sm text-slate-600 dark:text-slate-300">{investigation.outcome_reason}</p>
                <p className="mt-2 text-xs text-slate-500">Resolved by {investigation.resolved_by_name || 'Analyst'} {investigation.resolved_at ? `· ${new Date(investigation.resolved_at).toLocaleString()}` : ''}</p>
              </>
            ) : <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">No final finding has been recorded.</p>}
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {[
            ['Date', transaction.date || transaction.timestamp],
            ['Country / location', transaction.country || transaction.location],
            ['Sender account', transaction.sender_account_id || transaction.accountId],
            ['Receiver account', transaction.receiver_account_id],
            ['Payment method', transaction.payment_method || transaction.channel],
            ['Device', transaction.deviceId || transaction.device_id],
            ['IP address', transaction.ipId || transaction.ip_address],
            ['Customer ID', transaction.customerId],
            ['Merchant ID', transaction.merchantId],
            ['Description', transaction.description],
          ].map(([label, value]) => (
            <div key={label} className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
              <div className="text-xs text-slate-500">{label}</div>
              <div className="mt-1 break-words text-sm font-medium text-slate-800 dark:text-slate-200">{value || '—'}</div>
            </div>
          ))}
        </div>
      </section>

      <section className="card-surface space-y-4 p-5">
        <div>
          <h2 className="text-lg font-semibold text-slate-900 dark:text-white">Connected transaction entities</h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">Connections below come from this organization’s stored graph data.</p>
        </div>
        <div className="grid gap-6 xl:grid-cols-2">
          <div className="space-y-2">
            <h3 className="text-sm font-medium text-slate-700 dark:text-slate-200">Connected entities</h3>
            {nodes.length ? nodes.map((node) => (
              <div key={node.id} className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 p-3 dark:border-slate-800">
                <div><div className="font-medium">{node.label}</div><div className="text-xs text-slate-500">{node.type} · {node.id}</div></div>
                <div className="text-right text-xs text-slate-500">Risk {node.riskScore ?? '—'} · {node.connections} connections</div>
              </div>
            )) : <p className="text-sm text-slate-500">No linked graph entities are recorded for this transaction.</p>}
          </div>
          <div className="space-y-2">
            <h3 className="text-sm font-medium text-slate-700 dark:text-slate-200">Recorded connections</h3>
            {edges.length ? edges.map((edge) => (
              <div key={edge.id} className="rounded-xl border border-slate-200 p-3 text-sm dark:border-slate-800">
                <span className="font-medium">{edge.source}</span> <span className="text-cyan-500">— {edge.type} →</span> <span className="font-medium">{edge.target}</span>
                <span className="ml-2 text-xs text-slate-500">risk {edge.risk ?? '—'}</span>
              </div>
            )) : <p className="text-sm text-slate-500">No graph connections are recorded for this transaction.</p>}
          </div>
        </div>
      </section>
    </div>
  );
};

export default InvestigationDetailPage;
