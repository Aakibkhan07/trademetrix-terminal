/** A message a person can act on, for an API answer whose body is not JSON. */
export function friendlyStatusMessage(status: number): string {
  if (status === 502 || status === 503 || status === 504) {
    return 'The server is starting up. Please try again in a minute.'
  }
  if (status >= 500) return 'Something went wrong on the server. Please try again.'
  return `Request failed: ${status}`
}
