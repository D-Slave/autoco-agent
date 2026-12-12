// E2E 준비: run.sh와 같은 방식으로 앱을 띄운다(임시 데이터 폴더, 빈 포트, --no-browser).
// - PATH 맨 앞에 가짜 claude·gh·codex(tests/fakes) 폴더를 두고, 그 밖에는 node·pnpm·python3 링크만 있는 폴더와
//   시스템 폴더(/usr/bin 등)만 둔다. 진짜 gh·claude·codex가 PATH 어디에도 없음을 확인한 뒤 띄운다.
// - GitHub 원격은 로컬 bare 레포(AUTOCO_AGENT_GITHUB_URL=file://...), 환경변수는 처음부터 새로 만든다
//   (GH_HOST·GH_TOKEN·ANTHROPIC_API_KEY 같은 값을 물려받지 않는다). 프록시는 닫힌 로컬 포트로 둬서
//   프록시를 따르는 도구가 실수로 인터넷에 나가려 하면 실패하게 한다.
// - 그 전에 run.sh를 한 번 띄웠다 꺼서 .venv 설치·화면 빌드를 끝내 둔다(gh·claude·codex가 PATH에 아예 없는 상태로).
// - 터미널에 찍힌 열쇠 주소를 읽어 테스트에 넘긴다(AUTOCO_E2E_STATE 파일).
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { createWriteStream, existsSync, mkdirSync, mkdtempSync, readdirSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { delimiter, join, resolve } from "node:path";
import type { FullConfig } from "@playwright/test";

export const ROOT = resolve(__dirname, "..");
const READY_TIMEOUT_MS = 300_000; // 화면을 처음 빌드하면 오래 걸린다
const SYSTEM_PATH = ["/usr/bin", "/bin", "/usr/sbin", "/sbin"];
const REAL_TOOLS = ["gh", "claude", "codex"];
const DEAD_PROXY = "http://127.0.0.1:9"; // discard 포트(아무도 듣지 않음)

export interface E2EState {
  baseUrl: string;
  keyUrl: string;
  key: string;
  port: number;
  home: string;
  /** 서버의 HOME(시험 폴더). 레포 화면의 폴더 고르기는 이 아래만 본다 */
  userHome: string;
  fakeBin: string;
  remotes: string;
  path: string;
  log: string;
}

function freePort(): Promise<number> {
  return new Promise((resolvePort, reject) => {
    const server = createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      const port = typeof address === "object" && address ? address.port : 0;
      server.close(() => resolvePort(port));
    });
  });
}

function which(name: string): string {
  const out = execFileSync("/bin/sh", ["-c", 'command -v "$1"', "sh", name], { encoding: "utf8" }).trim();
  if (!out) throw new Error(`${name} not found on PATH`);
  return realpathSync(out);
}

/** 파이썬 3.11+: 이미 있는 .venv의 파이썬, 없으면 PATH의 python3(CI의 setup-python). */
function findPython(): string {
  const venv = join(ROOT, ".venv", "bin", "python");
  if (existsSync(venv)) return realpathSync(venv);
  for (const name of ["python3.13", "python3.12", "python3.11", "python3"]) {
    try {
      const path = which(name);
      execFileSync(path, ["-c", "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"]);
      return path;
    } catch {
      // 다음 후보
    }
  }
  throw new Error("Python 3.11+ not found");
}

/** node·pnpm·python3만 링크한 폴더(진짜 gh·claude·codex가 같은 폴더(/opt/homebrew/bin 등)에 있어도 딸려 오지 않게). */
function makeToolsDir(dir: string): void {
  mkdirSync(dir);
  symlinkSync(which("node"), join(dir, "node"));
  try {
    symlinkSync(which("pnpm"), join(dir, "pnpm"));
  } catch {
    symlinkSync(which("corepack"), join(dir, "corepack"));
  }
  // run.sh는 파이썬 3.11+를 찾는다
  symlinkSync(findPython(), join(dir, "python3"));
}

