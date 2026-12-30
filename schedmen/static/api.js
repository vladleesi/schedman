// Talks to the server. Every failure becomes an ApiError whose words can be shown as they are.
export class ApiError extends Error {
  constructor(message, status, data = {}) {
    super(message);
    Object.assign(this, { status, kind: data.kind || '', data });
  }
}

const listeners = new Set();
export const onSignedOut = (listener) => listeners.add(listener);

async function answer(request) {
  const lost = (error) => { throw error.name === 'AbortError' ? error : new ApiError('We couldn’t reach Schedmen. Try again.', 0, { kind: 'offline' }); };
  const response = await request.catch(lost);
  // An answer that was cut off must not pass for an empty one.
  const data = await response.json().catch((error) => response.ok ? lost(error) : {});
  if (response.ok) return data;
  if (response.status === 401 && ['setup', 'signed out'].includes(data.kind)) listeners.forEach((listener) => listener(data.kind));
  throw new ApiError(data.error || 'Something went wrong here. Try again.', response.status, data);
}

const limit = (signal, seconds) => signal ? AbortSignal.any([signal, AbortSignal.timeout(seconds * 1000)]) : AbortSignal.timeout(seconds * 1000);

export const get = (path, query, signal) => answer(fetch('/api/' + path + (query ? '?' + new URLSearchParams(query) : ''),
  { signal: limit(signal, 30), headers: { Accept: 'application/json' } }));

export const post = (path, body = {}, { keepalive = false } = {}) => answer(fetch('/api/' + path, {
  method: 'POST', keepalive, signal: limit(null, 90), body: JSON.stringify(body),
  headers: { 'Content-Type': 'application/json', 'X-Schedmen': '1' },
}));

export const put = (path, body, signal) => answer(fetch('/api/' + path, {
  method: 'PUT', body, signal: limit(signal, 120), headers: { 'X-Schedmen': '1', 'Content-Type': 'application/octet-stream' },
}));

// A fresh key per attempt group: repeating a request with the same key can't plan a post twice.
export const newKey = () => [...crypto.getRandomValues(new Uint8Array(16))].map((byte) => byte.toString(16).padStart(2, '0')).join('');
