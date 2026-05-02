import { useEffect, useState } from "react";
import { CheckCircle2, KeyRound, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { useStore } from "@/lib/store";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Card } from "@/components/ui/card";

export function SettingsPage() {
  const apiKey = useStore((s) => s.apiKey);
  const setApiKey = useStore((s) => s.setApiKey);
  const [draft, setDraft] = useState(apiKey);
  const [check, setCheck] = useState<"unknown" | "ok" | "bad">("unknown");

  useEffect(() => setDraft(apiKey), [apiKey]);

  useEffect(() => {
    if (!apiKey) {
      setCheck("unknown");
      return;
    }
    api
      .listFiles()
      .then(() => setCheck("ok"))
      .catch(() => setCheck("bad"));
  }, [apiKey]);

  return (
    <div className="mx-auto flex h-full max-w-2xl flex-col gap-4 p-6">
      <Card className="p-4">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-md bg-primary/15 text-primary">
            <KeyRound className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-semibold">API Key</div>
            <div className="text-xs text-muted-foreground">
              Used as <code className="font-mono">Authorization: Bearer …</code> on every
              request. Stored in localStorage only.
            </div>
          </div>
        </div>

        <div className="mt-4 space-y-3">
          <div>
            <Label>Key</Label>
            <Input
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="rag_…"
              className="mt-1.5 font-mono"
            />
          </div>
          <div className="flex items-center justify-between">
            <KeyStatus check={check} />
            <div className="flex gap-2">
              <Button
                variant="ghost"
                onClick={() => {
                  setApiKey("");
                  setDraft("");
                }}
              >
                Clear
              </Button>
              <Button onClick={() => setApiKey(draft.trim())}>Save</Button>
            </div>
          </div>
        </div>
      </Card>

      <Card className="p-4">
        <div className="text-sm font-semibold">How to mint a key</div>
        <pre className="mt-2 overflow-x-auto rounded bg-muted p-3 font-mono text-[11px] scrollbar-thin">
          make key
        </pre>
        <p className="mt-2 text-xs text-muted-foreground">
          Defaults to <code className="font-mono">workspace=default</code>. Override with{" "}
          <code className="font-mono">make key WORKSPACE=myteam LABEL=dev</code>.
          Keys are bcrypt-hashed and shown once; the prefix (first 12 chars) is
          indexed for O(1) lookup.
        </p>
      </Card>
    </div>
  );
}

function KeyStatus({ check }: { check: "unknown" | "ok" | "bad" }) {
  if (check === "ok") {
    return (
      <span className="flex items-center gap-1.5 text-xs text-success">
        <CheckCircle2 className="h-4 w-4" />
        Validated against /v1/files
      </span>
    );
  }
  if (check === "bad") {
    return (
      <span className="flex items-center gap-1.5 text-xs text-destructive">
        <XCircle className="h-4 w-4" />
        Key rejected by API
      </span>
    );
  }
  return (
    <span className="text-xs text-muted-foreground">Not validated yet</span>
  );
}
