import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { mode } from "@/api/hooks";
import type { MissionView } from "@/api/mission";

export function useMissionActions() {
  const client = useQueryClient();
  const busy = useRef(false);
  const operation = useMutation({
    mutationFn: async (request: () => Promise<MissionView>) => {
      if (busy.current) throw new Error("A mission operation is already in progress.");
      busy.current = true;
      const key = [mode(), "v6"];
      try {
        await client.cancelQueries({ queryKey: key });
        const view = await request();
        client.setQueryData([...key, "mission", view.mission_id], view);
        client.setQueryData<MissionView[]>([...key, "missions"], (old) =>
          [view, ...(old ?? []).filter((item) => item.mission_id !== view.mission_id)]);
        void client.invalidateQueries({ queryKey: key });
        return view;
      } finally {
        busy.current = false;
      }
    },
    retry: false,
  });
  return operation;
}
