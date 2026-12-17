import { FileText, Flag, Plus, RotateCcw, Search, Upload, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  createOrgTransaction,
  flagOrgTransaction,
  fetchOrgTransactions,
  type NewOrgTransaction,
  type OrgTransactionFilters,
} from '../../services/api/analystApi';
import {
  retryBulkTransactionAnalysis,
  uploadBulkTransactions,
  type BulkTransactionBatch,
} from '../../services/api/bulkTransactionsApi';
import { extractApiError } from '../../services/api/client';
import type { Transaction, TransactionStatus } from '../../types';
import { formatCurrency, formatDate } from '../../utils/formatters';

const pageSize = 25;

interface TransactionForm {
  transaction_id: string;
  amount: string;
  currency: Transaction['currency'];
  transaction_type: string;
  sender_account_id: string;
  receiver_account_id: string;
  customer_name: string;
  status: TransactionStatus;
  transaction_datetime: string;
  location: string;
  merchant_name: string;
  payment_method: string;
  ip_address: string;
  device_info: string;
  description: string;
}

const localDateTimeValue = () => {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};

const newTransactionForm = (): TransactionForm => ({
  transaction_id: '',
  amount: '',
  currency: 'USD',
  transaction_type: '',
  sender_account_id: '',
  receiver_account_id: '',
  customer_name: '',
  status: 'Pending',
  transaction_datetime: localDateTimeValue(),
  location: '',
  merchant_name: '',
  payment_method: '',
  ip_address: '',
  device_info: '',
  description: '',
});

