import { Navigate, Route, Routes } from 'react-router-dom';
import Layout from './layouts/Layout';
import AdminLayout from './layouts/AdminLayout';
import LoginPage from './pages/auth/LoginPage';
import OrganizationSignupPage from './pages/auth/OrganizationSignupPage';
import ActivateAccountPage from './pages/auth/ActivateAccountPage';
import ForgotPasswordPage from './pages/auth/ForgotPasswordPage';
import ResetPasswordPage from './pages/auth/ResetPasswordPage';
import DashboardPage from './pages/dashboard/DashboardPage';
import TransactionsPage from './pages/transactions/TransactionsPage';
import TransactionDetailPage from './pages/transactions/TransactionDetailPage';
import FraudTransactionsPage from './pages/transactions/FraudTransactionsPage';
import CustomersPage from './pages/customers/CustomersPage';
import CustomerDetailPage from './pages/customers/CustomerDetailPage';
import InvestigationsPage from './pages/investigations/InvestigationsPage';
import InvestigationDetailPage from './pages/investigations/InvestigationDetailPage';
import GraphExplorerPage from './pages/graph/GraphExplorerPage';
import AssistantPage from './pages/assistant/AssistantPage';
import ReportsPage from './pages/reports/ReportsPage';
import AlertsPage from './pages/alerts/AlertsPage';
import AnalyticsPage from './pages/analytics/AnalyticsPage';
import AdminDashboardPage from './pages/admin/AdminDashboardPage';
import OrganizationsPage from './pages/admin/OrganizationsPage';
import AnalystsPage from './pages/admin/AnalystsPage';
import AccessGrantingPage from './pages/admin/AccessGrantingPage';
import AlertsReportsPage from './pages/admin/AlertsReportsPage';
import AdminSettingsPage from './pages/admin/AdminSettingsPage';
import MyReportsPage from './pages/issues/MyReportsPage';
import { ProtectedRoute } from './routes/ProtectedRoute';
import { AuthProvider } from './context/AuthContext';
import { ThemeProvider } from './context/ThemeContext';
import LandingPage from './pages/landing/LandingPage.jsx';

function App() {
  return (
    <ThemeProvider>
      <AuthProvider>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/login" element={<LoginPage />} />
          <Route path="/signup" element={<OrganizationSignupPage />} />
          <Route path="/activate-account" element={<ActivateAccountPage />} />
          <Route path="/forgot-password" element={<ForgotPasswordPage />} />
          <Route path="/reset-password" element={<ResetPasswordPage />} />

          {/* Dedicated ADMIN Routes */}
          <Route element={<ProtectedRoute allowedRoles={['ADMIN']} />}>
            <Route element={<AdminLayout />}>
              <Route path="/admin" element={<Navigate to="/admin/dashboard" replace />} />
              <Route path="/admin/dashboard" element={<AdminDashboardPage />} />
              <Route path="/admin/organizations" element={<OrganizationsPage />} />
              <Route path="/admin/analysts" element={<AnalystsPage />} />
              <Route path="/admin/access" element={<AccessGrantingPage />} />
              <Route path="/admin/alerts-reports" element={<AlertsReportsPage />} />
              <Route path="/admin/settings" element={<AdminSettingsPage />} />
            </Route>
          </Route>

          {/* Dedicated ANALYST Routes (existing layout & modules preserved) */}
          <Route element={<ProtectedRoute allowedRoles={['ANALYST']} />}>
            <Route element={<Layout />}>
              <Route path="/dashboard" element={<DashboardPage />} />
              <Route path="/transactions" element={<TransactionsPage />} />
              <Route path="/fraud-transactions" element={<FraudTransactionsPage />} />
              <Route path="/transactions/:id" element={<TransactionDetailPage />} />
              <Route path="/customers" element={<CustomersPage />} />
              <Route path="/customers/:id" element={<CustomerDetailPage />} />
              <Route path="/investigations" element={<InvestigationsPage />} />
              <Route path="/investigations/:transactionId" element={<InvestigationDetailPage />} />
              <Route path="/graph" element={<GraphExplorerPage />} />
              <Route path="/assistant" element={<AssistantPage />} />
              <Route path="/reports" element={<ReportsPage />} />
              <Route path="/alerts" element={<AlertsPage />} />
              <Route path="/analytics" element={<AnalyticsPage />} />
              <Route path="/my-reports" element={<MyReportsPage />} />
            </Route>
          </Route>
        </Routes>
      </AuthProvider>
    </ThemeProvider>
  );
}

export default App;
