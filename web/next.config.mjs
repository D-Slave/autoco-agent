/** @type {import('next').NextConfig} */
const nextConfig = {
  // 정적 내보내기: `out/`을 run.sh가 src/autoco_agent/static으로 복사하고 FastAPI가 같은 출처로 제공한다.
  output: "export",
  trailingSlash: true,
  images: { unoptimized: true },
  poweredByHeader: false,
};

export default nextConfig;
