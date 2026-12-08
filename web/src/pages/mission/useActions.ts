import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { mode } from "@/api/hooks";
import type { MissionView } from "@/api/mission";

type PublishView = (view: MissionView) => void;

export function useMissionActions() {
  const client = useQueryClient();
  const busy = useRef(false);
  const operation = useMutation({
    mutationFn: async (request: (publish: PublishView) => Promise<MissionView>) => {
      if (busy.current) throw new Error("A mission operation is already in progress.");
      busy.current = true;
      const key = [mode(), "v6"];
      const publish: PublishView = (view) => {
        client.setQueryData([...key, "mission", view.mission_id], view);
        client.setQueryData<MissionView[]>([...key, "missions"], (old) =>
          [view, ...(old ?? []).filter((item) => item.mission_id !== view.mission_id)]);
      };
      try {
        await client.cancelQueries({ queryKey: key });
        const view = await request(publish);
        publish(view);
        return view;
      } finally {
        busy.current = false;
        void client.invalidateQueries({ queryKey: key });
      }
    },
    retry: false,
  });
  return operation;
}