/** PATH의 어느 폴더에도 gh·claude·codex가 없어야 한다(except: 가짜 폴더). */
function assertNoTools(pathDirs: string[], except?: string): void {
  for (const dir of pathDirs) {
    if (dir === except || !existsSync(dir)) continue;
    const names = new Set(readdirSync(dir));
    for (const tool of REAL_TOOLS) {
      if (names.has(tool)) throw new Error(`real ${tool} found on E2E PATH in ${dir}`);
    }
  }
}

/** 가짜 폴더 밖에는 gh·claude·codex가 없고, 가짜 폴더에는 셋 다 있다. */
function assertOnlyFakes(pathDirs: string[], fakeBin: string): void {
  assertNoTools(pathDirs, fakeBin);
  for (const tool of REAL_TOOLS) {
    if (!existsSync(join(fakeBin, tool))) throw new Error(`fake ${tool} missing`);
  }
}

function waitForKeyUrl(child: ChildProcess, logPath: string): Promise<string> {
  return new Promise((resolveUrl, reject) => {
    let buffer = "";
    const log = createWriteStream(logPath);
    const timer = setTimeout(() => reject(new Error(`app not ready in time (log: ${logPath})`)), READY_TIMEOUT_MS);
    const onData = (chunk: Buffer) => {
      log.write(chunk);
      buffer += chunk.toString("utf8");
      const match = /^\s+(http:\/\/127\.0\.0\.1:\d+\/#key=[A-Za-z0-9_-]+)\s*$/m.exec(buffer);
      if (match) {
        clearTimeout(timer);
        resolveUrl(match[1]);
      }
    };
    child.stdout?.on("data", onData);
    child.stderr?.on("data", (chunk: Buffer) => log.write(chunk));
    child.once("exit", (code) => {
      clearTimeout(timer);
      reject(new Error(`run.sh exited early (code ${code}, log: ${logPath})`));
    });
  });
}

async function stop(child: ChildProcess): Promise<void> {
  if (child.exitCode !== null || child.pid === undefined) return;
  const exited = new Promise<void>((done) => child.once("exit", () => done()));
  try {
    process.kill(-child.pid, "SIGTERM"); // run.sh와 서버(같은 프로세스 그룹)
  } catch {
    return;
  }
  const timeout = new Promise<"timeout">((done) => setTimeout(() => done("timeout"), 15_000));
  if ((await Promise.race([exited, timeout])) === "timeout") {
    try {
      process.kill(-child.pid, "SIGKILL");
    } catch {
      // 이미 끝남
    }
  }
}

function baseEnv(pathDirs: string[], home: string): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = {
    PATH: pathDirs.join(delimiter),
    HOME: process.env.HOME ?? home,
    USER: process.env.USER ?? "",
    LOGNAME: process.env.LOGNAME ?? "",
    SHELL: "/bin/sh",
    TMPDIR: process.env.TMPDIR ?? "/tmp",
    LANG: "en_US.UTF-8",
    AUTOCO_AGENT_HOME: home,
    NEXT_TELEMETRY_DISABLED: "1",
    PNPM_HOME: process.env.PNPM_HOME ?? "",
    COREPACK_HOME: process.env.COREPACK_HOME ?? "",
    CI: process.env.CI ?? "",
  };
  for (const key of Object.keys(env)) if (env[key] === "") delete env[key];
  return env;
}

async function startRunSh(env: NodeJS.ProcessEnv, port: number, logPath: string): Promise<{ child: ChildProcess; keyUrl: string }> {
  const child = spawn("/bin/bash", [join(ROOT, "run.sh"), "--no-browser", "--port", String(port)], {
    cwd: ROOT,
    env,
    detached: true,
    stdio: ["ignore", "pipe", "pipe"],
  });
  try {
    return { child, keyUrl: await waitForKeyUrl(child, logPath) };
  } catch (error) {
    await stop(child);
    throw error;
  }
}

