import { lazy, Suspense } from 'react'
import { BrowserRouter, Routes, Route } from 'react-router-dom'

import { ThemeProvider } from './context/ThemeContext'
import { ToastProvider } from './context/ToastContext'
import { AuthProvider } from './context/AuthContext'
import { PreferencesProvider } from './context/PreferencesContext'
import { NotificationProvider } from './context/NotificationContext'

import ProtectedRoute from './components/ProtectedRoute'
import AdminRoute from './components/AdminRoute'
import LoadingState from './components/LoadingState'
import DashboardLayout from './layouts/DashboardLayout'
import AuthLayout from './layouts/AuthLayout'

// LoginPage is loaded eagerly: it's the first thing an unauthenticated
// visitor sees, so it shouldn't wait on a lazy-chunk round trip.
import LoginPage from './pages/LoginPage'

const RegisterPage = lazy(() => import('./pages/RegisterPage'))
const ForgotPasswordPage = lazy(() => import('./pages/ForgotPasswordPage'))
const ResetPasswordPage = lazy(() => import('./pages/ResetPasswordPage'))
const EditProfilePage = lazy(() => import('./pages/EditProfilePage'))
const ChangePasswordPage = lazy(() => import('./pages/ChangePasswordPage'))

// Every other route is code-split into its own chunk so the initial bundle
// only pays for what a freshly-logged-in user actually needs (login + shell).
const HomePage = lazy(() => import('./pages/HomePage'))
const DashboardPage = lazy(() => import('./pages/DashboardPage'))
const TaskCenterPage = lazy(() => import('./pages/TaskCenterPage'))
const UploadPage = lazy(() => import('./pages/UploadPage'))
const AdvancedSearchPage = lazy(() => import('./pages/AdvancedSearchPage'))
const AnalysisPage = lazy(() => import('./pages/AnalysisPage'))
const ChatPage = lazy(() => import('./pages/ChatPage'))
const AssistantPage = lazy(() => import('./pages/AssistantPage'))
const TimelinePage = lazy(() => import('./pages/TimelinePage'))
const HeatmapPage = lazy(() => import('./pages/HeatmapPage'))
const KnowledgeBasePage = lazy(() => import('./pages/KnowledgeBasePage'))
const RepositoriesPage = lazy(() => import('./pages/RepositoriesPage'))
const CodingProjectsPage = lazy(() => import('./pages/CodingProjectsPage'))
const WorkspacesPage = lazy(() => import('./pages/WorkspacesPage'))
const WorkspaceDetailPage = lazy(() => import('./pages/WorkspaceDetailPage'))
const ReportsPage = lazy(() => import('./pages/ReportsPage'))
const CommsPage = lazy(() => import('./pages/CommsPage'))
const SystemHealthPage = lazy(() => import('./pages/SystemHealthPage'))
const InfrastructurePage = lazy(() => import('./pages/InfrastructurePage'))
const MarketplacePage = lazy(() => import('./pages/MarketplacePage'))
const DataAnalysisPage = lazy(() => import('./pages/DataAnalysisPage'))
const WebsiteBuilderPage = lazy(() => import('./pages/WebsiteBuilderPage'))
const AgentToolsPage = lazy(() => import('./pages/AgentToolsPage'))
const AuditLogPage = lazy(() => import('./pages/AuditLogPage'))
const ArchitecturePage = lazy(() => import('./pages/ArchitecturePage'))
const AboutPage = lazy(() => import('./pages/AboutPage'))
const TeamPage = lazy(() => import('./pages/TeamPage'))
const SettingsPage = lazy(() => import('./pages/SettingsPage'))
const NotFoundPage = lazy(() => import('./pages/NotFoundPage'))

// Shared suspense fallback for lazy routes. Full-height so it doesn't
// cause a layout jump while a chunk is fetched.
function RouteFallback() {
  return (
    <div className="flex min-h-[60vh] items-center justify-center">
      <LoadingState label="Loading page..." />
    </div>
  )
}

export default function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <PreferencesProvider>
            <NotificationProvider>
              <BrowserRouter>
                <Suspense fallback={<RouteFallback />}>
                  <Routes>
                    <Route element={<AuthLayout />}>
                      <Route path="/login" element={<LoginPage />} />
                      <Route path="/register" element={<RegisterPage />} />
                      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
                      <Route path="/reset-password" element={<ResetPasswordPage />} />
                    </Route>

                    <Route
                      element={
                        <ProtectedRoute>
                          <DashboardLayout />
                        </ProtectedRoute>
                      }
                    >
                      <Route path="/" element={<HomePage />} />
                      <Route path="/dashboard" element={<DashboardPage />} />
                      <Route path="/tasks" element={<TaskCenterPage />} />
                      <Route path="/upload" element={<UploadPage />} />
                      <Route path="/search" element={<AdvancedSearchPage />} />
                      <Route path="/analysis" element={<AnalysisPage />} />
                      <Route path="/assistant" element={<AssistantPage />} />
                      <Route path="/assistant/:conversationId" element={<AssistantPage />} />
                      <Route path="/chat" element={<ChatPage />} />
                      <Route path="/timeline" element={<TimelinePage />} />
                      <Route path="/heatmap" element={<HeatmapPage />} />
                      <Route path="/knowledge-base" element={<KnowledgeBasePage />} />
                      <Route path="/repositories" element={<RepositoriesPage />} />
                      <Route path="/coding-projects" element={<CodingProjectsPage />} />
                      <Route path="/workspaces" element={<WorkspacesPage />} />
                      <Route path="/workspaces/:workspaceId" element={<WorkspaceDetailPage />} />
                      <Route path="/reports" element={<ReportsPage />} />
                      <Route path="/comms" element={<CommsPage />} />
                      <Route path="/system-health" element={<SystemHealthPage />} />
                      <Route path="/infrastructure" element={<InfrastructurePage />} />
                      <Route
                        path="/audit-log"
                        element={
                          <AdminRoute>
                            <AuditLogPage />
                          </AdminRoute>
                        }
                      />
                      <Route path="/marketplace/*" element={<MarketplacePage />} />
                      <Route path="/data-analysis" element={<DataAnalysisPage />} />
                      <Route path="/website-builder" element={<WebsiteBuilderPage />} />
                      <Route path="/agent-tools" element={<AdminRoute><AgentToolsPage /></AdminRoute>} />
                      <Route path="/architecture" element={<ArchitecturePage />} />
                      <Route path="/about" element={<AboutPage />} />
                      <Route path="/team" element={<TeamPage />} />
                      <Route path="/settings" element={<SettingsPage />} />
                      <Route path="/edit-profile" element={<EditProfilePage />} />
                      <Route path="/change-password" element={<ChangePasswordPage />} />
                    </Route>

                    <Route path="*" element={<NotFoundPage />} />
                  </Routes>
                </Suspense>
              </BrowserRouter>
            </NotificationProvider>
          </PreferencesProvider>
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>
  )
}
