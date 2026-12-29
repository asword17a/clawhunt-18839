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

export function renewLoan(loanId) {
  return request(`/loans/${loanId}/renew`, { method: 'POST' });
}

export function listBookReservations(bookId) {
  return request(`/books/${bookId}/reservations`);
}

export function createReservation(bookId, readerId) {
  return request(`/books/${bookId}/reservations`, {
    method: 'POST',
    body: JSON.stringify({ reader_id: readerId }),
  });
}

export function cancelReservation(reservationId) {
  return request(`/reservations/${reservationId}`, { method: 'DELETE' });
}

export function listFines({ status, limit = 50, offset = 0 } = {}) {
  const params = new URLSearchParams();
  if (status) params.set('status', status);
  params.set('limit', String(limit));
  params.set('offset', String(offset));
  return request(`/fines?${params.toString()}`);
}

export function payFine(fineId) {
  return request(`/fines/${fineId}/pay`, { method: 'POST' });
}

export function listReminders({ segment, page = 1, page_size = 50 } = {}) {
  const params = new URLSearchParams();
  if (segment) params.set('segment', segment);
  params.set('page', String(page));
  params.set('page_size', String(page_size));
  return request(`/reminders?${params.toString()}`);
}

export function importBooks(csvText) {
  return request('/books/import', {
    method: 'POST',
    body: JSON.stringify({ csv_text: csvText }),
  });
}
