import { AvatarUpload } from "@/components/AvatarUpload";
import { useAuth } from "@/hooks/useAuth";
import { Navigate, NavLink, useParams } from "react-router-dom";
import { toast } from "sonner";
import { ConnectedAppsSection } from "@/components/ConnectedAppsSection";
import { ThemeToggle } from "@/components/ThemeToggle";
import { PageContainer } from "@/components/PageContainer";
import { PageHeader } from "@/components/PageHeader";
import { Card } from "@/components/ui/card";
import { useConnectedApps, useRevokeConnectedApp } from "@/hooks/useOAuth";

export function PreferencesPage() {
  const { preferenceSection } = useParams<{ preferenceSection?: string }>();
  if (preferenceSection && !['mcp-apps','profile'].includes(preferenceSection)) return <Navigate to="/preferences" replace />;
  return (
    <PageContainer>
      <div className="max-w-5xl space-y-4">
        <PageHeader title="Preferences" description="Your personal preferences and app connections across projects." />
        <div className="grid gap-6 md:grid-cols-[12rem_1fr]">
          <nav className="flex flex-wrap gap-1 md:flex-col" aria-label="Preference sections">
            {[{to:'/preferences/profile', label:'Profile'}, {to:'/preferences', label:'Appearance'}, {to:'/preferences/mcp-apps',label:'MCP Apps'}].map(({to,label}) => (
              <NavLink key={to} to={to} end className={({isActive}) => `rounded-md px-3 py-2 text-sm font-medium ${isActive ? 'bg-accent text-accent-foreground' : 'text-muted-foreground hover:bg-accent/50 hover:text-foreground'}`}>{label}</NavLink>
            ))}
          </nav>
          <div className="min-w-0">
            {preferenceSection === 'mcp-apps' ? <PersonalApps /> : preferenceSection === 'profile' ? <Profile /> : (
              <Card className="space-y-4 p-6">
                <div>
                  <h2 className="text-base font-semibold">Appearance</h2>
                  <p className="mt-1 text-xs text-muted-foreground">Choose a theme. This preference is saved in this browser.</p>
                </div>
                <div className="max-w-xs"><ThemeToggle /></div>
              </Card>
            )}
          </div>
        </div>
      </div>
    </PageContainer>
  );
}

function PersonalApps() {
  const apps = useConnectedApps();
  const revoke = useRevokeConnectedApp();
  return <ConnectedAppsSection apps={apps.data ?? []} isLoading={apps.isLoading}
    isError={apps.isError} errorMessage={apps.error?.message}
    isRevoking={revoke.isPending} revokingClientId={revoke.variables?.clientId}
    onRevoke={(app) => revoke.mutateAsync({clientId:app.client_id, projectId:app.project_id}, {
      onSuccess:() => toast.success('App access revoked'),
      onError:(err) => toast.error('Could not revoke access', {description:err.message}),
    })} />;
}

function Profile() {
  const {user} = useAuth();
  return user ? <Card className="p-6"><AvatarUpload url={user.avatar_url} name={user.name || user.email} path="/v1/me/avatar" label="Your avatar" /></Card> : null;
}