const TransactionsPage = () => {
  const [searchParams] = useSearchParams();
  const customerIdFilter = searchParams.get('customer_id') || '';
  const [query, setQuery] = useState('');
  const [selectedCountry, setSelectedCountry] = useState('All');
  const [transactionType, setTransactionType] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [minAmount, setMinAmount] = useState('');
  const [maxAmount, setMaxAmount] = useState('');
  const [sortBy, setSortBy] = useState<'date' | 'amount'>('date');
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc');
  const [page, setPage] = useState(1);
  const [pageCount, setPageCount] = useState(0);
  const [total, setTotal] = useState(0);
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [successMessage, setSuccessMessage] = useState('');
  const [modalOpen, setModalOpen] = useState(false);
  const [form, setForm] = useState<TransactionForm>(newTransactionForm);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const [bulkFile, setBulkFile] = useState<File | null>(null);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkError, setBulkError] = useState('');
  const [bulkBatch, setBulkBatch] = useState<BulkTransactionBatch | null>(null);
  const [flagTarget, setFlagTarget] = useState<Transaction | null>(null);
  const [flagReason, setFlagReason] = useState('');
  const [flagError, setFlagError] = useState('');
  const [flagBusy, setFlagBusy] = useState(false);

  const filterParams: Omit<OrgTransactionFilters, 'page'> = {
    search: query,
    customer_id: customerIdFilter,
    country: selectedCountry,
    transaction_type: transactionType,
    date_from: dateFrom,
    date_to: dateTo,
    min_amount: minAmount === '' ? undefined : Number(minAmount),
    max_amount: maxAmount === '' ? undefined : Number(maxAmount),
    sort_by: sortBy,
    sort_order: sortOrder,
    page_size: pageSize,
  };

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadError('');
    fetchOrgTransactions({ ...filterParams, page })
      .then((result) => {
        if (!active) return;
        setTransactions(result.transactions);
        setTotal(result.total);
        setPageCount(result.pages);
      })
      .catch((error: unknown) => {
        if (active) {
          setTransactions([]);
          setLoadError(extractApiError(error, 'Unable to load transactions.'));
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [
    query,
    selectedCountry,
    transactionType,
    customerIdFilter,
    dateFrom,
    dateTo,
    minAmount,
    maxAmount,
    sortBy,
    sortOrder,
    page,
  ]);

  const setFilterAndFirstPage = (update: () => void) => {
    update();
    setPage(1);
  };

  const updateForm = <K extends keyof TransactionForm>(key: K, value: TransactionForm[K]) => {
    setForm((current) => ({ ...current, [key]: value }));
    setSaveError('');
  };

  const handleCreateTransaction = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSaveError('');
    const amount = Number(form.amount);
    if (!Number.isFinite(amount) || amount <= 0) {
      setSaveError('Enter a transaction amount greater than zero.');
      return;
    }
    const transactionDate = new Date(form.transaction_datetime);
    if (!Number.isFinite(transactionDate.getTime())) {
      setSaveError('Enter a valid transaction date and time.');
      return;
    }

    const payload: NewOrgTransaction = {
      ...form,
      transaction_id: form.transaction_id.trim(),
      amount,
      transaction_type: form.transaction_type.trim(),
      sender_account_id: form.sender_account_id.trim(),
      receiver_account_id: form.receiver_account_id.trim(),
      customer_name: form.customer_name.trim(),
      transaction_datetime: transactionDate.toISOString(),
      location: form.location.trim(),
      merchant_name: form.merchant_name.trim(),
      payment_method: form.payment_method.trim(),
      ip_address: form.ip_address.trim(),
      device_info: form.device_info.trim(),
      description: form.description.trim(),
    };

    setSaving(true);
    try {
      await createOrgTransaction(payload);
      setSuccessMessage(`Transaction ${payload.transaction_id} was added.`);
      setModalOpen(false);
      setForm(newTransactionForm());
      setPage(1);
      fetchOrgTransactions({ ...filterParams, page: 1 })
        .then((result) => {
          setTransactions(result.transactions);
          setTotal(result.total);
          setPageCount(result.pages);
        })
        .catch((error: unknown) => {
          setLoadError(`Transaction saved, but the list could not be refreshed: ${extractApiError(error)}`);
        });
    } catch (error) {
      setSaveError(extractApiError(error, 'Unable to add this transaction.'));
    } finally {
      setSaving(false);
    }
  };

  const handleBulkUpload = async () => {
    if (!bulkFile) {
      setBulkError('Choose a CSV file to upload.');
      return;
    }
    if (bulkFile.size > 2 * 1024 * 1024) {
      setBulkError('CSV files must be 2 MB or smaller.');
      return;
    }
    setBulkBusy(true);
    setBulkError('');
    setBulkBatch(null);
    try {
      const batch = await uploadBulkTransactions(bulkFile);
      setBulkBatch(batch);
      setPage(1);
      try {
        const refreshed = await fetchOrgTransactions({ ...filterParams, page: 1 });
        setTransactions(refreshed.transactions);
        setTotal(refreshed.total);
        setPageCount(refreshed.pages);
        setLoadError('');
      } catch (error) {
        setLoadError(`CSV batch processed, but the transaction list could not be refreshed: ${extractApiError(error)}`);
      }
    } catch (error) {
      setBulkError(extractApiError(error, 'Unable to process this CSV file.'));
    } finally {
      setBulkBusy(false);
    }
  };

  const handleRetryBulkAnalysis = async () => {
    if (!bulkBatch) return;
    setBulkBusy(true);
    setBulkError('');
    try {
      const batch = await retryBulkTransactionAnalysis(bulkBatch.batch_id);
      setBulkBatch(batch);
      try {
        const refreshed = await fetchOrgTransactions({ ...filterParams, page });
        setTransactions(refreshed.transactions);
        setTotal(refreshed.total);
        setPageCount(refreshed.pages);
        setLoadError('');
      } catch (error) {
        setLoadError(`Analysis retry completed, but the transaction list could not be refreshed: ${extractApiError(error)}`);
      }
    } catch (error) {
      setBulkError(extractApiError(error, 'Unable to retry batch analysis.'));
    } finally {
      setBulkBusy(false);
    }
  };

  const handleFlagTransaction = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!flagTarget) return;
    const transactionId = flagTarget.transaction_id || flagTarget.id;
    setFlagBusy(true);
    setFlagError('');
    try {
      const result = await flagOrgTransaction(transactionId, flagReason.trim());
      setTransactions((current) => current.map((item) => (
        (item.transaction_id || item.id) === transactionId ? result.transaction : item
      )));
      setFlagTarget(null);
      setFlagReason('');
      setSuccessMessage(`Transaction ${transactionId} was flagged and added to investigations. Organization analysts were alerted.`);
    } catch (error) {
      setFlagError(extractApiError(error, 'Unable to flag this transaction.'));
    } finally {
      setFlagBusy(false);
    }
  };

  const openModal = () => {
    setSaveError('');
    setForm(newTransactionForm());
    setModalOpen(true);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
        <div>
          <div className="text-xs uppercase tracking-[0.2em] text-blue-500">Payment intelligence</div>
          <h1 className="mt-2 text-3xl font-semibold text-slate-900 dark:text-white">Transactions</h1>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
            Flagged on this page: {transactions.filter((transaction) => transaction.fraudStatus !== 'Legitimate' && transaction.fraudStatus !== 'Not analyzed').length}
          </div>
          <button
            type="button"
            onClick={openModal}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-blue-500 to-cyan-500 px-4 py-2.5 text-sm font-medium text-white shadow-lg shadow-blue-500/20 transition hover:brightness-110"
          >
            <Plus className="h-4 w-4" />
            Add Transaction
          </button>
        </div>
      </div>

      {successMessage && (
        <div role="status" className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-700 dark:text-emerald-300">
          {successMessage}
        </div>
      )}
      <section className="card-surface space-y-4 p-4" aria-labelledby="bulk-upload-title">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <h2 id="bulk-upload-title" className="text-lg font-semibold text-slate-900 dark:text-white">Bulk Upload CSV</h2>
            <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
              Import up to 500 transactions per file. Each row is checked and analyzed with the available deterministic rules.
            </p>
          </div>
          <span className="inline-flex items-center gap-2 rounded-lg bg-blue-500/10 px-3 py-2 text-xs text-blue-600 dark:text-blue-300">
            <FileText className="h-4 w-4" /> CSV · 2 MB max
          </span>
        </div>
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
          <label className="flex-1 text-sm text-slate-600 dark:text-slate-300">
            Choose transaction file
            <input
              type="file"
              accept=".csv,text/csv"
              onChange={(event) => {
                setBulkFile(event.target.files?.[0] ?? null);
                setBulkError('');
                setBulkBatch(null);
              }}
              className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700 file:mr-3 file:rounded-lg file:border-0 file:bg-blue-500/10 file:px-3 file:py-1.5 file:text-blue-600 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
              aria-label="Choose CSV file"
            />
          </label>
          <button
            type="button"
            onClick={handleBulkUpload}
            disabled={bulkBusy || !bulkFile}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-blue-500 to-cyan-500 px-4 py-2.5 text-sm font-medium text-white shadow-lg shadow-blue-500/20 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Upload className="h-4 w-4" />
            {bulkBusy ? 'Processing…' : 'Upload & Analyze'}
          </button>
        </div>
        <p className="text-xs text-slate-500 dark:text-slate-400">
          Required headers: transaction_id, amount, currency, transaction_type, sender_account_id, receiver_account_id, customer_name, transaction_datetime, location. Optional: status, merchant_name, payment_method, ip_address, device_info, description.
        </p>
        {bulkError && <p role="alert" className="rounded-lg bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-300">{bulkError}</p>}
        {bulkBatch && (
          <div className="space-y-3 rounded-xl border border-slate-200 p-3 dark:border-slate-700">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div role="status" className="text-sm text-slate-700 dark:text-slate-200">
                Batch {bulkBatch.batch_id.slice(0, 8)} · {bulkBatch.imported_count} imported · {bulkBatch.invalid_count} invalid · {bulkBatch.duplicate_count} duplicate · {bulkBatch.analysis_completed_count} analyzed
                {bulkBatch.analysis_unavailable_count > 0 && ` · ${bulkBatch.analysis_unavailable_count} analysis unavailable`}
              </div>
              {bulkBatch.analysis_unavailable_count > 0 && (
                <button
                  type="button"
                  onClick={handleRetryBulkAnalysis}
                  disabled={bulkBusy}
                  className="inline-flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200"
                >
                  <RotateCcw className="h-3.5 w-3.5" /> Retry analysis
                </button>
              )}
            </div>
            {bulkBatch.results.length > 0 && (
              <div className="max-h-64 overflow-auto">
                <table className="min-w-full text-left text-xs">
                  <thead className="sticky top-0 bg-slate-50 text-slate-500 dark:bg-slate-900 dark:text-slate-400">
                    <tr>
                      <th className="px-2 py-2">Row</th>
                      <th className="px-2 py-2">Transaction ID</th>
                      <th className="px-2 py-2">Result</th>
                      <th className="px-2 py-2">Analysis / details</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bulkBatch.results.map((result) => (
                      <tr key={`${result.row_number}-${result.transaction_id || 'row'}`} className="border-t border-slate-200 dark:border-slate-800">
                        <td className="px-2 py-2">{result.row_number}</td>
                        <td className="px-2 py-2">{result.transaction_id || '—'}</td>
                        <td className="px-2 py-2">{result.status.replace(/_/g, ' ')}</td>
                        <td className="px-2 py-2">
                          {result.analysis
                            ? `${result.analysis.engine}: ${result.analysis.severity} (${result.analysis.risk_score})`
                            : result.message || '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </section>
      {loadError && (
        <div role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-300">
          {loadError}
        </div>
      )}
      {customerIdFilter && (
        <div className="flex items-center justify-between gap-3 rounded-xl border border-blue-500/30 bg-blue-500/10 px-4 py-3 text-sm text-blue-700 dark:text-blue-300">
          <span>Showing transactions for customer {customerIdFilter}</span>
          <Link to="/transactions" className="font-medium underline">Clear customer filter</Link>
        </div>
      )}

      <div className="card-surface space-y-3 p-4">
        <div className="flex flex-col gap-3 lg:flex-row">
          <div className="flex flex-1 items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-700 dark:bg-slate-950">
            <Search className="h-4 w-4 text-slate-400" />
            <input
              value={query}
              onChange={(event) => setFilterAndFirstPage(() => setQuery(event.target.value))}
              placeholder="Search by transaction ID, account, customer or merchant"
              className="w-full bg-transparent text-sm outline-none placeholder:text-slate-400"
              aria-label="Search transactions"
            />
          </div>
          <select
            value={selectedCountry}
            onChange={(event) => setFilterAndFirstPage(() => setSelectedCountry(event.target.value))}
            className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700 outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
            aria-label="Filter by location"
          >
            <option>All</option>
            <option>India</option>
            <option>USA</option>
            <option>UAE</option>
            <option>Germany</option>
            <option>UK</option>
            <option>Singapore</option>
            <option>Canada</option>
          </select>
          <input
            value={transactionType}
            onChange={(event) => setFilterAndFirstPage(() => setTransactionType(event.target.value))}
            placeholder="Transaction type"
            className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm outline-none dark:border-slate-700 dark:bg-slate-950"
            aria-label="Filter by transaction type"
          />
          <select
            value={`${sortBy}:${sortOrder}`}
            onChange={(event) => {
              const [by, order] = event.target.value.split(':') as ['date' | 'amount', 'asc' | 'desc'];
              setFilterAndFirstPage(() => {
                setSortBy(by);
                setSortOrder(order);
              });
            }}
            className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm outline-none dark:border-slate-700 dark:bg-slate-950"
            aria-label="Sort transactions"
          >
            <option value="date:desc">Newest first</option>
            <option value="date:asc">Oldest first</option>
            <option value="amount:desc">Amount high to low</option>
            <option value="amount:asc">Amount low to high</option>
          </select>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="text-xs text-slate-500 dark:text-slate-400">
            From date
            <input type="date" value={dateFrom} onChange={(event) => setFilterAndFirstPage(() => setDateFrom(event.target.value))} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200" />
          </label>
          <label className="text-xs text-slate-500 dark:text-slate-400">
            To date
            <input type="date" value={dateTo} onChange={(event) => setFilterAndFirstPage(() => setDateTo(event.target.value))} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200" />
          </label>
          <label className="text-xs text-slate-500 dark:text-slate-400">
            Minimum amount
            <input type="number" min="0" step="any" value={minAmount} onChange={(event) => setFilterAndFirstPage(() => setMinAmount(event.target.value))} placeholder="No minimum" className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200" />
          </label>
          <label className="text-xs text-slate-500 dark:text-slate-400">
            Maximum amount
            <input type="number" min="0" step="any" value={maxAmount} onChange={(event) => setFilterAndFirstPage(() => setMaxAmount(event.target.value))} placeholder="No maximum" className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200" />
          </label>
        </div>
      </div>

      <div className="card-surface overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-slate-500 dark:bg-slate-900/60 dark:text-slate-400">
              <tr>
                <th className="px-4 py-3 font-medium">Transaction ID</th>
                <th className="px-4 py-3 font-medium">Accounts</th>
                <th className="px-4 py-3 font-medium">Type / Merchant</th>
                <th className="px-4 py-3 font-medium">Amount</th>
                <th className="px-4 py-3 font-medium">Date</th>
                <th className="px-4 py-3 font-medium">Location</th>
                <th className="px-4 py-3 font-medium">Risk</th>
                <th className="px-4 py-3 font-medium">Probability</th>
                <th className="px-4 py-3 font-medium">Status</th>
                <th className="px-4 py-3 font-medium">Actions</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={10} className="px-4 py-8 text-center text-slate-500">Loading transactions…</td></tr>
              ) : transactions.length === 0 ? (
                <tr><td colSpan={10} className="px-4 py-8 text-center text-slate-500">No transactions match these filters.</td></tr>
              ) : transactions.map((transaction) => {
                const id = transaction.id || transaction.transaction_id;
                return (
                  <tr key={id} className="border-t border-slate-200 dark:border-slate-800">
                    <td className="px-4 py-3 font-medium text-slate-800 dark:text-slate-100">
                      <div className="flex items-center gap-2">
                        <span>{id}</span>
                        <button
                          type="button"
                          title={transaction.manualFlagReason && transaction.fraudOutcome !== 'Not Fraud' ? 'Already in the investigation workflow' : 'Flag as suspected fraud'}
                          aria-label={`Flag transaction ${id} as suspected fraud`}
                          disabled={Boolean(transaction.manualFlagReason && transaction.fraudOutcome !== 'Not Fraud')}
                          onClick={() => {
                            setFlagTarget(transaction);
                            setFlagReason('');
                            setFlagError('');
                          }}
                          className="rounded-md p-1 text-amber-500 transition hover:bg-amber-500/10 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          <Flag className="h-4 w-4" fill={transaction.manualFlagReason ? 'currentColor' : 'none'} />
                        </button>
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div>{transaction.sender_account_id || transaction.customerName || transaction.accountId}</div>
                      {transaction.receiver_account_id && <div className="text-xs text-slate-500">To: {transaction.receiver_account_id}</div>}
                    </td>
                    <td className="px-4 py-3">
                      <div>{transaction.transactionType || transaction.channel || '—'}</div>
                      <div className="text-xs text-slate-500">{transaction.merchantName || '—'}</div>
                    </td>
                    <td className="px-4 py-3">{formatCurrency(transaction.amount, transaction.currency)}</td>
                    <td className="px-4 py-3">{formatDate(transaction.date)}</td>
                    <td className="px-4 py-3">{transaction.country || '—'}</td>
                    <td className="px-4 py-3">{transaction.riskScore ?? '—'}</td>
                    <td className="px-4 py-3">{transaction.fraudProbability == null ? '—' : `${(transaction.fraudProbability * 100).toFixed(0)}%`}</td>
                    <td className="px-4 py-3">
                      <span className="rounded-full bg-slate-500/10 px-2 py-1 text-xs text-slate-600 dark:text-slate-300">{transaction.fraudStatus}</span>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-3">
                        <Link to={`/transactions/${id}`} className="text-blue-500 hover:text-blue-400">View</Link>
                        {transaction.fraudStatus === 'Not analyzed'
                          ? <span className="text-slate-400">Not analyzed</span>
                          : <Link to={`/investigations/${id}`} className="text-cyan-500 hover:text-cyan-400">Investigate</Link>}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="flex flex-col gap-3 border-t border-slate-200 px-4 py-3 text-sm text-slate-500 dark:border-slate-800 sm:flex-row sm:items-center sm:justify-between">
          <span>{total} transaction{total === 1 ? '' : 's'} · Page {page} of {Math.max(pageCount, 1)}</span>
          <div className="flex gap-2">
            <button type="button" onClick={() => setPage(1)} disabled={page <= 1 || loading} className="rounded-lg border border-slate-200 px-3 py-1.5 disabled:opacity-40 dark:border-slate-700">First</button>
            <button type="button" onClick={() => setPage((value) => Math.max(1, value - 1))} disabled={page <= 1 || loading} className="rounded-lg border border-slate-200 px-3 py-1.5 disabled:opacity-40 dark:border-slate-700">Previous</button>
            <button type="button" onClick={() => setPage((value) => Math.min(pageCount, value + 1))} disabled={page >= pageCount || loading} className="rounded-lg border border-slate-200 px-3 py-1.5 disabled:opacity-40 dark:border-slate-700">Next</button>
            <button type="button" onClick={() => setPage(pageCount)} disabled={page >= pageCount || loading} className="rounded-lg border border-slate-200 px-3 py-1.5 disabled:opacity-40 dark:border-slate-700">Last</button>
          </div>
        </div>
      </div>

      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-3 backdrop-blur-sm sm:p-6">
          <section role="dialog" aria-modal="true" aria-labelledby="add-transaction-title" className="max-h-[95vh] w-full max-w-3xl overflow-y-auto rounded-2xl border border-slate-200 bg-white p-5 shadow-2xl dark:border-slate-700 dark:bg-slate-900 sm:p-7">
            <div className="mb-5 flex items-start justify-between gap-4">
              <div>
                <h2 id="add-transaction-title" className="text-xl font-semibold text-slate-900 dark:text-white">Add Transaction</h2>
                <p className="mt-1 text-sm text-slate-500">The transaction will be associated with your organization.</p>
              </div>
              <button type="button" onClick={() => setModalOpen(false)} disabled={saving} aria-label="Close form" className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 disabled:opacity-50 dark:hover:bg-slate-800"><X className="h-5 w-5" /></button>
            </div>
            <form onSubmit={handleCreateTransaction} className="space-y-5">
              <div className="grid gap-4 sm:grid-cols-2">
                <label className="text-sm text-slate-600 dark:text-slate-300">Transaction ID *
                  <input required maxLength={128} value={form.transaction_id} onChange={(event) => updateForm('transaction_id', event.target.value)} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
                </label>
                <label className="text-sm text-slate-600 dark:text-slate-300">Transaction type *
                  <input required minLength={2} maxLength={64} value={form.transaction_type} onChange={(event) => updateForm('transaction_type', event.target.value)} placeholder="e.g. Transfer, Purchase" className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
                </label>
                <label className="text-sm text-slate-600 dark:text-slate-300">Amount *
                  <input required type="number" min="0.01" step="any" value={form.amount} onChange={(event) => updateForm('amount', event.target.value)} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
                </label>
                <label className="text-sm text-slate-600 dark:text-slate-300">Currency *
                  <select value={form.currency} onChange={(event) => updateForm('currency', event.target.value as Transaction['currency'])} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white">
                    {(['INR', 'USD', 'EUR', 'GBP', 'AED'] as const).map((currency) => <option key={currency}>{currency}</option>)}
                  </select>
                </label>
                <label className="text-sm text-slate-600 dark:text-slate-300">Customer account number / sender account ID *
                  <input required maxLength={128} value={form.sender_account_id} onChange={(event) => updateForm('sender_account_id', event.target.value)} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
                  <span className="mt-1 block text-xs text-slate-500">This is saved as the customer’s account number.</span>
                </label>
                <label className="text-sm text-slate-600 dark:text-slate-300">Receiver / destination account ID *
                  <input required maxLength={128} value={form.receiver_account_id} onChange={(event) => updateForm('receiver_account_id', event.target.value)} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
                </label>
                <label className="text-sm text-slate-600 dark:text-slate-300">Customer name *
                  <input required minLength={2} maxLength={160} value={form.customer_name} onChange={(event) => updateForm('customer_name', event.target.value)} placeholder="Customer's full name" className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
                </label>
                <label className="text-sm text-slate-600 dark:text-slate-300">Transaction status *
                  <select required value={form.status} onChange={(event) => updateForm('status', event.target.value as TransactionStatus)} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white">
                    {(['Pending', 'Flagged', 'Reviewed', 'Cleared'] as const).map((status) => <option key={status} value={status}>{status}</option>)}
                  </select>
                </label>
                <label className="text-sm text-slate-600 dark:text-slate-300">Transaction date and time *
                  <input required type="datetime-local" value={form.transaction_datetime} onChange={(event) => updateForm('transaction_datetime', event.target.value)} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
                </label>
                <label className="text-sm text-slate-600 dark:text-slate-300">Location *
                  <input required maxLength={160} value={form.location} onChange={(event) => updateForm('location', event.target.value)} placeholder="City, country or region" className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
                </label>
                <label className="text-sm text-slate-600 dark:text-slate-300">Merchant name
                  <input maxLength={160} value={form.merchant_name} onChange={(event) => updateForm('merchant_name', event.target.value)} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
                </label>
                <label className="text-sm text-slate-600 dark:text-slate-300">Payment method
                  <input maxLength={80} value={form.payment_method} onChange={(event) => updateForm('payment_method', event.target.value)} placeholder="e.g. Card, ACH, Wire" className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
                </label>
                <label className="text-sm text-slate-600 dark:text-slate-300">IP address
                  <input maxLength={64} value={form.ip_address} onChange={(event) => updateForm('ip_address', event.target.value)} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
                </label>
                <label className="text-sm text-slate-600 dark:text-slate-300">Device information
                  <input maxLength={200} value={form.device_info} onChange={(event) => updateForm('device_info', event.target.value)} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
                </label>
                <label className="text-sm text-slate-600 dark:text-slate-300 sm:col-span-2">Description
                  <textarea maxLength={1000} rows={3} value={form.description} onChange={(event) => updateForm('description', event.target.value)} className="mt-1 block w-full resize-y rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
                </label>
              </div>
              {saveError && <p role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-300">{saveError}</p>}
              <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
                <button type="button" onClick={() => setModalOpen(false)} disabled={saving} className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200">Cancel</button>
                <button type="submit" disabled={saving} className="inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-blue-500 to-cyan-500 px-5 py-2.5 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-60">
                  {saving ? 'Saving transaction…' : 'Save transaction'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
      {flagTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-3 backdrop-blur-sm sm:p-6">
          <section role="dialog" aria-modal="true" aria-labelledby="flag-transaction-title" className="w-full max-w-xl rounded-2xl border border-slate-200 bg-white p-5 shadow-2xl dark:border-slate-700 dark:bg-slate-900 sm:p-7">
            <div className="mb-5 flex items-start justify-between gap-4">
              <div>
                <h2 id="flag-transaction-title" className="text-xl font-semibold text-slate-900 dark:text-white">Flag suspected fraud</h2>
                <p className="mt-1 text-sm text-slate-500">Transaction {flagTarget.transaction_id || flagTarget.id} will be shared with analysts in your organization.</p>
              </div>
              <button type="button" onClick={() => setFlagTarget(null)} disabled={flagBusy} aria-label="Close flag form" className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 disabled:opacity-50 dark:hover:bg-slate-800"><X className="h-5 w-5" /></button>
            </div>
            <form onSubmit={handleFlagTransaction} className="space-y-4">
              <label className="block text-sm text-slate-600 dark:text-slate-300">
                Reason for flagging *
                <textarea required minLength={3} maxLength={1000} value={flagReason} onChange={(event) => setFlagReason(event.target.value)} rows={4} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-amber-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
              </label>
              {flagError && <p role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-300">{flagError}</p>}
              <div className="flex flex-col-reverse gap-3 pt-2 sm:flex-row sm:justify-end">
                <button type="button" onClick={() => setFlagTarget(null)} disabled={flagBusy} className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200">Cancel</button>
                <button type="submit" disabled={flagBusy || flagReason.trim().length < 3} className="inline-flex items-center justify-center gap-2 rounded-xl bg-amber-600 px-5 py-2.5 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-60">
                  <Flag className="h-4 w-4" /> {flagBusy ? 'Flagging…' : 'Flag transaction'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
    </div>
  );
};

export default TransactionsPage;
