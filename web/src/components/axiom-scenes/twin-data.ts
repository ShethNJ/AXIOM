import type { TwinEdge, TwinNode } from "./scene-types";

export function finishShift(node: TwinNode) {
  if (node.finish === undefined || node.baselineFinish === undefined) return undefined;
  return node.finish - node.baselineFinish;
}

export function adjacentNodes(edges: readonly TwinEdge[], id: string, direction: "upstream" | "downstream") {
  const start = direction === "upstream" ? "to" : "from";
  const end = direction === "upstream" ? "from" : "to";
  const map = new Map<string, string[]>();
  for (const edge of edges) map.set(edge[start], [...(map.get(edge[start]) ?? []), edge[end]]);
  const visited = new Set([id]);
  const queue = [id];
  for (const node of queue) {
    for (const neighbor of map.get(node) ?? []) {
      if (!visited.has(neighbor)) {
        visited.add(neighbor);
        queue.push(neighbor);
      }
    }
  }
  visited.delete(id);
  return visited;
}

export function activityKind(node: TwinNode): NonNullable<TwinNode["kind"]> {
  if (node.kind) return node.kind;
  const label = node.id + " " + node.label;
  if (/commission|energiz|milestone/i.test(label)) return "milestone";
  if (/^SUB-|review|approval/i.test(label)) return "review";
  if (/ship|deliver|haul/i.test(label)) return "delivery";
  if (/inst|integrat|terminat/i.test(label)) return "install";
  return "equipment";
}
