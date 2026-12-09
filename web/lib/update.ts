import type { UpdateDisabledReason, UpdateReport } from "@/lib/types";

/** 릴리스 링크는 고정 레포의 `vX.Y.Z` 태그 페이지만(서버가 만든 주소라도 한 번 더 본다). */
const RELEASE_URL = /^https:\/\/github\.com\/D-Slave\/autoco-agent\/releases\/tag\/v\d{1,6}\.\d{1,6}\.\d{1,6}$/;

export function safeReleaseUrl(url: string | null | undefined): string | null {
  return url && RELEASE_URL.test(url) ? url : null;
}

/** 띠를 보일지: 켜져 있고, 더 새 버전이 있고, 그 버전의 띠를 닫지 않았을 때. */
export function updateBannerVisible(report: UpdateReport | null | undefined): boolean {
  return Boolean(report && report.enabled && report.newer === true && report.latest && !report.dismissed);
}

export const UPDATE_DISABLED_TEXT: Record<UpdateDisabledReason, string> = {
  setting: "설정에서 껐습니다.",
  env: "환경변수 AUTOCO_AGENT_NO_UPDATE_CHECK로 껐습니다.",
  git: "개발용 git 체크아웃이라 기본으로 꺼져 있습니다. 켜면 릴리스 번호와 비교합니다.",
  host: "github.com이 아닌 GitHub 호스트를 쓰고 있어 확인하지 않습니다.",
};
