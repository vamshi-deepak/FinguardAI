import apiClient from './client';
import type { Alert, Customer, FraudCase, GraphEdge, GraphNode, Investigation, Transaction, TransactionStatus } from '../../types';

export interface DashboardSummaryResponse {
  status: string;
  organization_id: string | null;
  organization_name?: string | null;
  summary: {
    total_transactions: number;
    high_risk_transactions: number;
    confirmed_fraud_transactions: number;
    flagged_transactions: number;
    high_risk_customers: number;
    active_cases: number;
    total_alerts: number;
    analyzed_transactions: number;
  };
  risk_distribution: Array<{ name: string; value: number }>;
  transaction_trend: Array<{ date: string; label: string; transactions: number; high_risk: number; confirmed_fraud: number }>;
  fraud_by_country: Array<{ country: string; fraud: number }>;
  fraud_by_merchant: Array<{ merchant: string; value: number }>;
  recent_alerts: Alert[];
  recent_investigations: Investigation[];
}

export const fetchDashboardSummary = async (): Promise<DashboardSummaryResponse> => {
  const { data } = await apiClient.get<DashboardSummaryResponse>('/api/dashboard/summary');
  return data;
};

export interface OrgTransactionFilters {
  search?: string;
  customer_id?: string;
  country?: string;
  transaction_type?: string;
  date_from?: string;
  date_to?: string;
  min_amount?: number;
  max_amount?: number;
  sort_by?: 'date' | 'amount';
  sort_order?: 'asc' | 'desc';
  page?: number;
  page_size?: number;
}

export interface OrgTransactionPage {
  transactions: Transaction[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface NewOrgTransaction {
  transaction_id: string;
  amount: number;
  currency: Transaction['currency'];
  transaction_type: string;
  sender_account_id: string;
  receiver_account_id: string;
  customer_name: string;
  status: TransactionStatus;
  transaction_datetime: string;
  location: string;
  merchant_name?: string;
  payment_method?: string;
  ip_address?: string;
  device_info?: string;
  description?: string;
}

export interface NewOrgCustomer {
  name: string;
  account_number: string;
  country: string;
}

export const fetchOrgTransactions = async (filters: OrgTransactionFilters = {}): Promise<OrgTransactionPage> => {
  const params = {
    ...filters,
    date_from: filters.date_from || undefined,
    date_to: filters.date_to || undefined,
  };
  const { data } = await apiClient.get<OrgTransactionPage>('/api/transactions', {
    params,
  });
  return data;
};

export const createOrgTransaction = async (payload: NewOrgTransaction): Promise<Transaction> => {
  const { data } = await apiClient.post<{ transaction: Transaction }>('/api/transactions', payload);
  return data.transaction;
};

export const flagOrgTransaction = async (id: string, reason: string): Promise<{
  transaction: Transaction;
  investigation: Investigation;
  alert: Alert;
}> => {
  const { data } = await apiClient.post(`/api/transactions/${encodeURIComponent(id)}/flag`, { reason });
  return data;
};

export const fetchOrgTransactionById = async (id: string): Promise<Transaction> => {
  const { data } = await apiClient.get<{ data: Transaction }>(`/api/transactions/${encodeURIComponent(id)}`);
  return data.data;
};

export const fetchOrgCustomers = async (search = '', status = 'All'): Promise<Customer[]> => {
  const { data } = await apiClient.get<{ customers: Customer[] }>('/api/customers', {
    params: { search, status },
  });
  return data.customers;
};

export const createOrgCustomer = async (payload: NewOrgCustomer): Promise<Customer> => {
  const { data } = await apiClient.post<{ customer: Customer }>('/api/customers', payload);
  return data.customer;
};

export const fetchOrgCustomerDetail = async (id: string): Promise<{
  customer: Customer;
  transactions: Transaction[];
  accounts: Array<{ account_id: string; status: string; risk_score: number; device_id: string }>;
}> => {
  const { data } = await apiClient.get(`/api/customers/${encodeURIComponent(id)}`);
  return data;
};

export const fetchOrgInvestigations = async (): Promise<Investigation[]> => {
  const { data } = await apiClient.get<{ investigations: Investigation[] }>('/api/investigations');
  return data.investigations;
};

export const claimOrgInvestigation = async (transactionId: string, takeOver = false): Promise<Investigation> => {
  const { data } = await apiClient.post<{ investigation: Investigation }>(
    `/api/investigations/${encodeURIComponent(transactionId)}/claim`,
    { take_over: takeOver },
  );
  return data.investigation;
};

export const resolveOrgInvestigation = async (
  transactionId: string,
  outcome: 'Fraud' | 'Not Fraud',
  reason: string,
): Promise<{ transaction: Transaction; investigation: Investigation }> => {
  const { data } = await apiClient.post(
    `/api/investigations/${encodeURIComponent(transactionId)}/resolve`,
    { outcome, reason },
  );
  return data;
};

export const fetchOrgFraudTransactions = async (): Promise<Transaction[]> => {
  const { data } = await apiClient.get<{ transactions: Transaction[] }>('/api/fraud-transactions');
  return data.transactions;
};

export const fetchOrgAlerts = async (): Promise<Alert[]> => {
  const { data } = await apiClient.get<{ alerts: Alert[] }>('/api/alerts');
  return data.alerts;
};

export interface OrgAlertSummary {
  alerts: Alert[];
  unread_count: number;
}

export const ORG_ALERTS_READ_EVENT = 'finguard:org-alerts-read';

export const fetchOrgAlertSummary = async (): Promise<OrgAlertSummary> => {
  const { data } = await apiClient.get<OrgAlertSummary>('/api/alerts');
  return data;
};

export const markOrgAlertsRead = async (): Promise<OrgAlertSummary> => {
  const { data } = await apiClient.post<OrgAlertSummary>('/api/alerts/read-all');
  return data;
};

export const fetchOrgReports = async (): Promise<FraudCase[]> => {
  const { data } = await apiClient.get<{ reports: FraudCase[] }>('/api/reports');
  return data.reports;
};

export const fetchOrgGraph = async (entityType = 'All'): Promise<{ nodes: GraphNode[]; edges: GraphEdge[] }> => {
  const { data } = await apiClient.get<{ nodes: GraphNode[]; edges: GraphEdge[] }>('/api/graph', {
    params: { entity_type: entityType },
  });
  return data;
};

export interface OrgAnalyticsResponse {
  risk_distribution: Array<{ name: string; value: number }>;
  transaction_trend: Array<{ month: string; transactions: number; high_risk: number; confirmed_fraud: number }>;
  fraud_by_country: Array<{ country: string; fraud: number }>;
  fraud_by_merchant: Array<{ merchant: string; value: number }>;
  transaction_count: number;
  high_risk_count: number;
  confirmed_fraud_count: number;
  analyzed_count: number;
}

export const fetchOrgAnalytics = async (): Promise<OrgAnalyticsResponse> => {
  const { data } = await apiClient.get('/api/analytics');
  return data;
};
