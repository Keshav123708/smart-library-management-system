import { Navigate, Route, Routes } from 'react-router-dom';
import { homePathFor, useAuth } from './auth';
import Layout from './components/Layout';
import LoginPage from './pages/LoginPage';
import SeatsPage from './pages/SeatsPage';
import PassPage from './pages/PassPage';
import BooksPage from './pages/BooksPage';
import GatePage from './pages/GatePage';
import AdminPage from './pages/AdminPage';
import AccountPage from './pages/AccountPage';
import InsightsPage from './pages/InsightsPage';
import ReportPage from './pages/ReportPage';

function RequireRole({ roles, children }) {
  const { user, loading } = useAuth();
  if (loading) return <div className="page-loading">Loading…</div>;
  if (!user) return <Navigate to="/login" replace />;
  if (user.must_change_password && window.location.pathname !== '/account') {
    return <Navigate to="/account" replace />;
  }
  if (roles && !roles.includes(user.role)) return <Navigate to={homePathFor(user)} replace />;
  return <Layout>{children}</Layout>;
}

export default function App() {
  const { user, loading } = useAuth();
  return (
    <Routes>
      <Route path="/login" element={user && !loading ? <Navigate to={homePathFor(user)} replace /> : <LoginPage />} />
      <Route path="/seats" element={<RequireRole roles={['student', 'admin']}><SeatsPage /></RequireRole>} />
      <Route path="/pass" element={<RequireRole roles={['student']}><PassPage /></RequireRole>} />
      <Route path="/books" element={<RequireRole roles={['student']}><BooksPage /></RequireRole>} />
      <Route path="/insights" element={<RequireRole roles={['student']}><InsightsPage /></RequireRole>} />
      <Route path="/report" element={<RequireRole roles={['student']}><ReportPage /></RequireRole>} />
      <Route path="/gate" element={<RequireRole roles={['gate', 'admin']}><GatePage /></RequireRole>} />
      <Route path="/dashboard" element={<RequireRole roles={['admin']}><AdminPage /></RequireRole>} />
      <Route path="/account" element={<RequireRole><AccountPage /></RequireRole>} />
      <Route path="*" element={<Navigate to={homePathFor(user)} replace />} />
    </Routes>
  );
}
