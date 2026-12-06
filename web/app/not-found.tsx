import Link from "next/link";

export default function NotFound() {
  return (
    <main>
      <h1>없는 화면입니다</h1>
      <p>
        <Link href="/">흐름 목록으로</Link>
      </p>
    </main>
  );
}
