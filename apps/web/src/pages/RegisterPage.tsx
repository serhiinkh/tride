import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { forwardRef, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, Navigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useActivate, useRegister, useSignInProviders } from "@/hooks/useAuth";
import { api, ApiError } from "@/lib/api";

/**
 * /register has three modes, picked by URL state and registration-status:
 *
 * - `?token=...` is present  → ACTIVATE  (pending invitee finishes signup)
 * - bootstrap window is open → BOOTSTRAP (first user becomes admin)
 * - bootstrap is closed      → INVITE_ONLY message
 *
 * Both ACTIVATE and BOOTSTRAP follow a two-step UI: step 1 captures the
 * email, step 2 captures the password (and name). For ACTIVATE the email is
 * fixed by the token, so step 1 just shows a confirmation; for BOOTSTRAP it's
 * a normal input.
 */
export function RegisterPage() {
  const [params] = useSearchParams();
  const token = params.get("token");
  const providers = useSignInProviders();

  const status = useQuery({
    queryKey: ["auth", "registration-status"],
    queryFn: api.auth.registrationStatus,
    staleTime: Infinity,
    retry: false,
  });

  if (providers.isLoading || status.isLoading) {
    return (
      <Card className="w-full max-w-sm p-6">
        <div className="h-24 animate-pulse rounded bg-muted/30" />
      </Card>
    );
  }

  // With a provider configured, there are no passwords or activation links.
  // Invitations and the first admin go through provider sign-in (D-041).
  if (providers.data && providers.data.length > 0) {
    return <Navigate to="/login" replace />;
  }

  if (token) {
    return <ActivateFlow token={token} />;
  }

  if (!status.data?.bootstrap) {
    return <InviteOnlyMessage />;
  }

  return <BootstrapFlow />;
}

// --- Mode: invite-only ---

function InviteOnlyMessage() {
  return (
    <Card className="w-full max-w-sm p-6">
      <div className="space-y-2">
        <h1 className="text-lg font-semibold tracking-tight">
          Registration is invite only
        </h1>
        <p className="text-sm text-muted-foreground">
          Ask an admin to invite you to a project. You'll receive an activation
          link to set your password.
        </p>
      </div>
      <p className="mt-6 text-center text-xs text-muted-foreground">
        Already have an account?{" "}
        <Link to="/login" className="text-primary hover:underline">
          Sign in
        </Link>
      </p>
    </Card>
  );
}

// --- Mode: bootstrap (first user) ---

const emailSchema = z.object({ email: z.string().email("invalid email") });
type EmailForm = z.infer<typeof emailSchema>;

const credsSchema = z.object({
  password: z.string().min(8, "at least 8 characters"),
  name: z.string().optional(),
});
type CredsForm = z.infer<typeof credsSchema>;

function BootstrapFlow() {
  const [email, setEmail] = useState<string | null>(null);

  if (email === null) {
    return (
      <EmailStep
        title="Create the first account"
        subtitle="The first user on a fresh install becomes admin."
        cta="Continue"
        showSignInLink={false}
        onSubmit={(data) => setEmail(data.email)}
      />
    );
  }

  return (
    <CredsStep
      email={email}
      onBack={() => setEmail(null)}
      mode="bootstrap"
    />
  );
}

// --- Mode: activate ---

function ActivateFlow({ token }: { token: string }) {
  const invitation = useQuery({
    queryKey: ["auth", "invitation", token],
    queryFn: () => api.auth.invitation(token),
    retry: false,
    staleTime: Infinity,
  });

  if (invitation.isLoading) {
    return (
      <Card className="w-full max-w-sm p-6">
        <div className="h-24 animate-pulse rounded bg-muted/30" />
      </Card>
    );
  }

  if (invitation.isError) {
    const err = invitation.error;
    const detail =
      err instanceof ApiError
        ? err.detail()
        : "this invitation link is no longer valid";
    return (
      <Card className="w-full max-w-sm p-6">
        <div className="space-y-2">
          <h1 className="text-lg font-semibold tracking-tight">
            Invitation invalid
          </h1>
          <p className="text-sm text-muted-foreground">{detail}</p>
          <p className="text-xs text-muted-foreground">
            Ask an admin to send a fresh invitation.
          </p>
        </div>
        <p className="mt-6 text-center text-xs text-muted-foreground">
          <Link to="/login" className="text-primary hover:underline">
            Back to sign in
          </Link>
        </p>
      </Card>
    );
  }

  return (
    <CredsStep email={invitation.data!.email} mode="activate" token={token} />
  );
}

