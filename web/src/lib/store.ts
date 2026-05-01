import { create } from "zustand";
import { persist } from "zustand/middleware";

export type View = "search" | "library" | "observability" | "settings";

type State = {
  apiKey: string;
  view: View;
  selectedStoreIds: string[];
  setApiKey: (k: string) => void;
  setView: (v: View) => void;
  setSelectedStoreIds: (ids: string[]) => void;
  toggleStore: (id: string) => void;
};

export const useStore = create<State>()(
  persist(
    (set, get) => ({
      apiKey: "",
      view: "search",
      selectedStoreIds: [],
      setApiKey: (apiKey) => set({ apiKey }),
      setView: (view) => set({ view }),
      setSelectedStoreIds: (selectedStoreIds) => set({ selectedStoreIds }),
      toggleStore: (id) => {
        const ids = get().selectedStoreIds;
        set({
          selectedStoreIds: ids.includes(id)
            ? ids.filter((x) => x !== id)
            : [...ids, id],
        });
      },
    }),
    { name: "rag-engine-ui" },
  ),
);
