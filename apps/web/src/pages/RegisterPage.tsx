import { zodResolver } from "@hookform/resolvers/zod";
import { forwardRef } from "react";
import { useForm } from "react-hook-form";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useRegister } from "@/hooks/useAuth";
import { ApiError } from "@/lib/api";

const schema = z.object({
  email: z.string().email("invalid email"),
  password: z.string().min(8, "at least 8 characters"),
  name: z.string().optional(),
});
type FormData = z.infer<typeof schema>;

export function RegisterPage() {
  const register = useRegister();
  const form = useForm<FormData>({
    resolver: zodResolver(schema),
    defaultValues: { email: "", password: "", name: "" },
  });

  const onSubmit = (data: FormData) =>
    register.mutate(
      { email: data.email, password: data.password, name: data.name || undefined },
      {
        onError: (err) => {
          if (err instanceof ApiError) {
            if (err.status === 403) {
              form.setError("email", {
                message: "registration is admin-only — ask an admin to invite you",
              });
              return;
            }
            if (err.status === 409) {
              form.setError("email", { message: "email already registered" });
              return;
            }
            if (err.status === 422) {
              toast.error("Invalid input", { description: err.detail() });
              return;
            }
          }
          toast.error("Registration failed", { description: err.message });
        },
      },
    );

  return (
    <Card className="w-full max-w-sm p-6">
      <div className="mb-6 space-y-1">
        <h1 className="text-lg font-semibold tracking-tight">Create account</h1>
        <p className="text-xs text-muted-foreground">
          The first account on a fresh install becomes admin.
        </p>
      </div>

      <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4">
        <Field
          id="name"
          label="Name (optional)"
          autoComplete="name"
          {...form.register("name")}
          error={form.formState.errors.name?.message}
        />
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
          autoComplete="new-password"
          {...form.register("password")}
          error={form.formState.errors.password?.message}
        />

        <Button
          type="submit"
          className="w-full"
          disabled={register.isPending || form.formState.isSubmitting}
        >
          {register.isPending ? "Creating…" : "Create account"}
        </Button>
      </form>

      <p className="mt-4 text-center text-xs text-muted-foreground">
        Already have an account?{" "}
        <Link to="/login" className="text-primary hover:underline">
          Sign in
        </Link>
      </p>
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
