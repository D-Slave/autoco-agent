import type { Skill } from "@/lib/types";

let counter = 0;

export function skillId(n: number): string {
  return n.toString(16).padStart(32, "0");
}

export function makeSkill(over: Partial<Skill> = {}): Skill {
  counter += 1;
  return {
    id: skillId(counter + 100),
    name: `skill-${counter}`,
    description: "",
    sourceKind: "UPLOAD",
    source: { uploadedAt: "2026-12-06T00:00:00Z" },
    license: "MIT",
    stages: ["design"],
    trustedStages: [],
    contentHash: "a".repeat(64),
    enabled: true,
    builtin: false,
    version: 1,
    fileCount: 1,
    totalSize: 1000,
    createdAt: "2026-12-06T00:00:00Z",
    updatedAt: "2026-12-06T00:00:00Z",
    ...over,
  };
}

export const BUILTIN = makeSkill({ id: skillId(1), name: "기본 설계", sourceKind: "BUILTIN", source: {}, builtin: true });
