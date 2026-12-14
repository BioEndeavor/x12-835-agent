/**
 * Every call to the backend. No component talks to fetch directly.
 *
 * The session id is returned by /analyze and sent back on every later call,
 * because the server holds each caller's file against it.
 */

const BASE = '/api';

async function post(path, options) {
  const reply = await fetch(`${BASE}${path}`, { method: 'POST', ...options });
  const body = await reply.json().catch(() => ({}));
  if (!reply.ok) {
    throw new Error(body.detail || `Request failed (${reply.status})`);
  }
  return body;
}

/** Check the API is up and find out which samples it can load. */
export async function health() {
  const reply = await fetch(`${BASE}/health`);
  if (!reply.ok) throw new Error('The API is not running.');
  return reply.json();
}

/** Analyse an uploaded file. Returns the run, which may be awaiting review. */
export function analyzeFile(file, agent, model) {
  const form = new FormData();
  form.append('file', file);
  form.append('agent', agent);
  form.append('model', model);
  return post('/analyze', { body: form });
}

/** Analyse one of the bundled samples. */
export function analyzeSample(sample, agent, model) {
  const form = new FormData();
  form.append('sample', sample);
  form.append('agent', agent);
  form.append('model', model);
  return post('/analyze', { body: form });
}

/** Approve or reject a paused run. */
export function review(threadId, sessionId, approved, note = '') {
  return post(`/review/${threadId}`, {
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId, approved, note }),
  });
}

/** Ask one question about the loaded file. */
export function ask(sessionId, question, agent, model) {
  return post('/ask', {
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId, question, agent, model }),
  });
}
