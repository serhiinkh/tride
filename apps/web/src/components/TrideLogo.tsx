import { cn } from "@/lib/utils";

type Props = {
  className?: string;
};

export function TrideLogo({ className }: Props) {
  return (
    <svg
      viewBox="0 0 100 100"
      xmlns="http://www.w3.org/2000/svg"
      className={cn("size-6", className)}
      aria-hidden="true"
    >
      <polygon fill="currentColor" points="10,14 50,30 90,14 90,29 50,45 10,29" />
      <polygon fill="currentColor" points="30,42 50,50 70,42 70,57 50,65 30,57" />
      <polygon fill="currentColor" points="30,62 50,70 70,62 70,77 50,85 30,77" />
    </svg>
  );
}
