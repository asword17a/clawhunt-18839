import { useEffect, useMemo, useState } from 'react';
import { createLoan, listBooks, listLoans, listReaders, returnLoan } from './api.js';

const BOOK_COLUMNS = ['Title', 'ISBN', 'Available'];

export default function App() {
  const [books, setBooks] = useState([]);
  const [readers, setReaders] = useState([]);
  const [loans, setLoans] = useState([]);
  const [statusFilter, setStatusFilter] = useState('');
  const [readerId, setReaderId] = useState('');
  const [bookId, setBookId] = useState('');
  const [error, setError] = useState('');

  const bookById = useMemo(() => Object.fromEntries(books.map((b) => [b.id, b])), [books]);
  const readerById = useMemo(() => Object.fromEntries(readers.map((r) => [r.id, r])), [readers]);

  async function refresh(activeStatus = statusFilter) {
    try {
      const [bookPage, readerPage, loanPage] = await Promise.all([
        listBooks({ limit: 100 }),
        listReaders(),
        listLoans(activeStatus ? { status: activeStatus } : {}),
      ]);
      setBooks(bookPage.items);
      setReaders(readerPage.items);
      setLoans(loanPage.items);
      setError('');
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    refresh(statusFilter);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [statusFilter]);

  async function handleBorrow(event) {
    event.preventDefault();
    if (!readerId || !bookId) return;
    try {
      await createLoan(Number(bookId), Number(readerId));
      setBookId('');
      await refresh(statusFilter);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleReturn(loanId) {
    try {
      await returnLoan(loanId);
      await refresh(statusFilter);
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <div className="page">
      <h1>LibDesk</h1>
      <p className="subtitle">Library lending desk</p>
      {error ? <p role="alert">{error}</p> : null}

      <section className="panel">
        <h2>Borrow a book</h2>
        <form className="borrow-form" onSubmit={handleBorrow}>
          <label>
            Reader
            <select aria-label="Reader" value={readerId} onChange={(e) => setReaderId(e.target.value)}>
              <option value="">Select reader</option>
              {readers.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Book
            <select aria-label="Book" value={bookId} onChange={(e) => setBookId(e.target.value)}>
              <option value="">Select book</option>
              {books.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.title}
                </option>
              ))}
            </select>
          </label>
          <button type="submit">Borrow book</button>
        </form>
      </section>

      <section className="panel">
        <h2>Loans</h2>
        <label>
          Loan status
          <select
            aria-label="Loan status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">All</option>
            <option value="active">Active</option>
            <option value="returned">Returned</option>
          </select>
        </label>
        {loans.length === 0 ? (
          <p>No loans found.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Book</th>
                <th>Reader</th>
                <th>Borrowed</th>
                <th>Due</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {loans.map((loan) => (
                <tr key={loan.id} data-testid={`loan-row-${loan.id}`}>
                  <td>{bookById[loan.book_id]?.title || `#${loan.book_id}`}</td>
                  <td>{readerById[loan.reader_id]?.name || `#${loan.reader_id}`}</td>
                  <td>{loan.borrowed_on}</td>
                  <td>{loan.due_date}</td>
                  <td>{loan.status}</td>
                  <td>
                    {loan.status === 'active' ? (
                      <button type="button" onClick={() => handleReturn(loan.id)}>
                        Return
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel">
        <h2>Books</h2>
        <table>
          <thead>
            <tr>
              {BOOK_COLUMNS.map((c) => (
                <th key={c}>{c}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {books.map((book) => (
              <tr key={book.id} data-testid={`book-row-${book.id}`}>
                <td>{book.title}</td>
                <td>{book.isbn}</td>
                <td>
                  {book.available_copies}/{book.total_copies}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
