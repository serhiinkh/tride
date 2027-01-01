import {
  Callout as BaseCallout,
  CalloutDescription,
  CalloutTitle,
} from 'fumadocs-ui/components/callout';
import type { ComponentProps } from 'react';

/** Warnings are an orange box with an emoji before the title. The other types look as usual. */
export function Callout(props: ComponentProps<typeof BaseCallout>) {
  if (props.type !== 'warn' && props.type !== 'warning') return <BaseCallout {...props} />;
  return (
    <div
      className="my-4 flex flex-col gap-2 rounded-xl border px-4 py-3 text-sm text-fd-card-foreground"
      style={{
        background: 'color-mix(in srgb, var(--color-fd-warning) 12%, transparent)',
        borderColor: 'color-mix(in srgb, var(--color-fd-warning) 40%, transparent)',
      }}
    >
      {props.title && (
        <CalloutTitle>
          <span className="me-1.5">⚠️</span>
          {props.title}
        </CalloutTitle>
      )}
      <CalloutDescription className="text-fd-foreground/85">{props.children}</CalloutDescription>
    </div>
  );
}
