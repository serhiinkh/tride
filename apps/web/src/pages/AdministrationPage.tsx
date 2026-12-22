import { Link } from "react-router-dom";

import { PageContainer } from "@/components/PageContainer";
import { PageHeader } from "@/components/PageHeader";
import { AIActivitySection } from "@/components/AIActivitySection";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useAuth } from "@/hooks/useAuth";

export function AdministrationPage() {
  const { user, isLoading } = useAuth();
  if (isLoading) return null;
  if (!user?.is_admin) {
    return <PageContainer>
      <Card className="flex flex-col items-start gap-3 p-6" role="alert">
        <h1 className="text-base font-semibold">Administrator access required</h1>
        <p className="text-sm text-muted-foreground">Only system administrators can view AI activity across Tride.</p>
        <Button asChild variant="outline"><Link to="/projects">Back to projects</Link></Button>
      </Card>
    </PageContainer>;
  }
  return <PageContainer>
    <div className="max-w-5xl space-y-4">
      <PageHeader title="Administration" description="System-wide activity across Tride." />
      <div className="grid gap-6 md:grid-cols-[12rem_1fr]">
        <nav className="flex flex-wrap gap-1 md:flex-col" aria-label="Administration sections">
          <Button asChild variant="secondary" className="justify-start"><Link to="/admin/ai-activity" aria-current="page">AI activity</Link></Button>
        </nav>
        <div className="min-w-0"><AIActivitySection /></div>
      </div>
    </div>
  </PageContainer>;
}
