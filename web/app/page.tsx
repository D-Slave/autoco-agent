// 자리표시 화면(P0 태스크 1). 실제 화면(흐름 편집·실행)은 태스크 6에서 만든다.
// 계약: docs/specs/2026-12-06-p0-api.md
export default function Home() {
  return (
    <main style={{ fontFamily: "system-ui, sans-serif", padding: 24 }}>
      <h1>autoco-agent</h1>
      <p>서버가 실행 중입니다. 화면은 준비 중입니다.</p>
    </main>
  );
}
