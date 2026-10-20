import { create } from "zustand";
export const useSyncStore = create<{
  autoFollow: boolean;
  setAutoFollow: (value: boolean) => void;
}>((set) => ({
  autoFollow: true,
  setAutoFollow: (autoFollow) => set({ autoFollow }),
}));
