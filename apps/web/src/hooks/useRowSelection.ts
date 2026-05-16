import { useCallback, useState } from "react";
import type { MouseEvent as ReactMouseEvent } from "react";

export type RowSelectionApi = {
  selected: Set<string>;
  count: number;
  isSelected: (key: string) => boolean;
  /**
   * Google-Drive-style row click. Inspects modifier keys on the event:
   *  - Shift: extend selection from the anchor to this row (additive).
   *  - Meta/Ctrl: toggle this row, leaving others alone; sets new anchor.
   *  - Plain click on the only-selected row: invoke `onOpen` (navigate).
   *  - Plain click otherwise: replace selection with just this row.
   */
  handleClick: (
    key: string,
    event: ReactMouseEvent,
    onOpen?: () => void,
  ) => void;
  /** Additive single-key toggle — used by the row's explicit checkbox so
   *  ticking a box never clears unrelated selections. */
  toggle: (key: string) => void;
  deselect: (key: string) => void;
  selectAll: (keys: string[]) => void;
  clear: () => void;
};

/**
 * Selection state for a list of rows identified by stable string keys.
 * Caller passes the current ordered key list (used to resolve shift-ranges)
 * and decides what "open" means for each row.
 */
export function useRowSelection(orderedKeys: string[]): RowSelectionApi {
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [anchor, setAnchor] = useState<string | null>(null);

  const handleClick = useCallback(
    (key: string, event: ReactMouseEvent, onOpen?: () => void) => {
      const shift = event.shiftKey;
      const meta = event.metaKey || event.ctrlKey;

      if (shift && anchor) {
        const a = orderedKeys.indexOf(anchor);
        const b = orderedKeys.indexOf(key);
        if (a >= 0 && b >= 0) {
          const [from, to] = a < b ? [a, b] : [b, a];
          const range = orderedKeys.slice(from, to + 1);
          // Additive: union with whatever was already selected. Anchor
          // stays put so the user can keep adjusting from the same pivot.
          setSelected((prev) => new Set([...prev, ...range]));
        }
        return;
      }

      if (meta) {
        setSelected((prev) => {
          const next = new Set(prev);
          if (next.has(key)) next.delete(key);
          else next.add(key);
          return next;
        });
        setAnchor(key);
        return;
      }

      // Plain click on the only-selected row → open. Rapid double-click on
      // an unselected row also reaches this branch on the second click,
      // which is why we don't need a separate dblclick handler.
      if (selected.has(key) && selected.size === 1 && onOpen) {
        onOpen();
        return;
      }
      setSelected(new Set([key]));
      setAnchor(key);
    },
    [orderedKeys, anchor, selected],
  );

  const toggle = useCallback((key: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
    setAnchor(key);
  }, []);

  const deselect = useCallback((key: string) => {
    setSelected((prev) => {
      if (!prev.has(key)) return prev;
      const next = new Set(prev);
      next.delete(key);
      return next;
    });
    setAnchor((prev) => (prev === key ? null : prev));
  }, []);

  const selectAll = useCallback((keys: string[]) => {
    setSelected(new Set(keys));
    setAnchor(keys[keys.length - 1] ?? null);
  }, []);

  const clear = useCallback(() => {
    setSelected(new Set());
    setAnchor(null);
  }, []);

  const isSelected = useCallback((key: string) => selected.has(key), [selected]);

  return {
    selected,
    count: selected.size,
    isSelected,
    handleClick,
    toggle,
    deselect,
    selectAll,
    clear,
  };
}