// --- Shared step components ---

function EmailStep({
  title,
  subtitle,
  cta,
  showSignInLink = true,
  onSubmit,
}: {
  title: string;
  subtitle: string;
  cta: string;
  showSignInLink?: boolean;
  onSubmit: (data: EmailForm) => void;
}) {
  const form = useForm<EmailForm>({
    resolver: zodResolver(emailSchema),
    defaultValues: { email: "" },
  });

  return (
    <Card className="w-full max-w-sm p-6">
      <div className="mb-6 space-y-1">
        <h1 className="text-lg font-semibold tracking-tight">{title}</h1>
        <p className="text-xs text-muted-foreground">{subtitle}</p>
      </div>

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
        <Button type="submit" className="w-full">
          {cta}
        </Button>
      </form>

      {showSignInLink && (
        <p className="mt-4 text-center text-xs text-muted-foreground">
          Already have an account?{" "}
          <Link to="/login" className="text-primary hover:underline">
            Sign in
          </Link>
        </p>
      )}
    </Card>
  );
}

type CredsStepProps =
  | { email: string; mode: "bootstrap"; onBack: () => void; token?: undefined }
  | { email: string; mode: "activate"; token: string; onBack?: undefined };

function CredsStep(props: CredsStepProps) {
  const { email, mode } = props;
  const register = useRegister();
  const activate = useActivate();
  const isPending = register.isPending || activate.isPending;

  const form = useForm<CredsForm>({
    resolver: zodResolver(credsSchema),
    defaultValues: { password: "", name: "" },
  });

  const onSubmit = (data: CredsForm) => {
    const onError = (err: unknown) => {
      if (err instanceof ApiError) {
        if (err.status === 409) {
          form.setError("password", { message: "email already registered" });
          return;
        }
        if (err.status === 403) {
          toast.error("Registration is no longer open", {
            description:
              "Someone else just created the bootstrap admin. Ask them to invite you.",
          });
          return;
        }
        if (err.status === 404) {
          toast.error("Invitation invalid", {
            description: "Your activation link is no longer valid.",
          });
          return;
        }
      }
      toast.error("Could not finish signing up", {
        description: err instanceof Error ? err.message : String(err),
      });
    };

    if (mode === "bootstrap") {
      register.mutate(
        { email, password: data.password, name: data.name || undefined },
        { onError },
      );
    } else {
      activate.mutate(
        { token: props.token, password: data.password, name: data.name || undefined },
        { onError },
      );
    }
  };

  const title = mode === "bootstrap" ? "Set your password" : "Finish setting up your account";
  const cta =
    mode === "bootstrap"
      ? isPending
        ? "Creating…"
        : "Create account"
      : isPending
        ? "Activating…"
        : "Activate account";

  return (
    <Card className="w-full max-w-sm p-6">
      <div className="mb-6 space-y-1">
        <h1 className="text-lg font-semibold tracking-tight">{title}</h1>
        <p className="text-xs text-muted-foreground">
          for <span className="font-medium text-foreground">{email}</span>
        </p>
      </div>

      <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4">
        <Field
          id="name"
          label="Name (optional)"
          autoComplete="name"
          autoFocus
          {...form.register("name")}
          error={form.formState.errors.name?.message}
        />
        <Field
          id="password"
          label="Password"
          type="password"
          autoComplete="new-password"
          {...form.register("password")}
          error={form.formState.errors.password?.message}
        />

        <Button type="submit" className="w-full" disabled={isPending}>
          {cta}
        </Button>
      </form>

      {mode === "bootstrap" && props.onBack && (
        <button
          type="button"
          onClick={props.onBack}
          className="mt-4 w-full text-center text-xs text-muted-foreground hover:text-foreground"
        >
          ← Use a different email
        </button>
      )}
    </Card>
  );
}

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
