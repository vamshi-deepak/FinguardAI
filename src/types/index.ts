export type ThemeMode = 'light' | 'dark';
export type UserRole = 'ADMIN' | 'ANALYST';
export type UserStatus = 'ACTIVE' | 'INACTIVE' | 'PENDING' | 'REVOKED';
export type AccessStatus = 'GRANTED' | 'PENDING' | 'REVOKED';
export type OrgStatus = 'PENDING' | 'APPROVED' | 'REJECTED' | 'SUSPENDED' | 'REVOKED' | 'ACTIVE';

export type Severity = 'Critical' | 'High' | 'Medium' | 'Low';
export type RiskLevel = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
export type TransactionStatus = 'Pending' | 'Flagged' | 'Reviewed' | 'Cleared';
export type InvestigationStatus = 'Open' | 'Investigating' | 'Escalated' | 'Resolved' | 'Closed';
export type AlertStatus = 'New' | 'Investigating' | 'Resolved' | 'Dismissed';

export interface User {
  user_id: string;
  name: string;
  email: string;
  role: UserRole;
  organization_id?: string | null;
  organization_name?: string | null;
  status: UserStatus;
  access_status: AccessStatus;
  last_login?: string | null;
  created_at?: string;
}

export interface OrganizationUsage {
  transactions: number;
  investigations: number;
  alerts: number;
  customers: number;
}

export interface Organization {
  organization_id: string;
  organization_name: string;
  organization_type?: string;
  registration_number?: string;
  official_email: string;
  alternate_email?: string;
  contact_person: string;
  phone: string;
  address: string;
  city?: string;
  state?: string;
  country?: string;
  postal_code?: string;
  requested_analysts?: number;
  status: OrgStatus;
  rejection_reason?: string;
  info_request_message?: string;
  info_requested_at?: string | null;
  approved_at?: string | null;
  approved_by?: string | null;
  created_at: string;
  analyst_count?: number;
  active_analyst_count?: number;
  usage?: OrganizationUsage;
}

export interface ActivityLog {
  log_id: string;
  user_id: string;
  actor_name: string;
  actor_email: string;
  actor_role: string;
  organization_id?: string | null;
  action: string;
  description: string;
  timestamp: string;
}

export interface AccessRequest {
  request_id: string;
  name: string;
  email: string;
  organization_id: string;
  organization_name?: string;
  reason?: string;
  status: 'PENDING' | 'APPROVED' | 'REJECTED';
  requested_at: string;
  reviewed_at?: string | null;
  reviewed_by?: string | null;
}

export interface PlatformSettings {
  allow_analyst_access_requests: boolean;
  require_admin_approval: boolean;
  session_timeout_hours: number;
  min_password_length: number;
  enforce_org_isolation: boolean;
  audit_retention_days: number;
}

export type IssueProblem =
  | 'Unable to Login'
  | 'AI Assistant Not Responding'
  | 'Fraud Detection Issue'
  | 'Unable to Generate Reports'
  | 'Dashboard or Page Not Loading'
  | 'Transaction Analysis Issue'
  | 'Graph Explorer Issue'
  | 'Other';

export type IssueStatus = 'NEW' | 'IN_PROGRESS' | 'RESOLVED';

export interface IssueReport {
  report_id: string;
  analyst_id: string;
  analyst_name: string;
  analyst_email: string;
  organization_id: string;
  organization_name: string;
  problem: IssueProblem;
  description: string;
  status: IssueStatus;
  admin_response: string;
  responded_by?: string | null;
  responded_at?: string | null;
  is_read: boolean;
  created_at: string;
  updated_at: string;
}

export interface AdminOverviewResponse {
  stats: {
    total_organizations: number;
    active_organizations: number;
    suspended_organizations: number;
    total_fraud_analysts: number;
    active_analyst_accounts: number;
    pending_access_requests: number;
    recently_created_accounts: number;
  };
  organization_overview: Organization[];
  recent_organizations: Organization[];
  pending_organizations?: Organization[];
  pending_requests: AccessRequest[];
  recently_created_list: User[];
  account_status_summary: {
    active: number;
    inactive: number;
    revoked: number;
    pending: number;
  };
}

export interface Customer {
  id: string;
  name: string;
  country: string;
  accountNumber?: string;
  accountCount: number;
  riskScore: number | null;
  fraudCases: number;
  status: 'Active' | 'Monitoring' | 'Blocked';
  lastActivity: string;
}

export interface Account {
  id: string;
  customerId: string;
  accountType: string;
  balance: number;
  currency: string;
  status: 'Active' | 'Frozen' | 'Monitoring';
}

