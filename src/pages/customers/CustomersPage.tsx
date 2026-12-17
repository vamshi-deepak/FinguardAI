import { FileText, Plus, Search, Upload, X } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { createOrgCustomer, fetchOrgCustomers, type NewOrgCustomer } from '../../services/api/analystApi';
import { uploadBulkCustomers, type BulkCustomerBatch } from '../../services/api/bulkCustomersApi';
import { extractApiError } from '../../services/api/client';
import type { Customer } from '../../types';

const CustomersPage = () => {
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('All');
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [modalOpen, setModalOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const [form, setForm] = useState<NewOrgCustomer>({ name: '', account_number: '', country: '' });
  const [bulkFile, setBulkFile] = useState<File | null>(null);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkError, setBulkError] = useState('');
  const [bulkBatch, setBulkBatch] = useState<BulkCustomerBatch | null>(null);

  useEffect(() => {
    fetchOrgCustomers()
      .then(setCustomers)
      .catch(() => setCustomers([]));
  }, []);

  const filtered = useMemo(() => {
    return customers.filter((customer) => {
      const matchesQuery = !query || `${customer.id} ${customer.name} ${customer.country} ${customer.accountNumber || ''}`.toLowerCase().includes(query.toLowerCase());
      const matchesStatus = status === 'All' || customer.status === status;
      return matchesQuery && matchesStatus;
    });
  }, [customers, query, status]);

  const handleCreateCustomer = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSaveError('');
    setSaving(true);
    try {
      const customer = await createOrgCustomer({
        name: form.name.trim(),
        account_number: form.account_number.trim(),
        country: form.country.trim(),
      });
      setCustomers((current) => [customer, ...current.filter((item) => item.id !== customer.id)]);
      setModalOpen(false);
      setForm({ name: '', account_number: '', country: '' });
    } catch (error) {
      setSaveError(extractApiError(error, 'Unable to add this customer.'));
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
      const batch = await uploadBulkCustomers(bulkFile);
      setBulkBatch(batch);
      try {
        setCustomers(await fetchOrgCustomers());
      } catch (error) {
        setBulkError(`Customer import completed, but the customer list could not be refreshed: ${extractApiError(error)}`);
      }
    } catch (error) {
      setBulkError(extractApiError(error, 'Unable to process this CSV file.'));
    } finally {
      setBulkBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
        <div>
          <div className="text-xs uppercase tracking-[0.2em] text-blue-500">Customer intelligence</div>
          <h1 className="mt-2 text-3xl font-semibold text-slate-900 dark:text-white">Customers</h1>
        </div>
        <button
          type="button"
          onClick={() => {
            setSaveError('');
            setForm({ name: '', account_number: '', country: '' });
            setModalOpen(true);
          }}
          className="inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-blue-500 to-cyan-500 px-4 py-2.5 text-sm font-medium text-white shadow-lg shadow-blue-500/20 transition hover:brightness-110"
        >
          <Plus className="h-4 w-4" />
          Add Customer
        </button>
      </div>

      <section className="card-surface space-y-4 p-4" aria-labelledby="customer-bulk-upload-title">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <h2 id="customer-bulk-upload-title" className="text-lg font-semibold text-slate-900 dark:text-white">Bulk Upload Customers</h2>
            <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
              Import up to 500 customers per CSV. Account numbers already registered in your organization are reported as duplicates.
            </p>
          </div>
          <span className="inline-flex items-center gap-2 rounded-lg bg-blue-500/10 px-3 py-2 text-xs text-blue-600 dark:text-blue-300">
            <FileText className="h-4 w-4" /> CSV · 2 MB max
          </span>
        </div>
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
          <label className="flex-1 text-sm text-slate-600 dark:text-slate-300">
            Choose customer file
            <input
              type="file"
              accept=".csv,text/csv"
              onChange={(event) => {
                setBulkFile(event.target.files?.[0] ?? null);
                setBulkError('');
                setBulkBatch(null);
              }}
              className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700 file:mr-3 file:rounded-lg file:border-0 file:bg-blue-500/10 file:px-3 file:py-1.5 file:text-blue-600 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
              aria-label="Choose customer CSV file"
            />
          </label>
          <button
            type="button"
            onClick={handleBulkUpload}
            disabled={bulkBusy || !bulkFile}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-blue-500 to-cyan-500 px-4 py-2.5 text-sm font-medium text-white shadow-lg shadow-blue-500/20 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Upload className="h-4 w-4" />
            {bulkBusy ? 'Importing…' : 'Upload Customers'}
          </button>
        </div>
        <p className="text-xs text-slate-500 dark:text-slate-400">
          Required headers: name, account_number, country.
        </p>
        {bulkError && <p role="alert" className="rounded-lg bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-300">{bulkError}</p>}
        {bulkBatch && (
          <div className="space-y-3 rounded-xl border border-slate-200 p-3 dark:border-slate-700">
            <div role="status" className="text-sm text-slate-700 dark:text-slate-200">
              Batch {bulkBatch.batch_id.slice(0, 8)} · {bulkBatch.imported_count} imported · {bulkBatch.invalid_count} invalid · {bulkBatch.duplicate_count} duplicate
            </div>
            {bulkBatch.results.length > 0 && (
              <div className="max-h-64 overflow-auto">
                <table className="min-w-full text-left text-xs">
                  <thead className="sticky top-0 bg-slate-50 text-slate-500 dark:bg-slate-900 dark:text-slate-400">
                    <tr>
                      <th className="px-2 py-2">Row</th>
                      <th className="px-2 py-2">Account number</th>
                      <th className="px-2 py-2">Result</th>
                      <th className="px-2 py-2">Details</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bulkBatch.results.map((result) => (
                      <tr key={`${result.row_number}-${result.account_number || 'row'}`} className="border-t border-slate-200 dark:border-slate-800">
                        <td className="px-2 py-2">{result.row_number}</td>
                        <td className="px-2 py-2">{result.account_number || '—'}</td>
                        <td className="px-2 py-2">{result.status}</td>
                        <td className="px-2 py-2">{result.message || result.customer_id || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </section>

      <div className="card-surface p-4">
        <div className="flex flex-col gap-3 lg:flex-row">
          <div className="flex flex-1 items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-700 dark:bg-slate-950">
            <Search className="h-4 w-4 text-slate-400" />
            <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search customer or ID" className="w-full bg-transparent text-sm outline-none placeholder:text-slate-400" />
          </div>
          <select value={status} onChange={(event) => setStatus(event.target.value)} className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700 outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200">
            <option>All</option>
            <option>Active</option>
            <option>Monitoring</option>
            <option>Blocked</option>
          </select>
        </div>
      </div>

      <div className="card-surface overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-slate-500 dark:bg-slate-900/60 dark:text-slate-400">
              <tr>
                <th className="px-4 py-3 font-medium">Customer ID</th>
                <th className="px-4 py-3 font-medium">Name</th>
                <th className="px-4 py-3 font-medium">Account number</th>
                <th className="px-4 py-3 font-medium">Country</th>
                <th className="px-4 py-3 font-medium">Accounts</th>
                <th className="px-4 py-3 font-medium">Risk score</th>
                <th className="px-4 py-3 font-medium">Fraud cases</th>
                <th className="px-4 py-3 font-medium">Status</th>
                <th className="px-4 py-3 font-medium">Last activity</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((customer) => (
                <tr key={customer.id} className="border-t border-slate-200 dark:border-slate-800">
                  <td className="px-4 py-3 font-medium text-blue-500"><Link to={`/customers/${customer.id}`}>{customer.id}</Link></td>
                  <td className="px-4 py-3"><Link to={`/transactions?customer_id=${encodeURIComponent(customer.id)}`} className="font-medium text-blue-500 hover:text-blue-400">{customer.name}</Link></td>
                  <td className="px-4 py-3">{customer.accountNumber || '—'}</td>
                  <td className="px-4 py-3">{customer.country}</td>
                  <td className="px-4 py-3">{customer.accountCount}</td>
                  <td className="px-4 py-3">{customer.riskScore ?? '—'}</td>
                  <td className="px-4 py-3">{customer.fraudCases}</td>
                  <td className="px-4 py-3"><span className="rounded-full bg-blue-500/10 px-2 py-1 text-xs text-blue-500">{customer.status}</span></td>
                  <td className="px-4 py-3">{new Date(customer.lastActivity).toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-3 backdrop-blur-sm sm:p-6">
          <section role="dialog" aria-modal="true" aria-labelledby="add-customer-title" className="w-full max-w-xl rounded-2xl border border-slate-200 bg-white p-5 shadow-2xl dark:border-slate-700 dark:bg-slate-900 sm:p-7">
            <div className="mb-5 flex items-start justify-between gap-4">
              <div>
                <h2 id="add-customer-title" className="text-xl font-semibold text-slate-900 dark:text-white">Add Customer</h2>
                <p className="mt-1 text-sm text-slate-500">The customer and account will be saved under your organization.</p>
              </div>
              <button type="button" onClick={() => setModalOpen(false)} disabled={saving} aria-label="Close form" className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 disabled:opacity-50 dark:hover:bg-slate-800"><X className="h-5 w-5" /></button>
            </div>
            <form onSubmit={handleCreateCustomer} className="space-y-4">
              <label className="block text-sm text-slate-600 dark:text-slate-300">Customer name *
                <input required minLength={2} maxLength={160} value={form.name} onChange={(event) => setForm((current) => ({ ...current, name: event.target.value }))} autoComplete="name" className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
              </label>
              <label className="block text-sm text-slate-600 dark:text-slate-300">Account number *
                <input required maxLength={128} value={form.account_number} onChange={(event) => setForm((current) => ({ ...current, account_number: event.target.value }))} className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
              </label>
              <label className="block text-sm text-slate-600 dark:text-slate-300">Country *
                <input required maxLength={160} value={form.country} onChange={(event) => setForm((current) => ({ ...current, country: event.target.value }))} autoComplete="country-name" className="mt-1 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
              </label>
              {saveError && <p role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-300">{saveError}</p>}
              <div className="flex flex-col-reverse gap-3 pt-2 sm:flex-row sm:justify-end">
                <button type="button" onClick={() => setModalOpen(false)} disabled={saving} className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200">Cancel</button>
                <button type="submit" disabled={saving} className="rounded-xl bg-gradient-to-r from-blue-500 to-cyan-500 px-5 py-2.5 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-60">
                  {saving ? 'Saving customer…' : 'Save customer'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
    </div>
  );
};

export default CustomersPage;
