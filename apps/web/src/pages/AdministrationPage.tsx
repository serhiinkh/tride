import { Link } from "react-router-dom";

import { PageContainer } from "@/components/PageContainer";
import { PageHeader } from "@/components/PageHeader";
import { AppsSection } from "@/components/AppsSection";
import { ModelsSection } from "@/components/ModelsSection";
import { SystemStatusSection } from "@/components/SystemStatusSection";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useAuth } from "@/hooks/useAuth";

const SECTIONS = {
  system: { label: "System", Content: SystemStatusSection },
  models: { label: "Models", Content: ModelsSection },
  apps: { label: "Apps", Content: AppsSection },
};

export function AdministrationPage({ section }: { section: keyof typeof SECTIONS }) {
  const { user, isLoading } = useAuth();
  if (isLoading) return null;
  if (!user?.is_admin) {
    return <PageContainer>
      <Card className="flex flex-col items-start gap-3 p-6" role="alert">
        <h1 className="text-base font-semibold">Administrator access required</h1>
        <p className="text-sm text-muted-foreground">Only system administrators can open this page.</p>
        <Button asChild variant="outline"><Link to="/projects">Back to projects</Link></Button>
      </Card>
    </PageContainer>;
  }
  const { Content } = SECTIONS[section];
  return <PageContainer>
    <div className="max-w-5xl space-y-4">
      <PageHeader title="Administration" description="System, models and apps across Tride." />
      <div className="grid gap-6 md:grid-cols-[12rem_1fr]">
        <nav className="flex flex-wrap gap-1 md:flex-col" aria-label="Administration sections">
          {Object.entries(SECTIONS).map(([id, { label }]) => (
            <Button key={id} asChild variant={id === section ? "secondary" : "ghost"} className="justify-start">
              <Link to={`/admin/${id}`} aria-current={id === section ? "page" : undefined}>{label}</Link>
            </Button>
          ))}
        </nav>
        <div className="min-w-0"><Content /></div>
      </div>
    </div>
  </PageContainer>;
}
