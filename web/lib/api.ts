// 같은 출처 API 호출. 쓰기 요청(POST·PUT·PATCH·DELETE)은 X-CSRF-Token을 붙인다(계약 0.2).

export const CSRF_HEADER = "X-CSRF-Token";

export type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

/** 서버 오류 응답(계약 0.1). `extra`에는 코드별로 더 붙는 칸(currentVersion·fields·issues)이 있다. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly extra: Record<string, unknown>;

  constructor(status: number, code: string, message: string, extra: Record<string, unknown> = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.extra = extra;
  }

  get fields(): string[] {
    const value = this.extra.fields;
    return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
  }

  get currentVersion(): number | null {
    const value = this.extra.currentVersion;
    return typeof value === "number" ? value : null;
  }
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** 오류 본문을 ApiError로. 모양이 다르면 상태 코드로만 만든다. */
export async function toApiError(response: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (isRecord(body) && isRecord(body.error)) {
    const { code, message, ...extra } = body.error;
    return new ApiError(
      response.status,
      typeof code === "string" ? code : "UNKNOWN",
      typeof message === "string" ? message : `요청이 실패했습니다(${response.status})`,
      extra,
    );
  }
  return new ApiError(response.status, response.status >= 500 ? "INTERNAL" : "UNKNOWN", `요청이 실패했습니다(${response.status})`);
}

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export interface ApiClientOptions {
  fetchImpl?: FetchLike;
  getCsrf: () => string | null;
  onUnauthenticated?: () => void;
}

export class ApiClient {
  private readonly fetchImpl: FetchLike;
  private readonly getCsrf: () => string | null;
  private readonly onUnauthenticated?: () => void;

  constructor(options: ApiClientOptions) {
    this.fetchImpl = options.fetchImpl ?? ((input, init) => fetch(input, init));
    this.getCsrf = options.getCsrf;
    this.onUnauthenticated = options.onUnauthenticated;
  }

  async request<T>(method: Method, path: string, body?: unknown, raw?: string): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (body !== undefined || raw !== undefined) headers["Content-Type"] = "application/json";
    if (method !== "GET") {
      const csrf = this.getCsrf();
      if (csrf) headers[CSRF_HEADER] = csrf;
    }
    let response: Response;
    try {
      response = await this.fetchImpl(path, {
        method,
        headers,
        credentials: "same-origin",
        cache: "no-store",
        body: raw !== undefined ? raw : body === undefined ? undefined : JSON.stringify(body),
      });
    } catch {
      throw new ApiError(0, "NETWORK", "서버에 연결하지 못했습니다. run.sh가 실행 중인지 확인하세요");
    }
    if (!response.ok) {
      const error = await toApiError(response);
      if (error.status === 401 && error.code === "UNAUTHENTICATED") this.onUnauthenticated?.();
      throw error;
    }
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }

  get<T>(path: string): Promise<T> {
    return this.request<T>("GET", path);
  }

  post<T>(path: string, body?: unknown): Promise<T> {
    return this.request<T>("POST", path, body ?? {});
  }

  /** 글 그대로 보낸다(가져올 파일: JSON이 아니어도 서버가 판단해 IMPORT_INVALID로 답한다). */
  postText<T>(path: string, text: string): Promise<T> {
    return this.request<T>("POST", path, undefined, text);
  }

  put<T>(path: string, body: unknown): Promise<T> {
    return this.request<T>("PUT", path, body);
  }

  patch<T>(path: string, body: unknown): Promise<T> {
    return this.request<T>("PATCH", path, body);
  }

  delete(path: string): Promise<void> {
    return this.request<void>("DELETE", path);
  }
}

/** 사용자에게 보일 오류 문구. 서버 문구는 고정 문구다(사용자 값을 되풀이하지 않는다). */
export function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "알 수 없는 오류가 났습니다";
}