export default async function globalSetup(_config: FullConfig): Promise<() => Promise<void>> {
  const root = realpathSync(mkdtempSync(join(tmpdir(), "autoco-agent-e2e-")));
  const tools = join(root, "tools");
  makeToolsDir(tools);

  // 1) 준비: run.sh가 .venv 설치·화면 빌드를 끝내게 한 번 띄웠다가 바로 끈다(패키지 색인 접속은 여기서만).
  //    PATH에 gh·claude·codex가 아예 없다(가짜도 진짜도). 이 서버에는 요청을 보내지 않는다.
  const prepPath = [tools, ...SYSTEM_PATH];
  assertNoTools(prepPath);
  const prep = await startRunSh(baseEnv(prepPath, join(root, "prep-data")), await freePort(), join(root, "prepare.log"));
  await stop(prep.child);

  // 2) 가짜 세상과 진짜 실행: 가짜 gh·claude·codex만 PATH에, 프록시는 닫힌 포트
  const world = JSON.parse(
    execFileSync(join(ROOT, ".venv", "bin", "python"), [join(ROOT, "e2e", "make_world.py"), root], {
      cwd: ROOT,
      encoding: "utf8",
    }),
  ) as { bin: string; remotes: string };
  const pathDirs = [world.bin, tools, ...SYSTEM_PATH];
  assertOnlyFakes(pathDirs, world.bin);

  for (const dir of ["gh-config", "claude-config", "codex-home", "user-home"]) mkdirSync(join(root, dir));
  const home = join(root, "data");
  // 서버의 홈 폴더도 시험 폴더로: 레포 화면의 폴더 고르기가 내 진짜 홈을 보이지 않게(P4 4.2)
  const userHome = join(root, "user-home");
  const port = await freePort();
  const env: NodeJS.ProcessEnv = {
    ...baseEnv(pathDirs, home),
    HOME: userHome,
    AUTOCO_AGENT_GITHUB_URL: `file://${world.remotes}`,
    // 샌드박스 안에서 도는 노드(설계 v3 등)의 가짜 claude도 호출 기록을 남기게(시험 전용 설정)
    AUTOCO_AGENT_TEST_SANDBOX_WRITE: world.bin,
    // 테스트마다 알림을 따로 확인한다(1분 묶기를 끈다)
    AUTOCO_AGENT_NOTIFY_GROUP_SECONDS: "0",
    // PR 리뷰 반영 노드가 몇 분이 아니라 몇 초마다 리뷰를 읽게(시험 전용)
    AUTOCO_AGENT_TEST_GITHUB_POLL_SECONDS: "3",
    GH_CONFIG_DIR: join(root, "gh-config"),
    CLAUDE_CONFIG_DIR: join(root, "claude-config"),
    CODEX_HOME: join(root, "codex-home"),
    HTTPS_PROXY: DEAD_PROXY,
    HTTP_PROXY: DEAD_PROXY,
    ALL_PROXY: DEAD_PROXY,
    https_proxy: DEAD_PROXY,
    http_proxy: DEAD_PROXY,
    all_proxy: DEAD_PROXY,
    NO_PROXY: "127.0.0.1,localhost",
    no_proxy: "127.0.0.1,localhost",
  };
  const logPath = join(root, "run.log");
  const { child, keyUrl } = await startRunSh(env, port, logPath);
  const key = new URL(keyUrl).hash.replace(/^#key=/, "");
  const state: E2EState = {
    baseUrl: `http://127.0.0.1:${port}`,
    keyUrl,
    key,
    port,
    home,
    userHome,
    fakeBin: world.bin,
    remotes: world.remotes,
    path: env.PATH ?? "",
    log: logPath,
  };
  const statePath = join(root, "state.json");
  writeFileSync(statePath, JSON.stringify(state), { mode: 0o600 });
  process.env.AUTOCO_E2E_STATE = statePath;

  return async () => {
    await stop(child);
    if (process.env.AUTOCO_E2E_KEEP === "1") {
      console.log(`E2E folder kept: ${root}`);
    } else {
      rmSync(root, { recursive: true, force: true });
    }
  };
}
