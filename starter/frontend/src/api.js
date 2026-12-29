const BASE = '/api';

async function request(path, options = {}) {
  const res = await fetch(BASE + path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(body.detail || `Request failed: ${res.status}`);
    err.status = res.status;
    err.body = body;
    throw err;
  }
  return body;
}

export function listBooks({ q, limit = 50, offset = 0 } = {}) {
  const params = new URLSearchParams();
  if (q) params.set('q', q);
  params.set('limit', String(limit));
  params.set('offset', String(offset));
  return request(`/books?${params.toString()}`);
}

export function listReaders() {
  return request('/readers?limit=100&offset=0');
}

export function listLoans({ status, limit = 50, offset = 0 } = {}) {
  const params = new URLSearchParams();
  if (status) params.set('status', status);
  params.set('limit', String(limit));
  params.set('offset', String(offset));
  return request(`/loans?${params.toString()}`);
}

export function createLoan(book_id, reader_id) {
  return request('/loans', { method: 'POST', body: JSON.stringify({ book_id, reader_id }) });
}

export function returnLoan(loanId) {
  return request(`/loans/${loanId}/return`, { method: 'POST' });
}
