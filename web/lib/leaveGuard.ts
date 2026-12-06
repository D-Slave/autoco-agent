// 저장하지 않은 변경이 있을 때 화면 안 이동을 확인한다(브라우저 닫기·새로 고침은 beforeunload).

let guardMessage: string | null = null;

export function setLeaveGuard(message: string | null): void {
  guardMessage = message;
}

export function leaveGuardActive(): boolean {
  return guardMessage !== null;
}

/** 떠나도 되면 true. 막혀 있으면 확인 창을 띄운다. 떠나기로 하면 가드를 푼다. */
export function confirmLeave(confirmImpl: (message: string) => boolean = (m) => window.confirm(m)): boolean {
  if (guardMessage === null) return true;
  const ok = confirmImpl(guardMessage);
  if (ok) guardMessage = null;
  return ok;
}
