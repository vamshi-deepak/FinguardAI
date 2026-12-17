import apiClient from './client';

export interface BulkCustomerRowResult {
  row_number: number;
  account_number?: string;
  customer_id?: string;
  status: 'imported' | 'invalid' | 'duplicate';
  message?: string;
}

export interface BulkCustomerBatch {
  batch_id: string;
  status: 'completed' | 'completed_with_errors';
  total_rows: number;
  imported_count: number;
  invalid_count: number;
  duplicate_count: number;
  results: BulkCustomerRowResult[];
}

export const uploadBulkCustomers = async (file: File): Promise<BulkCustomerBatch> => {
  const { data } = await apiClient.post<BulkCustomerBatch>('/api/customers/bulk', file, {
    headers: { 'Content-Type': 'text/csv' },
  });
  return data;
};