export interface Merchant {
  id: string;
  name: string;
  country: string;
  category: string;
  riskScore: number;
  fraudProbability: number;
}

export interface Device {
  id: string;
  model: string;
  os: string;
  riskScore: number;
}

export interface IPAddress {
  id: string;
  value: string;
  country: string;
  riskScore: number;
}

export interface Transaction {
  id: string;
  customerId: string;
  customerName: string;
  customerCountry: string;
  merchantId: string;
  merchantName: string;
  amount: number;
  currency: 'INR' | 'USD' | 'EUR' | 'GBP' | 'AED';
  date: string;
  timestamp?: string;
  location?: string;
  country: string;
  riskScore?: number;
  fraudProbability?: number;
  fraudStatus: 'Suspicious' | 'Review' | 'Legitimate' | 'High Risk' | 'Fraudulent' | 'Not analyzed';
  status: TransactionStatus | 'PENDING' | 'COMPLETED' | 'FLAGGED' | 'REVIEW' | 'DECLINED';
  status_label?: string;
  accountId: string;
  deviceId: string;
  ipId: string;
  transactionType?: string;
  transaction_id?: string;
  channel?: string;
  sender_account_id?: string;
  receiver_account_id?: string;
  device_id?: string;
  ip_address?: string;
  payment_method?: string;
  description?: string;
  organization_id?: string;
  organization_name?: string;
  created_by_name?: string;
  manualFlagReason?: string;
  manualFlaggedByName?: string;
  manualFlaggedAt?: string;
  fraudOutcome?: 'Fraud' | 'Not Fraud' | null;
  fraudOutcomeReason?: string;
  fraudOutcomeByName?: string;
  fraudOutcomeAt?: string;
}

export interface Alert {
  id: string;
  type: 'High Risk Transaction' | 'Fraud Ring Detected' | 'Blacklisted Device' | 'Suspicious IP' | 'Large Transaction' | 'Suspicious Merchant';
  priority: Severity;
  transactionId: string;
  customer: string;
  assignedAnalyst: string;
  timestamp: string;
  status: AlertStatus;
  riskScore?: number | null;
  reason?: string;
  read_by?: string[];
  is_read?: boolean;
}

export interface Investigation {
  id: string;
  transactionId: string;
  customer: string;
  analyst: string;
  risk: number | null;
  status: InvestigationStatus;
  timestamp: string;
  assigned_analyst_id?: string | null;
  flagged_by_name?: string;
  reason?: string;
  outcome?: 'Fraud' | 'Not Fraud' | null;
  outcome_reason?: string | null;
  resolved_by_name?: string;
  resolved_at?: string;
  updated_at?: string;
}

export interface GraphNode {
  id: string;
  type: 'Customer' | 'Account' | 'Transaction' | 'Merchant' | 'Device' | 'IP Address';
  label: string;
  riskScore: number;
  fraudHistory: number;
  connections: number;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  type: string;
  risk: number;
}

export interface FraudRule {
  id: string;
  name: string;
  description: string;
  threshold: string;
  status: 'Active' | 'Monitoring';
}

export interface RiskAssessment {
  riskScore: number;
  fraudProbability: number;
  riskLevel: RiskLevel;
  confidence: number;
  riskFactors: string[];
  modelVersion: string;
}

export interface AIMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  timestamp: string;
}

export interface InvestigationReport {
  id: string;
  title: string;
  summary: string;
  generatedAt: string;
  riskScore: number;
  probability: number;
}

export interface NotificationItem {
  id: string;
  title: string;
  message: string;
  time: string;
  isRead: boolean;
  type: 'alert' | 'investigation' | 'system' | 'report';
}

export interface FraudCase {
  id: string;
  investigationId: string;
  transaction: string;
  customer: string;
  assignedAnalyst: string;
  priority: Severity;
  status: InvestigationStatus;
  createdAt: string;
  updatedAt: string;
  evidence: string[];
  notes: string;
  recommendedAction: string;
}

export interface GraphEvidence {
  question: string;
  entities: string[];
  relatedEntities: string[];
  summary: string;
}

export interface HistoricalCase {
  id: string;
  title: string;
  description: string;
  similarity: number;
}

export interface InvestigationContext {
  transaction: Transaction;
  riskAssessment: RiskAssessment;
  gnnAnalysis: { fraudRings: string[]; suspiciousClusters: string[]; networkRisk: number };
  connectedEntities: GraphNode[];
  graphEvidence: GraphEvidence[];
  historicalCases: HistoricalCase[];
  aiExplanation: string;
  recommendedActions: string[];
}
