import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import App from './App.jsx';

const books = [
  { id: 1, isbn: '9780132350884', title: 'Clean Code', author: 'Robert C. Martin', year: 2008, category: 'programming', total_copies: 3, available_copies: 2 },
  { id: 2, isbn: '9780201616224', title: 'The Pragmatic Programmer', author: 'Andrew Hunt', year: 1999, category: 'programming', total_copies: 2, available_copies: 2 },
];

const readers = [
  { id: 1, name: 'Alice Chen', email: 'alice@example.com', card_no: 'R-1001' },
  { id: 2, name: 'Bruno Silva', email: 'bruno@example.com', card_no: 'R-1002' },
];

const loans = [
  { id: 1, book_id: 1, reader_id: 1, borrowed_on: '2026-02-25', due_date: '2026-03-11', returned_on: null, status: 'active' },
];

function jsonResponse(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => body };
}

function installFetch() {
  global.fetch = vi.fn(async (url, opts = {}) => {
    const method = (opts.method || 'GET').toUpperCase();
    if (method === 'GET' && url.startsWith('/api/books')) return jsonResponse({ total: books.length, limit: 100, offset: 0, items: books });
    if (method === 'GET' && url.startsWith('/api/readers')) return jsonResponse({ total: readers.length, limit: 100, offset: 0, items: readers });
    if (method === 'GET' && url.startsWith('/api/loans')) return jsonResponse({ total: loans.length, limit: 50, offset: 0, items: loans });
    if (method === 'POST' && url === '/api/loans') return jsonResponse({ ...loans[0], id: 9 }, 201);
    if (method === 'POST' && url.endsWith('/return')) return jsonResponse({ ...loans[0], status: 'returned', returned_on: '2026-03-10' });
    throw new Error(`unexpected fetch ${method} ${url}`);
  });
}

describe('LibDesk v1 UI', () => {
  beforeEach(() => {
    installFetch();
  });

  it('loads books, readers and loans on mount', async () => {
    render(<App />);
    expect((await screen.findAllByText('Clean Code')).length).toBeGreaterThan(0);
    expect(screen.getAllByText('The Pragmatic Programmer').length).toBeGreaterThan(0);
    expect(screen.getByText('Alice Chen', { selector: 'option' })).toBeTruthy();
    expect(screen.getByTestId('loan-row-1')).toBeTruthy();
  });

  it('requests the selected loan status filter', async () => {
    render(<App />);
    await screen.findByTestId('loan-row-1');
    fireEvent.change(screen.getByLabelText('Loan status'), { target: { value: 'active' } });
    await waitFor(() =>
      expect(global.fetch.mock.calls.some(([url]) => String(url).includes('/api/loans?') && String(url).includes('status=active'))).toBe(true)
    );
  });

  it('creates a loan from the borrow form', async () => {
    render(<App />);
    await screen.findByTestId('loan-row-1');
    fireEvent.change(screen.getByLabelText('Reader'), { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText('Book'), { target: { value: '2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Borrow book' }));
    await waitFor(() => {
      const post = global.fetch.mock.calls.find(([url, opts]) => url === '/api/loans' && opts && opts.method === 'POST');
      expect(post).toBeTruthy();
      expect(JSON.parse(post[1].body)).toEqual({ book_id: 2, reader_id: 2 });
    });
  });

  it('returns an active loan', async () => {
    render(<App />);
    await screen.findByTestId('loan-row-1');
    fireEvent.click(screen.getByRole('button', { name: 'Return' }));
    await waitFor(() =>
      expect(global.fetch.mock.calls.some(([url, opts]) => url === '/api/loans/1/return' && opts.method === 'POST')).toBe(true)
    );
  });
});
