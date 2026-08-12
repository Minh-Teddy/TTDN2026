import { Navigate, Outlet, Route, Routes } from "react-router-dom";
import { Spin } from "antd";
import { useAuth } from "./auth/AuthContext";
import AppLayout from "./components/AppLayout";
import Auth from "./pages/Auth";
import Dashboard from "./pages/Dashboard";
import BotWizard from "./pages/BotWizard";
import BotDetail from "./pages/BotDetail";
import KnowledgeManager from "./pages/KnowledgeManager";
import FbConnect from "./pages/FbConnect";
import AdminOverview from "./pages/admin/Overview";
import Customers from "./pages/admin/Customers";
import IntakeSchemas from "./pages/admin/IntakeSchemas";

function Protected() { const { loading, isAuthenticated } = useAuth(); if (loading) return <div className="center"><Spin size="large" /></div>; return isAuthenticated ? <Outlet /> : <Navigate to="/login" replace />; }
function AdminOnly() { const { isAdmin } = useAuth(); return isAdmin ? <Outlet /> : <Navigate to="/" replace />; }

export default function App() {
  const { isAuthenticated } = useAuth();
  return <Routes>
    <Route path="/login" element={isAuthenticated ? <Navigate to="/" replace /> : <Auth />} />
    <Route element={<Protected />}><Route element={<AppLayout />}>
      <Route index element={<Dashboard />} />
      <Route path="bots/new" element={<BotWizard />} />
      <Route path="bots/:id" element={<BotDetail />} />
      <Route path="bots/:botId/knowledge" element={<KnowledgeManager />} />
      <Route path="fb-connect" element={<FbConnect />} />
      <Route element={<AdminOnly />}>
        <Route path="admin/overview" element={<AdminOverview />} />
        <Route path="admin/customers" element={<Customers />} />
        <Route path="admin/intake-schemas" element={<IntakeSchemas />} />
      </Route>
    </Route></Route>
    <Route path="*" element={<Navigate to="/" replace />} />
  </Routes>;
}
