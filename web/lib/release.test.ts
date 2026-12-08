import { describe, expect, it } from "vitest";
import { versionText } from "@/components/AppShell";

describe("versionText", () => {
  it("릴리스 묶음은 버전만, git 체크아웃은 개발용임을 덧붙인다", () => {
    expect(versionText({ version: "0.2.0", install: "release" })).toBe("autoco-agent 0.2.0");
    expect(versionText({ version: "0.2.0", install: "git" })).toBe("autoco-agent 0.2.0 (개발용 git 체크아웃)");
  });
});
