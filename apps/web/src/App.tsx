import { Navigate, Outlet, Route, Routes } from "react-router-dom";

import { AppShell } from "@/components/AppShell";
import { RedirectIfAuthed } from "@/components/RedirectIfAuthed";
import { RequireAuth } from "@/components/RequireAuth";
import { ChatEmptyState } from "@/components/chat/ChatEmptyState";
import { ChatView } from "@/pages/ChatView";
import { LoginPage } from "@/pages/LoginPage";
import { OAuthConsentPage } from "@/pages/OAuthConsentPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { ProjectChatTab } from "@/pages/ProjectChatTab";
import { ProjectFilesTab } from "@/pages/ProjectFilesTab";
import { ProjectLayout } from "@/pages/ProjectLayout";
import { ProjectMembersTab } from "@/pages/ProjectMembersTab";
import { ProjectSettingsTab } from "@/pages/ProjectSettingsTab";
import { ProjectsPage } from "@/pages/ProjectsPage";
import { RegisterPage } from "@/pages/RegisterPage";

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
        <Route element={<AppShell />}>
          <Route path="/projects" element={<ProjectsPage />} />

          {/* Per-project layout with URL-based tabs. Dashboard is the project landing tab. */}
          <Route path="/projects/:projectId" element={<ProjectLayout />}>
            <Route index element={<Navigate to="dashboard" replace />} />
            <Route path="dashboard" element={<DashboardPage />} />
            <Route path="chat" element={<ProjectChatTab />}>
              <Route index element={<ChatEmptyState />} />
              <Route path=":chatId" element={<ChatView />} />
            </Route>
            <Route path="files" element={<ProjectFilesTab />} />
            <Route path="files/f/:folderId" element={<ProjectFilesTab />} />
            <Route path="files/c/:sourceId" element={<ProjectFilesTab />} />
            <Route
              path="files/c/:sourceId/f/:connectedFolderItemId"
              element={<ProjectFilesTab />}
            />
            <Route path="members" element={<ProjectMembersTab />} />
            <Route path="settings">
              <Route index element={<Navigate to="general" replace />} />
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
            AI knowledge layer for engineering teams
          </p>
        </div>
        <Outlet />
      </div>
    </div>
  );
}
