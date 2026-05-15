import { zodResolver } from "@hookform/resolvers/zod";
import { forwardRef, useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useCreateProject } from "@/hooks/useProjects";
import { ApiError } from "@/lib/api";

const schema = z.object({
  name: z.string().min(1, "name is required").max(255),
  slug: z
    .string()
    .min(3, "slug must be at least 3 characters")
    .max(64, "slug must be 64 characters or less")
    .regex(
      /^[a-z0-9](?:[a-z0-9-]{1,62}[a-z0-9])$/,
      "use lowercase letters, numbers, and hyphens",
    ),
  description: z.string().max(2000).optional(),
});
type FormData = z.infer<typeof schema>;

type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
};

export function CreateProjectDialog({ open, onOpenChange }: Props) {
  const navigate = useNavigate();
  const createProject = useCreateProject();
  const [slugTouched, setSlugTouched] = useState(false);
  const form = useForm<FormData>({
    resolver: zodResolver(schema),
    defaultValues: { name: "", slug: "", description: "" },
  });
  const name = form.watch("name");

  useEffect(() => {
    if (!slugTouched) {
      form.setValue("slug", slugifyProjectName(name), { shouldValidate: !!name });
    }
  }, [form, name, slugTouched]);

  const onSubmit = (data: FormData) =>
    createProject.mutate(
      {
        name: data.name,
        slug: data.slug,
        description: data.description || undefined,
      },
      {
        onSuccess: (project) => {
          form.reset();
          setSlugTouched(false);
          onOpenChange(false);
          navigate(`/projects/${project.slug}`);
        },
        onError: (err) => {
          if (err instanceof ApiError && err.status === 409) {
            form.setError("slug", { message: "slug is already in use" });
            return;
          }
          toast.error("Failed to create project", { description: err.message });
        },
      },
    );

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!createProject.isPending) onOpenChange(o); }}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>New project</DialogTitle>
          <DialogDescription>
            Create a project to upload sources and ask questions about them.
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4">
          <FieldRow
            id="project-name"
            label="Name"
            placeholder="e.g. Acme onboarding docs"
            autoFocus
            {...form.register("name")}
            error={form.formState.errors.name?.message}
          />
          <FieldRow
            id="project-slug"
            label="Slug"
            placeholder="acme-onboarding-docs"
            autoComplete="off"
            {...form.register("slug", {
              onChange: () => setSlugTouched(true),
            })}
            error={form.formState.errors.slug?.message}
          />
          <div className="space-y-1.5">
            <Label htmlFor="project-description">Description (optional)</Label>
            <Textarea
              id="project-description"
              rows={3}
              placeholder="A short note about what's in this project."
              {...form.register("description")}
            />
            {form.formState.errors.description && (
              <p className="text-xs text-destructive">
                {form.formState.errors.description.message}
              </p>
            )}
          </div>

          <DialogFooter className="mt-6">
            <Button
              type="button"
              variant="ghost"
              onClick={() => onOpenChange(false)}
              disabled={createProject.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={createProject.isPending}>
              {createProject.isPending ? "Creating…" : "Create project"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// Same forwardRef trick as the auth pages — RHF needs a real ref on the input.
type FieldRowProps = React.InputHTMLAttributes<HTMLInputElement> & {
  id: string;
  label: string;
  error?: string;
};
const FieldRow = forwardRef<HTMLInputElement, FieldRowProps>(
  ({ id, label, error, ...input }, ref) => (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} {...input} ref={ref} aria-invalid={!!error} />
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  ),
);
FieldRow.displayName = "FieldRow";

function slugifyProjectName(name: string): string {
  let slug = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  slug = slug.replace(/-+/g, "-");
  if (slug.length < 3) {
    slug = slug ? `project-${slug}` : "";
  }
  return slug.slice(0, 64).replace(/-+$/g, "");
}
