import { useState } from "react";
import type { OrbitControls } from "./studio";

export function useOrbitControls() {
  const [controls, update] = useState<OrbitControls>({ angle: 0, zoom: 1, revision: 0 });
  return { controls, update };
}
