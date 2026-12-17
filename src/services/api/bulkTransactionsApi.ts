import apiClient from './client';

export interface BulkTransactionRowResult {
  row_number: number;
  transaction_id?: string;
  status: 'imported' | 'analysis_unavailable' | 'invalid' | 'duplicate' | 'failed';
  message?: string;
  retry_count?: number;
  analysis?: {
    engine: string;
    risk_score: number;
    severity: string;
    triggered_rules: string[];
  };
}

export interface BulkTransactionBatch {
  batch_id: string;
  status: 'processing' | 'completed' | 'completed_with_errors';
  created_at: string;
  total_rows: number;
  imported_count: number;
  invalid_count: number;
  duplicate_count: number;
  failed_count: number;
  analysis_completed_count: number;
  analysis_unavailable_count: number;
  retried_count?: number;
  results: BulkTransactionRowResult[];
}

export const uploadBulkTransactions = async (file: File): Promise<BulkTransactionBatch> => {
  const { data } = await apiClient.post<BulkTransactionBatch>('/api/transactions/bulk', file, {
    headers: { 'Content-Type': 'text/csv' },
  });
  return data;
};

export const fetchBulkTransactionBatch = async (batchId: string): Promise<BulkTransactionBatch> => {
  const { data } = await apiClient.get<BulkTransactionBatch>(
    `/api/transactions/bulk/${encodeURIComponent(batchId)}`,
  );
  return data;
};

export const retryBulkTransactionAnalysis = async (batchId: string): Promise<BulkTransactionBatch> => {
  const { data } = await apiClient.post<BulkTransactionBatch>(
    `/api/transactions/bulk/${encodeURIComponent(batchId)}/retry`,
  );
  return data;
};
