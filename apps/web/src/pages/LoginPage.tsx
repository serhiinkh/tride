import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { forwardRef, useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { Navigate, useLocation, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { AuthLoadingScreen } from "@/components/RequireAuth";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useLogin, useSignInProviders } from "@/hooks/useAuth";
import { api, ApiError } from "@/lib/api";
import {
  automaticProvider,
  lastSignInAttempt,
  LEAVE_IAP_URL,
  rememberSignInAttempt,
} from "@/lib/automaticSignIn";

const schema = z.object({
  email: z.string().email("invalid email"),
  password: z.string().min(8, "at least 8 characters"),
});
type FormData = z.infer<typeof schema>;

// Codes from /v1/auth/oidc/{provider}/callback redirects.
const SIGN_IN_ERRORS: Record<string, string> = {
  not_invited:
    "There is no Tride account for that email. Ask a project owner to invite you.",
  email_unverified: "Your provider did not confirm this email address.",
  identity_conflict:
    "This email is linked to a different account at that provider. Ask an admin for help.",
  cancelled: "Sign-in was cancelled.",
  expired: "Sign-in took too long. Try again.",
  provider_unavailable: "The sign-in provider could not be reached. Try again.",
  unavailable: "Tride was not available for a moment. Try again.",
  unknown_provider: "That sign-in option is not available.",
};

export function LoginPage() {
  const login = useLogin();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const providers = useSignInProviders();
  const errorCode = searchParams.get("error");
  const signInError = errorCode
    ? (SIGN_IN_ERRORS[errorCode] ?? "Sign-in failed. Try again.")
    : null;
  const from = (location.state as { from?: { pathname?: string; search?: string } } | null)
    ?.from;
  const next = from?.pathname ? `${from.pathname}${from.search ?? ""}` : "/projects";
  const status = useQuery({
    queryKey: ["auth", "registration-status"],
    queryFn: api.auth.registrationStatus,
    staleTime: Infinity,
    retry: false,
  });
  const form = useForm<FormData>({
    resolver: zodResolver(schema),
    defaultValues: { email: "", password: "" },
  });

  // With a provider configured, passwords are off (decision D-041). Until the
  // provider list loads, show nothing rather than flash the password form.
  const providerList = providers.data ?? [];
  const providerOnly = providerList.length > 0;
  const passwordSignIn = providers.isError || (providers.isSuccess && !providerOnly);

  const signedOut = searchParams.has("signed_out");
  const [lastAttempt] = useState(lastSignInAttempt);
  const [openedAt] = useState(() => Date.now());
  const automatic = automaticProvider(providerList, {
    error: errorCode,
    signedOut,
    lastAttempt,
    now: openedAt,
  });
  const automaticUrl = automatic && `${automatic.start_url}?next=${encodeURIComponent(next)}`;
  useEffect(() => {
    if (!automaticUrl) return;
    rememberSignInAttempt();
    window.location.replace(automaticUrl);
  }, [automaticUrl]);

  if (providers.isLoading || automaticUrl) return <AuthLoadingScreen />;

  if (status.data?.bootstrap && !providerOnly && !providers.isLoading) {
    return <Navigate to="/register" replace state={location.state} />;
  }

  const onSubmit = (data: FormData) =>
    login.mutate(data, {
      onError: (err) => {
        if (err instanceof ApiError) {
          if (err.status === 401) {
            form.setError("password", { message: "invalid email or password" });
            return;
          }
          if (err.status === 403) {
            // Pending invitation, or an account that only signs in through a
            // provider. The server explains which.
            form.setError("email", { message: err.detail() });
            return;
          }
        }
        toast.error("Login failed", { description: err.message });
      },
    });

  return (
    <Card className="w-full max-w-sm p-6">
      <div className="mb-6 space-y-1">
        <h1 className="text-lg font-semibold tracking-tight">Sign in</h1>
        <p className="text-xs text-muted-foreground">
          {signedOut ? "You are signed out of Tride." : "Continue to your projects."}
        </p>
      </div>

      {signInError && (
        <p role="alert" className="mb-4 rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          {signInError}
        </p>
      )}

      {providerOnly && (
        <div className="space-y-2">
          {status.data?.bootstrap && (
            <p className="pb-2 text-xs text-muted-foreground">
              No accounts exist yet. The first person to sign in becomes the admin.
            </p>
          )}
          {providerList.map((provider) => (
            <Button key={provider.id} asChild variant="outline" className="w-full">
              <a href={`${provider.start_url}?next=${encodeURIComponent(next)}`}>
                Continue with {provider.label}
              </a>
            </Button>
          ))}
          {providerList.some((provider) => provider.id === "iap") && (
            <Button asChild variant="ghost" className="w-full">
              <a href={LEAVE_IAP_URL}>Use another Google account</a>
            </Button>
          )}
        </div>
      )}

      {passwordSignIn && (
        <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4">
          <Field
            id="email"
            label="Email"
            type="email"
            autoComplete="email"
            autoFocus
            {...form.register("email")}
            error={form.formState.errors.email?.message}
          />
          <Field
            id="password"
            label="Password"
            type="password"
            autoComplete="current-password"
            {...form.register("password")}
            error={form.formState.errors.password?.message}
          />

          <Button
            type="submit"
            className="w-full"
            disabled={login.isPending || form.formState.isSubmitting}
          >
            {login.isPending ? "Signing in…" : "Sign in"}
          </Button>
        </form>
      )}
    </Card>
  );
}

// Tiny field wrapper — kept inline because it's only used in the two auth pages.
// forwardRef so react-hook-form's `register()` ref reaches the underlying <input>.
// Without this, RHF can't read the input's value and Zod sees `undefined`.
type FieldProps = React.InputHTMLAttributes<HTMLInputElement> & {
  id: string;
  label: string;
  error?: string;
};
const Field = forwardRef<HTMLInputElement, FieldProps>(
  ({ id, label, error, ...input }, ref) => (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} {...input} ref={ref} aria-invalid={!!error} />
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  ),
);
Field.displayName = "Field";
