export function newPasswordError(value: string): string {
  if (Array.from(value).length < 8) return '密码至少8个字符'
  if (new TextEncoder().encode(value).length > 1024) return '密码过长，请缩短后重试'
  return ''
}
