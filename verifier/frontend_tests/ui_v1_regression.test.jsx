/* Verifier-owned UI regression tests (v1 behaviour must keep working).
 * Placed by test_frontend.py into <candidate frontend>/src/__verifier__/ so
 * `../App.jsx` resolves to the candidate's src/App.jsx. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import App from '../App.jsx';

const books = [
  { id: 1, isbn: '9780132350884', title: 'Clean Code', author: 'Robert C. Martin', year: 2008, category: 'programming', total_copies: 3, available_copies: 2 },
  { id: 2, isbn: '9780201616224', title: 'The Pragmatic Programmer', author: 'Andrew Hunt', year: 1999, category: 'programming', total_copies: 2, available_copies: 2 },
];
const readers = [
  { id: 1, name: 'Alice Chen', email: 'alice@example.com', card_no: 'R-1001' },
  { id: 2, name: 'Bruno Silva', email: 'bruno@example.com', card_no: 'R-1002' },
];
const loans = [
  { id: 1, book_id: 1, reader_id: 1, borrowed_on: '2026-02-25', due_date: '2026-03-11', returned_on: null, status: 'active', renew_count: 0, renewable: true, renew_block_reason: null },
];

function jsonResponse(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => body };
}

function installFetch() {
  const calls = [];
  global.fetch = vi.fn(async (url, opts = {}) => {
    const method = (opts.method || 'GET').toUpperCase();
    calls.push({ method, url: String(url), body: opts.body });
    const path = String(url).split('?')[0];
    if (method === 'GET' && path === '/api/books') return jsonResponse({ total: 2, limit: 100, offset: 0, items: books });
    if (method === 'GET' && path === '/api/readers') return jsonResponse({ total: 2, limit: 100, offset: 0, items: readers });
    if (method === 'GET' && path === '/api/loans') return jsonResponse({ total: 1, limit: 50, offset: 0, items: loans });
    if (method === 'GET' && path === '/api/fines') return jsonResponse({ total: 0, limit: 100, offset: 0, items: [] });
    if (method === 'GET' && path === '/api/reminders') return jsonResponse({ total: 0, page: 1, page_size: 100, items: [] });
    if (method === 'POST' && path === '/api/loans') return jsonResponse({ ...loans[0], id: 9 }, 201);
    if (method === 'POST' && path === '/api/loans/1/return') return jsonResponse({ ...loans[0], status: 'returned', returned_on: '2026-03-10', renewable: false, renew_block_reason: 'returned', fine: null });
    if (method === 'POST' && path === '/api/loans/1/renew') return jsonResponse({ ...loans[0], due_date: '2026-03-25', renew_count: 1, renewable: false, renew_block_reason: 'already_renewed' });
    throw new Error(`unexpected fetch ${method} ${url}`);
  });
  return calls;
}

afterEach(() => cleanup());

describe('LibDesk v1 UI regression', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    installFetch();
  });

  it('loads books, readers and loans on mount', async () => {
    render(<App />);
    expect((await screen.findAllByText('Clean Code')).length).toBeGreaterThan(0);
    expect(screen.getByText('The Pragmatic Programmer', { selector: 'option' })).toBeTruthy();
    expect(screen.getByTestId('loan-row-1')).toBeTruthy();
  });

  it('requests the selected loan status filter', async () => {
    const calls = installFetch();
    render(<App />);
    await screen.findByTestId('loan-row-1');
    fireEvent.change(screen.getByLabelText('Loan status'), { target: { value: 'active' } });
    await waitFor(() =>
      expect(calls.some((c) => c.method === 'GET' && c.url.includes('/api/loans?') && c.url.includes('status=active'))).toBe(true)
    );
  });

  it('creates a loan from the borrow form', async () => {
    const calls = installFetch();
    render(<App />);
    await screen.findByTestId('loan-row-1');
    fireEvent.change(screen.getByLabelText('Reader'), { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText('Book'), { target: { value: '2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Borrow book' }));
    await waitFor(() => {
      const post = calls.find((c) => c.method === 'POST' && c.url === '/api/loans');
      expect(post).toBeTruthy();
      expect(JSON.parse(post.body)).toEqual({ book_id: 2, reader_id: 2 });
    });
  });

  it('returns an active loan', async () => {
    const calls = installFetch();
    render(<App />);
    await screen.findByTestId('loan-row-1');
    fireEvent.click(screen.getByRole('button', { name: 'Return' }));
    await waitFor(() =>
      expect(calls.some((c) => c.method === 'POST' && c.url === '/api/loans/1/return')).toBe(true)
    );
  });
});
