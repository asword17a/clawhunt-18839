/* Verifier-owned UI tests for the new requirement-change features (R1-R5):
 * renew button state, reservation queue positions, fine notice, reminders,
 * import error table. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import App from '../App.jsx';

const books = [
  { id: 1, isbn: '9780132350884', title: 'Clean Code', author: 'Robert C. Martin', year: 2008, category: 'programming', total_copies: 3, available_copies: 2 },
  { id: 3, isbn: '9780262033848', title: 'Introduction to Algorithms', author: 'Thomas H. Cormen', year: 2009, category: 'algorithms', total_copies: 1, available_copies: 0 },
];
const readers = [
  { id: 1, name: 'Alice Chen', email: 'alice@example.com', card_no: 'R-1001' },
  { id: 2, name: 'Bruno Silva', email: 'bruno@example.com', card_no: 'R-1002' },
];
const loans = [
  { id: 1, book_id: 1, reader_id: 1, borrowed_on: '2026-02-25', due_date: '2026-03-11', returned_on: null, status: 'active', renew_count: 0, renewable: true, renew_block_reason: null },
  { id: 2, book_id: 3, reader_id: 2, borrowed_on: '2026-02-20', due_date: '2026-03-06', returned_on: null, status: 'active', renew_count: 1, renewable: false, renew_block_reason: 'already_renewed' },
  { id: 3, book_id: 3, reader_id: 1, borrowed_on: '2026-02-18', due_date: '2026-03-04', returned_on: null, status: 'active', renew_count: 0, renewable: false, renew_block_reason: 'overdue' },
];
const fines = [
  { id: 7, loan_id: 2, reader_id: 2, amount_cents: 200, days_overdue: 4, status: 'unpaid', created_at: '2026-03-10T09:00:00Z', paid_at: null },
];
const reminders = [
  { loan_id: 2, book_id: 3, book_title: 'Introduction to Algorithms', reader_id: 2, reader_name: 'Bruno Silva', due_date: '2026-03-06', days_until_due: -4, segment: 'overdue', renew_count: 1 },
  { loan_id: 1, book_id: 1, book_title: 'Clean Code', reader_id: 1, reader_name: 'Alice Chen', due_date: '2026-03-11', days_until_due: 1, segment: 'due_soon', renew_count: 0 },
];
const queueItems = [
  { id: 11, book_id: 3, reader_id: 1, status: 'ready', position: 1, created_at: '2026-03-09T08:00:00Z', ready_at: '2026-03-10T08:00:00Z', expires_at: '2026-03-11T08:00:00Z' },
  { id: 12, book_id: 3, reader_id: 2, status: 'waiting', position: 2, created_at: '2026-03-10T08:30:00Z', ready_at: null, expires_at: null },
];

function jsonResponse(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => body };
}

function installFetch({ importResponse } = {}) {
  const calls = [];
  global.fetch = vi.fn(async (url, opts = {}) => {
    const method = (opts.method || 'GET').toUpperCase();
    calls.push({ method, url: String(url), body: opts.body });
    const path = String(url).split('?')[0];
    if (method === 'GET' && path === '/api/books') return jsonResponse({ total: 2, limit: 100, offset: 0, items: books });
    if (method === 'GET' && path === '/api/readers') return jsonResponse({ total: 2, limit: 100, offset: 0, items: readers });
    if (method === 'GET' && path === '/api/loans') return jsonResponse({ total: 3, limit: 50, offset: 0, items: loans });
    if (method === 'GET' && path === '/api/fines') return jsonResponse({ total: 1, limit: 100, offset: 0, items: fines });
    if (method === 'GET' && path === '/api/reminders') return jsonResponse({ total: 2, page: 1, page_size: 100, items: reminders });
    if (method === 'GET' && path === '/api/books/3/reservations') return jsonResponse({ book_id: 3, total: 2, items: queueItems });
    if (method === 'POST' && path === '/api/loans') return jsonResponse({ ...loans[0], id: 9 }, 201);
    if (method === 'POST' && path === '/api/loans/1/renew') return jsonResponse({ ...loans[0], due_date: '2026-03-25', renew_count: 1, renewable: false, renew_block_reason: 'already_renewed' });
    if (method === 'POST' && path === '/api/loans/3/return') return jsonResponse({ ...loans[2], status: 'returned', returned_on: '2026-03-10', renewable: false, renew_block_reason: 'returned', fine: { ...fines[0], id: 8, loan_id: 3, reader_id: 1, amount_cents: 300 } });
    if (method === 'POST' && path === '/api/fines/7/pay') return jsonResponse({ ...fines[0], status: 'paid', paid_at: '2026-03-10T09:05:00Z' });
    if (method === 'DELETE' && path === '/api/reservations/12') return jsonResponse({ ...queueItems[1], status: 'cancelled', position: null });
    if (method === 'POST' && path === '/api/books/import') {
      if (importResponse) return jsonResponse(importResponse.body, importResponse.status);
      return jsonResponse({ imported: 2, books: [] }, 201);
    }
    throw new Error(`unexpected fetch ${method} ${url}`);
  });
  return calls;
}

afterEach(() => cleanup());

describe('LibDesk requirement-change UI', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('disables renew with the reason reported by the API', async () => {
    installFetch();
    render(<App />);
    const renew1 = await screen.findByTestId('renew-btn-1');
    expect(renew1.disabled).toBe(false);
    const renew2 = screen.getByTestId('renew-btn-2');
    expect(renew2.disabled).toBe(true);
    expect(renew2.getAttribute('data-reason')).toBe('already_renewed');
    const renew3 = screen.getByTestId('renew-btn-3');
    expect(renew3.disabled).toBe(true);
    expect(renew3.getAttribute('data-reason')).toBe('overdue');
  });

  it('sends POST /api/loans/{id}/renew when a renewable loan is renewed', async () => {
    const calls = installFetch();
    render(<App />);
    await screen.findByTestId('renew-btn-1');
    fireEvent.click(screen.getByTestId('renew-btn-1'));
    await waitFor(() =>
      expect(calls.some((c) => c.method === 'POST' && c.url === '/api/loans/1/renew')).toBe(true)
    );
  });

  it('shows the fine notice with its amount after returning an overdue loan', async () => {
    installFetch();
    render(<App />);
    const row = await screen.findByTestId('loan-row-3');
    fireEvent.click(within(row).getByRole('button', { name: 'Return' }));
    const notice = await screen.findByTestId('fine-notice');
    expect(notice.getAttribute('data-amount-cents')).toBe('300');
    expect(notice.textContent).toMatch(/3\.00/);
  });

  it('renders the reservation queue with positions and cancels a waiting entry', async () => {
    const calls = installFetch();
    render(<App />);
    fireEvent.click(await screen.findByTestId('queue-btn-3'));
    const pos1 = await screen.findByTestId('reservation-position-11');
    expect(pos1.getAttribute('data-position')).toBe('1');
    const pos2 = screen.getByTestId('reservation-position-12');
    expect(pos2.getAttribute('data-position')).toBe('2');
    expect(screen.getByTestId('reservation-row-11')).toBeTruthy();
    fireEvent.click(screen.getByTestId('cancel-reservation-12'));
    await waitFor(() =>
      expect(calls.some((c) => c.method === 'DELETE' && c.url === '/api/reservations/12')).toBe(true)
    );
  });

  it('lists due/overdue reminders with their segment', async () => {
    installFetch();
    render(<App />);
    const overdue = await screen.findByTestId('reminder-row-2');
    expect(overdue.getAttribute('data-segment')).toBe('overdue');
    expect(screen.getByTestId('reminder-row-1').getAttribute('data-segment')).toBe('due_soon');
    expect(screen.getByTestId('reminders-list')).toBeTruthy();
  });

  it('pays an unpaid fine from the fines panel', async () => {
    const calls = installFetch();
    render(<App />);
    const row = await screen.findByTestId('fine-row-7');
    expect(row.getAttribute('data-amount-cents')).toBe('200');
    fireEvent.click(screen.getByTestId('pay-fine-btn-7'));
    await waitFor(() =>
      expect(calls.some((c) => c.method === 'POST' && c.url === '/api/fines/7/pay')).toBe(true)
    );
  });

  it('shows the import error table for a 422 validation report', async () => {
    installFetch({
      importResponse: {
        status: 422,
        body: {
          detail: 'Books import validation failed',
          imported: 0,
          errors: [
            { line: 2, field: 'isbn', code: 'isbn_checksum', message: 'ISBN-13 check digit is invalid' },
            { line: 3, field: 'year', code: 'year_range', message: 'Year must be between 1900 and 2026' },
          ],
        },
      },
    });
    render(<App />);
    await screen.findByTestId('queue-btn-3');
    fireEvent.change(screen.getByLabelText('Books CSV'), { target: { value: 'isbn,title\nbad' } });
    fireEvent.click(screen.getByRole('button', { name: 'Import books' }));
    const first = await screen.findByTestId('import-error-row-0');
    const second = screen.getByTestId('import-error-row-1');
    expect(first.getAttribute('data-line')).toBe('2');
    expect(first.getAttribute('data-field')).toBe('isbn');
    expect(first.getAttribute('data-code')).toBe('isbn_checksum');
    expect(second.getAttribute('data-line')).toBe('3');
    expect(second.getAttribute('data-code')).toBe('year_range');
  });

  it('shows the imported count after a successful CSV import', async () => {
    installFetch();
    render(<App />);
    await screen.findByTestId('queue-btn-3');
    fireEvent.change(screen.getByLabelText('Books CSV'), { target: { value: 'isbn,title,author,year,category,total_copies' } });
    fireEvent.click(screen.getByRole('button', { name: 'Import books' }));
    const ok = await screen.findByTestId('import-success');
    expect(ok.getAttribute('data-imported')).toBe('2');
  });
});
