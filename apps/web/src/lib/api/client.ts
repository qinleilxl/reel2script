let csrf = "";
export function setCsrf(value: string) {
  csrf = value;
}
export class ApiError extends Error {
  constructor(
    public code: string,
    message: string,
    public status: number,
  ) {
    super(message);
  }
}
export async function api<T>(
  path: string,
  options: { method?: string; body?: unknown; key?: string } = {},
): Promise<T> {
  const method = options.method ?? "GET";
  const response = await fetch(`/api/v1${path}`, {
    method,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(method === "GET"
        ? {}
        : {
            "Idempotency-Key": options.key ?? crypto.randomUUID(),
            "X-CSRF-Token": csrf,
          }),
    },
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  const data = await response.json();
  if (!response.ok)
    throw new ApiError(
      data.error?.code ?? "REQUEST_FAILED",
      data.error?.message ??
        (response.status === 422
          ? "请检查输入格式与时间范围"
          : "请求失败，请重试"),
      response.status,
    );
  return data as T;
}
