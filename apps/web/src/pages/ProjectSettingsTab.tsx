import { zodResolver } from "@hookform/resolvers/zod";
import { forwardRef, useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { DeleteProjectDialog } from "@/components/DeleteProjectDialog";
import { PageContainer } from "@/components/PageContainer";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useProject, useUpdateProject } from "@/hooks/useProjects";

const schema = z.object({
  name: z.string().min(1, "name is required").max(255),
  description: z.string().max(2000).optional(),
});
type FormData = z.infer<typeof schema>;

export function ProjectSettingsTab() {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();
  const project = useProject(projectId);
  const update = useUpdateProject(projectId!);
  const [deleteOpen, setDeleteOpen] = useState(false);

  const form = useForm<FormData>({
    resolver: zodResolver(schema),
    defaultValues: { name: "", description: "" },
  });

  // Hydrate the form when the project loads or changes.
  useEffect(() => {
    if (project.data) {
      form.reset({
        name: project.data.name,
        description: project.data.description ?? "",
      });
    }
  }, [project.data, form]);

  const isOwner = project.data?.your_role === "owner";

  const onSubmit = (data: FormData) =>
    update.mutate(
      { name: data.name, description: data.description || undefined },
      {
        onSuccess: () => toast.success("Project updated"),
        onError: (err) => toast.error("Update failed", { description: err.message }),
      },
    );

  if (!project.data) {
    return null; // ProjectLayout shows the loading/error state
  }

  return (
    <PageContainer>
    <div className="space-y-8 max-w-2xl">
      <Card className="p-6">
        <h2 className="text-base font-semibold">General</h2>
        <p className="mt-0.5 text-xs text-muted-foreground">
          Basic project information visible to all members.
        </p>

        <form onSubmit={form.handleSubmit(onSubmit)} className="mt-4 space-y-4">
          <FieldRow
            id="settings-name"
            label="Name"
            disabled={!isOwner}
            {...form.register("name")}
            error={form.formState.errors.name?.message}
          />
          <div className="space-y-1.5">
            <Label htmlFor="settings-description">Description</Label>
            <Textarea
              id="settings-description"
              rows={3}
              disabled={!isOwner}
              {...form.register("description")}
            />
            {form.formState.errors.description && (
              <p className="text-xs text-destructive">
                {form.formState.errors.description.message}
              </p>
            )}
          </div>

          {isOwner && (
            <div className="flex justify-end">
              <Button
                type="submit"
                disabled={update.isPending || !form.formState.isDirty}
              >
                {update.isPending ? "Saving…" : "Save changes"}
              </Button>
            </div>
          )}
        </form>
      </Card>

      {isOwner && (
        <Card className="border-destructive/50 p-6">
          <h2 className="text-base font-semibold text-destructive">Danger zone</h2>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Deleting a project removes all its files, attachments, and chunks.
            This cannot be undone.
          </p>
          <div className="mt-4">
            <Button
              variant="destructive"
              onClick={() => setDeleteOpen(true)}
            >
              Delete this project
            </Button>
          </div>

          <DeleteProjectDialog
            project={project.data}
            open={deleteOpen}
            onOpenChange={setDeleteOpen}
            onDeleted={() => navigate("/projects", { replace: true })}
          />
        </Card>
      )}

      {!isOwner && (
        <p className="text-xs text-muted-foreground">
          Only project owners can edit settings or delete the project.
        </p>
      )}
    </div>
    </PageContainer>
  );
}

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
