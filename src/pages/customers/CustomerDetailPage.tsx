import { ArrowLeft, Building2, Globe2, Laptop, ShieldAlert, Smartphone, UserRound } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { fetchOrgCustomerDetail } from '../../services/api/analystApi';
import type { Customer, Transaction } from '../../types';

const CustomerDetailPage = () => {
  const { id } = useParams();
  const [customer, setCustomer] = useState<Customer | null>(null);
  const [relatedTransactions, setRelatedTransactions] = useState<Transaction[]>([]);
  const [accounts, setAccounts] = useState<Array<{ account_id: string; status: string; risk_score: number | null; device_id: string }>>([]);
  const [notFound, setNotFound] = useState(false);

  useEffect(() => {
    if (!id) return;
    fetchOrgCustomerDetail(id)
      .then((res) => {
        setCustomer(res.customer);
        setRelatedTransactions(res.transactions);
        setAccounts(res.accounts);
        setNotFound(false);
      })
      .catch(() => {
        setNotFound(true);
      });
  }, [id]);

  if (notFound) {
    return (
      <div className="space-y-4">
        <Link to="/customers" className="inline-flex items-center gap-2 text-sm text-blue-500"><ArrowLeft className="h-4 w-4" /> Back to customers</Link>
        <div className="card-surface p-6 text-slate-300">Customer not found within your organization.</div>
      </div>
    );
  }

  if (!customer) {
    return <div className="card-surface p-6 text-slate-400">Loading customer profile...</div>;
  }

  const devices = Array.from(new Set(accounts.map((a) => a.device_id).filter(Boolean)));

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-3">
        <Link to="/customers" className="inline-flex items-center gap-2 text-sm text-blue-500"><ArrowLeft className="h-4 w-4" /> Back to customers</Link>
        <Link to={`/transactions?customer_id=${encodeURIComponent(customer.id)}`} className="rounded-xl bg-gradient-to-r from-blue-500 to-cyan-500 px-4 py-2 text-sm font-medium text-white">View all transactions</Link>
      </div>

      <div className="card-surface p-6">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <div className="text-xs uppercase tracking-[0.22em] text-blue-500">Customer profile</div>
            <h1 className="mt-2 text-3xl font-semibold text-slate-900 dark:text-white">{customer.name}</h1>
          </div>
          <div className="rounded-2xl border border-blue-500/20 bg-blue-500/10 px-4 py-3 text-sm text-blue-600 dark:text-blue-300">Risk score: {customer.riskScore ?? 'Not analyzed'}</div>
        </div>

        <div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400"><UserRound className="h-4 w-4 text-blue-500" /> Customer ID</div><div className="mt-2 font-semibold">{customer.id}</div></div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400"><Building2 className="h-4 w-4 text-emerald-500" /> Account number</div><div className="mt-2 font-semibold">{customer.accountNumber || '—'}</div></div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400"><Globe2 className="h-4 w-4 text-cyan-500" /> Country</div><div className="mt-2 font-semibold">{customer.country}</div></div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400"><Building2 className="h-4 w-4 text-emerald-500" /> Account status</div><div className="mt-2 font-semibold">{customer.status}</div></div>
          <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800"><div className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400"><ShieldAlert className="h-4 w-4 text-amber-500" /> Fraud history</div><div className="mt-2 font-semibold">{customer.fraudCases} cases</div></div>
        </div>
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        <div className="card-surface p-5">
          <h3 className="mb-4 text-lg font-semibold text-slate-900 dark:text-white">Previous transactions</h3>
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="text-slate-500 dark:text-slate-400">
                <tr>
                  <th className="py-2 pr-4 font-medium">ID</th>
                  <th className="py-2 pr-4 font-medium">Merchant</th>
                  <th className="py-2 pr-4 font-medium">Amount</th>
                  <th className="py-2 pr-4 font-medium">Risk</th>
                </tr>
              </thead>
              <tbody>
                {relatedTransactions.map((transaction) => (
                  <tr key={transaction.id} className="border-t border-slate-200 dark:border-slate-800">
                    <td className="py-2 pr-4 font-medium text-blue-500"><Link to={`/transactions/${transaction.id}`}>{transaction.id}</Link></td>
                    <td className="py-2 pr-4">{transaction.merchantName}</td>
                    <td className="py-2 pr-4">{transaction.amount.toLocaleString()}</td>
                    <td className="py-2 pr-4">{transaction.riskScore ?? '—'}</td>
                  </tr>
                ))}
                {relatedTransactions.length === 0 && (
                  <tr><td colSpan={4} className="py-4 text-slate-500">No transactions recorded for this customer yet.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        <div className="space-y-6">
          <div className="card-surface p-5">
            <h3 className="mb-4 text-lg font-semibold text-slate-900 dark:text-white">Connected accounts</h3>
            <div className="space-y-2 text-sm">
              {accounts.map((acc) => (
                <div key={acc.account_id} className="flex items-center justify-between rounded-xl bg-slate-50 px-3 py-2 dark:bg-slate-900/60">
                  <span>Account {acc.account_id}</span>
                  <span className="text-blue-500">{acc.status}</span>
                </div>
              ))}
            </div>
          </div>

          <div className="card-surface p-5">
            <h3 className="mb-4 text-lg font-semibold text-slate-900 dark:text-white">Connected devices</h3>
            <div className="space-y-2 text-sm">
              {devices.map((dev, idx) => (
                <div key={dev} className="flex items-center gap-2 rounded-xl bg-slate-50 px-3 py-2 dark:bg-slate-900/60">
                  {idx % 2 === 0 ? <Smartphone className="h-4 w-4 text-cyan-500" /> : <Laptop className="h-4 w-4 text-violet-500" />}
                  {dev}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

export default CustomerDetailPage;
