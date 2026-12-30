export async function api<T>(action: string, args: object = {}): Promise<T> {
  const response = await fetch("terminal", {
    method: "POST",
    headers: { "X-Canvas": "terminal" },
    body: JSON.stringify({ action, ...args }),
  });
  if (!response.ok) throw new Error("Terminal connection unavailable");
  const result = await response.json();
  if (result.error) throw new Error(result.error);
  return result;
}
