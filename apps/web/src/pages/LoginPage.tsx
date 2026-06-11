import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { forwardRef } from "react";
import { useForm } from "react-hook-form";
import { Navigate, useLocation } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useLogin } from "@/hooks/useAuth";
import { api, ApiError } from "@/lib/api";

const schema = z.object({
  email: z.string().email("invalid email"),
  password: z.string().min(8, "at least 8 characters"),
});
type FormData = z.infer<typeof schema>;

export function LoginPage() {
  const login = useLogin();
  const location = useLocation();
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

  if (status.data?.bootstrap) {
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
            // Pending invitation — guide the user back to their activation link
            // rather than letting them retype passwords forever.
            form.setError("email", {
              message:
                "this account hasn't been activated yet — open your invitation link to set a password",
            });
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
          Continue to your projects.
        </p>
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
