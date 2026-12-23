import { useEffect, useState } from "react";
import ReactDiffViewer, {
  DiffMethod,
  type ReactDiffViewerStylesOverride,
} from "react-diff-viewer-continued";

import { cn } from "@/lib/utils";

/** Comparison of two versions of a text file. */
export function TextDiff({
  before,
  after,
  beforeTitle,
  afterTitle,
  split = true,
  className,
}: {
  before: string;
  after: string;
  beforeTitle: string;
  afterTitle: string;
  /** Side by side, or in one column where there is little room. */
  split?: boolean;
  className?: string;
}) {
  const isDarkTheme = useIsDarkTheme();

  return (
    <div
      className={cn(
        "min-w-0 overflow-y-auto overflow-x-hidden text-xs [&_.diff-container]:max-w-full [&_pre]:whitespace-pre-wrap [&_pre]:break-words [&_table]:w-full",
        split ? "[&_table]:table-fixed [&_td]:max-w-0" : "[&_table]:table-auto!",
        className,
      )}
    >
      <ReactDiffViewer
        oldValue={before}
        newValue={after}
        splitView={split}
        hideLineNumbers={!split}
        hideSummary={!split}
        compareMethod={DiffMethod.LINES}
        showDiffOnly
        extraLinesSurroundingDiff={4}
        leftTitle={split ? beforeTitle : undefined}
        rightTitle={split ? afterTitle : undefined}
        disableWorker
        useDarkTheme={isDarkTheme}
        styles={split ? diffViewerStyles : oneColumnStyles}
      />
    </div>
  );
}

function useIsDarkTheme() {
  const [isDark, setIsDark] = useState(() =>
    typeof document === "undefined"
      ? false
      : document.documentElement.classList.contains("dark"),
  );

  useEffect(() => {
    if (typeof document === "undefined") return;

    const root = document.documentElement;
    const observer = new MutationObserver(() => {
      setIsDark(root.classList.contains("dark"));
    });

    observer.observe(root, { attributes: true, attributeFilter: ["class"] });
    setIsDark(root.classList.contains("dark"));

    return () => observer.disconnect();
  }, []);

  return isDark;
}

const diffViewerStyles: ReactDiffViewerStylesOverride = {
  variables: {
    light: {
      diffViewerBackground: "hsl(var(--background))",
      diffViewerColor: "hsl(var(--foreground))",
      diffViewerTitleBackground: "hsl(var(--muted))",
      diffViewerTitleColor: "hsl(var(--foreground))",
      diffViewerTitleBorderColor: "hsl(var(--border))",
      gutterBackground: "hsl(var(--muted))",
      gutterColor: "hsl(var(--muted-foreground))",
      addedBackground: "hsl(142 60% 94%)",
      addedColor: "hsl(var(--foreground))",
      removedBackground: "hsl(0 85% 96%)",
      removedColor: "hsl(var(--foreground))",
      wordAddedBackground: "hsl(142 60% 86%)",
      wordRemovedBackground: "hsl(0 85% 90%)",
    },
    dark: {
      diffViewerBackground: "hsl(var(--background))",
      diffViewerColor: "hsl(var(--foreground))",
      diffViewerTitleBackground: "hsl(var(--muted))",
      diffViewerTitleColor: "hsl(var(--foreground))",
      diffViewerTitleBorderColor: "hsl(var(--border))",
      gutterBackground: "hsl(var(--muted))",
      gutterColor: "hsl(var(--muted-foreground))",
      addedBackground: "hsl(142 45% 18%)",
      addedColor: "hsl(var(--foreground))",
      removedBackground: "hsl(0 55% 18%)",
      removedColor: "hsl(var(--foreground))",
      wordAddedBackground: "hsl(142 55% 28%)",
      wordRemovedBackground: "hsl(0 65% 28%)",
    },
  },
  diffContainer: {
    borderRadius: 0,
    borderWidth: 0,
    maxWidth: "100%",
    minWidth: 0,
    overflowX: "hidden",
    width: "100%",
    pre: {
      maxWidth: "100%",
      overflowWrap: "anywhere",
      whiteSpace: "pre-wrap",
      width: "auto",
    },
    fontFamily:
      'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace',
    fontSize: "12px",
  },
  splitView: {
    tableLayout: "fixed",
    width: "100%",
  },
  content: {
    maxWidth: 0,
    overflow: "hidden",
    width: "50%",
  },
  line: {
    minHeight: "1.5rem",
  },
  lineContent: {
    overflowWrap: "anywhere",
    wordBreak: "break-word",
    whiteSpace: "pre-wrap",
  },
  contentText: {
    lineHeight: "1.5rem",
    overflowWrap: "anywhere",
    wordBreak: "break-word",
    whiteSpace: "pre-wrap",
  },
  gutter: {
    minWidth: "3rem",
  },
  titleBlock: {
    fontWeight: 600,
  },
};

const oneColumnStyles: ReactDiffViewerStylesOverride = {
  ...diffViewerStyles,
  content: { overflow: "hidden", width: "100%" },
};

