import { AvatarUpload } from "@/components/AvatarUpload";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { User } from "@/lib/api";
import { useAuth, useUpdateProfile } from "@/hooks/useAuth";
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
          <div className="min-w-0 space-y-6">
            {preferenceSection === 'mcp-apps' ? <PersonalApps /> : preferenceSection === 'profile' ? <Profile /> : (
              <section className="space-y-4" aria-labelledby="appearance-heading">
                <div>
                  <h2 id="appearance-heading" className="text-base font-semibold">Appearance</h2>
                  <p className="mt-0.5 text-xs text-muted-foreground">Choose a theme. This preference is saved in this browser.</p>
                </div>
                <Card className="p-6">
                  <div className="max-w-xs"><ThemeToggle /></div>
                </Card>
              </section>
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
  return (
    <section className="space-y-4" aria-labelledby="profile-heading">
      <div>
        <h2 id="profile-heading" className="text-base font-semibold">Profile</h2>
        <p className="mt-0.5 text-xs text-muted-foreground">Manage your name and avatar across projects.</p>
      </div>
      {user && <ProfileForm key={user.id} user={user} />}
    </section>
  );
}

const profileSchema = z.object({name:z.string().trim().min(1, 'Enter your name.').max(255, 'Use 255 characters or fewer.')});

function ProfileForm({user}: {user:User}) {
  const update = useUpdateProfile();
  const form = useForm<{name:string}>({resolver:zodResolver(profileSchema), defaultValues:{name:user.name ?? ''}});
  return <Card className="space-y-6 p-6">
    <AvatarUpload url={user.avatar_url} name={user.name || user.email} path="/v1/me/avatar" label="Your avatar" />
    <form className="space-y-4" onSubmit={form.handleSubmit((data) => update.mutate(data, {
      onSuccess:(saved) => {form.reset({name:saved.name ?? ''}); toast.success('Profile updated');},
      onError:(err) => toast.error('Could not update profile', {description:err.detail()}),
    }))}>
      <div className="space-y-1.5">
        <Label htmlFor="profile-name">Name</Label>
        <Input id="profile-name" autoComplete="name" maxLength={255} disabled={update.isPending}
          aria-invalid={!!form.formState.errors.name} aria-describedby={form.formState.errors.name ? 'profile-name-error' : 'profile-name-help'} {...form.register('name')} />
        {form.formState.errors.name ? <p id="profile-name-error" className="text-xs text-destructive">{form.formState.errors.name.message}</p>
          : <p id="profile-name-help" className="text-xs text-muted-foreground">Shown in your account menu and project member lists.</p>}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4">
        <p role="status" className="text-xs text-muted-foreground">{update.isPending ? 'Saving changes…' : form.formState.isDirty ? 'Unsaved changes' : update.isSuccess ? 'Changes saved' : 'All changes saved'}</p>
        <Button type="submit" size="sm" disabled={update.isPending || !form.formState.isDirty}>{update.isPending ? 'Saving…' : 'Save changes'}</Button>
      </div>
    </form>
  </Card>;
}
