import { ArrowLeft, Building2, CreditCard, Globe2, ShieldAlert, Smartphone, UserCircle2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { fetchOrgTransactionById } from '../../services/api/analystApi';
import type { Transaction } from '../../types';
import { formatCurrency, formatDate } from '../../utils/formatters';

const TransactionDetailPage = () => {
  const { id } = useParams();
  const [transaction, setTransaction] = useState<Transaction | null>(null);
  const [notFound, setNotFound] = useState(false);

  useEffect(() => {
    if (!id) return;
    fetchOrgTransactionById(id)
      .then((tx) => {
        setTransaction(tx);
        setNotFound(false);
      })
      .catch(() => {
        setTransaction(null);
        setNotFound(true);
      });
  }, [id]);

  if (notFound) {
    return (
      <div className="space-y-4">
        <Link to="/transactions" className="inline-flex items-center gap-2 text-sm text-blue-500"><ArrowLeft className="h-4 w-4" /> Back</Link>
        <div className="card-surface p-6 text-slate-300">Transaction not found within your organization.</div>
      </div>
    );
  }

  if (!transaction) {
    return <div className="card-surface p-6 text-slate-400">Loading transaction details...</div>;
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Link to="/transactions" className="inline-flex items-center gap-2 text-sm text-blue-500"><ArrowLeft className="h-4 w-4" /> Back</Link>
        </div>
        {transaction.fraudStatus === 'Not analyzed'
          ? <span className="rounded-xl border border-slate-200 px-4 py-2 text-sm text-slate-500 dark:border-slate-700">Fraud analysis not run</span>
          : <Link to={`/investigations/${transaction.id}`} className="rounded-xl bg-gradient-to-r from-blue-500 to-cyan-500 px-4 py-2 text-sm font-medium text-white shadow-lg shadow-blue-500/20">Investigate Transaction</Link>}
      </div>

      <div className="card-surface p-6">
        <div className="flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <div className="text-xs uppercase tracking-[0.2em] text-blue-500">Transaction overview</div>
            <h1 className="mt-2 text-3xl font-semibold text-slate-900 dark:text-white">{transaction.id}</h1>
          </div>
          <div className="rounded-2xl border border-slate-500/20 bg-slate-500/10 px-4 py-3 text-sm text-slate-600 dark:text-slate-300">
            {transaction.fraudStatus === 'Not analyzed'
              ? 'Fraud analysis has not been run for this transaction.'
              : `${transaction.fraudStatus} • Risk Score ${transaction.riskScore ?? '—'}`}
          </div>
        </div>

        <div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
            <div className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400"><UserCircle2 className="h-4 w-4 text-blue-500" /> Customer</div>
            {transaction.customerId ? (
              <Link to={`/customers/${encodeURIComponent(transaction.customerId)}`} className="mt-2 block font-semibold text-blue-500 hover:text-blue-400">
                {transaction.customerName || 'Unknown customer'}
              </Link>
            ) : (
              <div className="mt-2 font-semibold">{transaction.customerName || 'Unknown customer'}</div>
            )}
            <div className="text-xs text-slate-500">{transaction.customerId || '—'}</div>
          </div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
            <div className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400"><Building2 className="h-4 w-4 text-cyan-500" /> Merchant</div>
            <div className="mt-2 font-semibold">{transaction.merchantName}</div>
            <div className="text-xs text-slate-500">{transaction.merchantId}</div>
          </div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
            <div className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400"><CreditCard className="h-4 w-4 text-emerald-500" /> Amount</div>
            <div className="mt-2 font-semibold">{formatCurrency(transaction.amount, transaction.currency)}</div>
            <div className="text-xs text-slate-500">{transaction.currency}</div>
          </div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
            <div className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400"><ShieldAlert className="h-4 w-4 text-amber-500" /> Probability</div>
            <div className="mt-2 font-semibold">{transaction.fraudProbability == null ? '—' : `${(transaction.fraudProbability * 100).toFixed(0)}%`}</div>
            <div className="text-xs text-slate-500">Risk {transaction.riskScore == null ? '—' : `${transaction.riskScore}/100`}</div>
          </div>
        </div>

        <div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="text-xs text-slate-500 dark:text-slate-400">Transaction status</div><div className="mt-2 font-medium">{transaction.status_label || transaction.status}</div></div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="text-xs text-slate-500 dark:text-slate-400">Date</div><div className="mt-2 font-medium">{formatDate(transaction.date)}</div></div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="text-xs text-slate-500 dark:text-slate-400">Country</div><div className="mt-2 font-medium">{transaction.country}</div></div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="text-xs text-slate-500 dark:text-slate-400">Sender / source</div><div className="mt-2 font-medium">{transaction.sender_account_id || transaction.accountId || '—'}</div></div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="text-xs text-slate-500 dark:text-slate-400">Receiver / destination</div><div className="mt-2 font-medium">{transaction.receiver_account_id || '—'}</div></div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="text-xs text-slate-500 dark:text-slate-400">Device</div><div className="mt-2 flex items-center gap-2 font-medium"><Smartphone className="h-4 w-4 text-blue-500" /> {transaction.deviceId || '—'}</div></div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="text-xs text-slate-500 dark:text-slate-400">IP Address</div><div className="mt-2 flex items-center gap-2 font-medium"><Globe2 className="h-4 w-4 text-purple-500" /> {transaction.ipId || '—'}</div></div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="text-xs text-slate-500 dark:text-slate-400">Transaction type</div><div className="mt-2 font-medium">{transaction.transactionType || transaction.channel || '—'}</div></div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="text-xs text-slate-500 dark:text-slate-400">Payment method</div><div className="mt-2 font-medium">{transaction.payment_method || '—'}</div></div>
          {transaction.description && <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800 md:col-span-2"><div className="text-xs text-slate-500 dark:text-slate-400">Description</div><div className="mt-2 font-medium">{transaction.description}</div></div>}
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="text-xs text-slate-500 dark:text-slate-400">Fraud status</div><div className="mt-2 font-medium">{transaction.fraudStatus}</div></div>
        </div>
      </div>
    </div>
  );
};

export default TransactionDetailPage;
