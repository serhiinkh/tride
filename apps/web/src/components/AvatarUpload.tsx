import { useId, useRef } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Avatar } from "@/components/Avatar";
import { Button } from "@/components/ui/button";
import { avatarApi, ApiError } from "@/lib/api";

export function AvatarUpload({url,name,path,label}: {url?: string|null; name:string; path:string; label:string}) {
  const input = useRef<HTMLInputElement>(null);
  const id = useId();
  const qc = useQueryClient();
  const update = useMutation({mutationFn:(file:File|undefined) => avatarApi.update(path,file), onSuccess:() => {
    qc.invalidateQueries({queryKey:['projects']});
    qc.invalidateQueries({queryKey:['auth','me']});
    toast.success('Avatar updated');
  }, onError:(err) => toast.error('Could not update avatar',{description:err instanceof ApiError ? err.detail() : 'Try again.'})});
  return <div className="space-y-2">
    <p id={id} className="text-sm font-medium">{label}</p>
    <div className="flex flex-wrap items-center gap-3">
      <Avatar url={url} name={name} className="size-12" />
      <input ref={input} type="file" className="sr-only" tabIndex={-1} aria-labelledby={id} accept="image/png,image/jpeg,image/webp" disabled={update.isPending} onChange={(event) => {
        const file=event.target.files?.[0];
        event.target.value='';
        if (!file) return;
        if (file.size>2*1024*1024) {toast.error('Choose an image smaller than 2 MB.'); return;}
        update.mutate(file);
      }} />
      <Button type="button" variant="outline" size="sm" disabled={update.isPending} onClick={() => input.current?.click()}>{update.isPending ? 'Updating…' : 'Upload image'}</Button>
      {url && <Button type="button" variant="ghost" size="sm" disabled={update.isPending} onClick={() => update.mutate(undefined)}>Remove</Button>}
    </div>
    <p className="text-xs text-muted-foreground">PNG, JPEG, or WebP up to 2 MB. Images are cropped to a square.</p>
  </div>;
}
