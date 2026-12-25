/** Props a test can change. */
export function state<T extends object>(props: T): T {
  const now = $state(props)
  return now
}
