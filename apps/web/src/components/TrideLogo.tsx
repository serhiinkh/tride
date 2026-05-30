import { cn } from "@/lib/utils";

type Props = {
  className?: string;
};

export function TrideLogo({ className }: Props) {
  return (
    <svg
      viewBox="0 0 32 32"
      xmlns="http://www.w3.org/2000/svg"
      className={cn("size-6", className)}
      aria-hidden="true"
    >
      <polygon fill="currentColor" points="5,8 11,8 9,16 7,16" />
      <polygon fill="currentColor" points="13,8 19,8 17,26 15,26" />
      <polygon fill="currentColor" points="21,8 27,8 25,16 23,16" />
    </svg>
  );
}
