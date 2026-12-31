import { Navigate, Outlet, Route, Routes } from "react-router-dom";

import { AppShell } from "@/components/AppShell";
import { AdministrationPage } from "@/pages/AdministrationPage";
import { RedirectIfAuthed } from "@/components/RedirectIfAuthed";
import { RequireAuth } from "@/components/RequireAuth";
import { LoginPage } from "@/pages/LoginPage";
import { FilePage } from "@/pages/FilePage";
import { GoogleDriveConnectDonePage } from "@/pages/GoogleDriveConnectDonePage";
import { JiraTicketPage } from "@/pages/JiraTicketPage";
import { JiraTicketsPage } from "@/pages/JiraTicketsPage";
import { JiraConnectDonePage } from "@/pages/JiraConnectDonePage";
import { OAuthConsentPage } from "@/pages/OAuthConsentPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { ProjectChatTab } from "@/pages/ProjectChatTab";
import { ProjectFilesTab } from "@/pages/ProjectFilesTab";
import { ProjectLayout } from "@/pages/ProjectLayout";
import { ProjectSettingsTab } from "@/pages/ProjectSettingsTab";
import { PreferencesPage } from "@/pages/PreferencesPage";
import { ProjectsPage } from "@/pages/ProjectsPage";
import { RegisterPage } from "@/pages/RegisterPage";
import { SuggestionsPage } from "@/pages/SuggestionsPage";

export function App() {
  return (
    <Routes>
      <Route index element={<Navigate to="/projects" replace />} />

      {/* Auth pages: redirect away if already logged in. */}
      <Route element={<RedirectIfAuthed />}>
        <Route element={<AuthLayout />}>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
        </Route>
      </Route>

      {/* App pages: require a session. */}
      <Route element={<RequireAuth />}>
        <Route path="/oauth/consent/:requestId" element={<OAuthConsentPage />} />
        <Route
          path="/connectors/google-drive/done"
          element={<GoogleDriveConnectDonePage />}
        />
        <Route path="/connectors/jira/done" element={<JiraConnectDonePage />} />
        <Route element={<AppShell />}>
          <Route path="/admin" element={<Navigate to="/admin/system" replace />} />
          <Route path="/admin/usage" element={<Navigate to="/admin/models" replace />} />
          <Route path="/admin/ai-activity" element={<Navigate to="/admin/models" replace />} />
          <Route path="/admin/models" element={<AdministrationPage section="models" />} />
          <Route path="/admin/system" element={<AdministrationPage section="system" />} />
          <Route path="/admin/apps" element={<AdministrationPage section="apps" />} />
          <Route path="/preferences/:preferenceSection?" element={<PreferencesPage />} />
          <Route path="/projects" element={<ProjectsPage />} />

          {/* Per-project layout with URL-based tabs. Chat is the project landing tab. */}
          <Route path="/projects/:projectId" element={<ProjectLayout />}>
            <Route index element={<Navigate to="chat" replace />} />
            <Route path="dashboard" element={<DashboardPage />} />
            <Route path="chat/:chatId?" element={<ProjectChatTab />} />
            <Route path="suggestions/:suggestionId?" element={<SuggestionsPage />} />
            <Route path="files" element={<ProjectFilesTab />} />
            <Route path="files/:fileId" element={<FilePage />} />
            <Route path="files/f/:folderId" element={<ProjectFilesTab />} />
            <Route path="files/c/:sourceId" element={<ProjectFilesTab />} />
            <Route path="files/j/:sourceId" element={<JiraTicketsPage />} />
            <Route path="files/t/:ticketId" element={<JiraTicketPage />} />
            <Route
              path="files/c/:sourceId/f/:connectedFolderItemId"
              element={<ProjectFilesTab />}
            />
            <Route path="members" element={<Navigate to="../settings/members" replace />} />
            <Route path="settings">
              <Route index element={<Navigate to="general" replace />} />
              <Route path="mcp-apps" element={<Navigate to="/preferences/mcp-apps" replace />} />
              <Route path=":settingsSection" element={<ProjectSettingsTab />} />
            </Route>
          </Route>
        </Route>
      </Route>

      <Route path="*" element={<Navigate to="/login" replace />} />
    </Routes>
  );
}

/** Centered card layout used by /login and /register. */
function AuthLayout() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-background p-6">
      <div className="w-full max-w-sm space-y-6">
        <div className="text-center">
          <div className="text-2xl font-semibold tracking-tight">Tride</div>
          <p className="mt-1 text-xs text-muted-foreground">
            <span className="text-shimmer">Context layer for teams and agents</span>
          </p>
        </div>
        <Outlet />
      </div>
    </div>
  );
}
