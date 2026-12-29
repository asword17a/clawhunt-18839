import { useEffect, useMemo, useState } from 'react';
import {
  cancelReservation,
  createLoan,
  createReservation,
  importBooks,
  listBookReservations,
  listBooks,
  listFines,
  listLoans,
  listReaders,
  listReminders,
  payFine,
  renewLoan,
  returnLoan,
} from './api.js';

const BOOK_COLUMNS = ['Title', 'ISBN', 'Available'];

export default function App() {
  const [books, setBooks] = useState([]);
  const [readers, setReaders] = useState([]);
  const [loans, setLoans] = useState([]);
  const [fines, setFines] = useState([]);
  const [reminders, setReminders] = useState([]);
  const [queue, setQueue] = useState(null);
  const [statusFilter, setStatusFilter] = useState('');
  const [readerId, setReaderId] = useState('');
  const [bookId, setBookId] = useState('');
  const [csvText, setCsvText] = useState('');
  const [importResult, setImportResult] = useState(null);
  const [fineNotice, setFineNotice] = useState(null);
  const [error, setError] = useState('');

  const bookById = useMemo(() => Object.fromEntries(books.map((b) => [b.id, b])), [books]);
  const readerById = useMemo(() => Object.fromEntries(readers.map((r) => [r.id, r])), [readers]);

  async function refresh(activeStatus = statusFilter) {
    try {
      const [bookPage, readerPage, loanPage, finePage, reminderPage] = await Promise.all([
        listBooks({ limit: 100 }),
        listReaders(),
        listLoans(activeStatus ? { status: activeStatus } : {}),
        listFines({ status: 'unpaid', limit: 100 }),
        listReminders({ page_size: 100 }),
      ]);
      setBooks(bookPage.items);
      setReaders(readerPage.items);
      setLoans(loanPage.items);
      setFines(finePage.items);
      setReminders(reminderPage.items);
      setError('');
    } catch (err) {
      setError(err.message);
    }
  }

  async function refreshQueue(queueBookId) {
    if (!queueBookId) return;
    try {
      const data = await listBookReservations(queueBookId);
      setQueue(data);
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
      await refreshQueue(queue?.book_id);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleReturn(loanId) {
    try {
      const returned = await returnLoan(loanId);
      setFineNotice(returned.fine || null);
      await refresh(statusFilter);
      await refreshQueue(queue?.book_id);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleRenew(loanId) {
    try {
      await renewLoan(loanId);
      await refresh(statusFilter);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleQueue(queueBookId) {
    setQueue(null);
    await refreshQueue(queueBookId);
  }

  async function handleReserve(targetBookId) {
    if (!readerId) {
      setError('Select a reader before reserving.');
      return;
    }
    try {
      await createReservation(targetBookId, Number(readerId));
      await refresh(statusFilter);
      if (queue?.book_id === targetBookId) await refreshQueue(targetBookId);
      else await refreshQueue(targetBookId);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCancelReservation(reservation) {
    try {
      await cancelReservation(reservation.id);
      await refresh(statusFilter);
      await refreshQueue(reservation.book_id);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handlePayFine(fineId) {
    try {
      await payFine(fineId);
      await refresh(statusFilter);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleImport(event) {
    event.preventDefault();
    setImportResult(null);
    try {
      const result = await importBooks(csvText);
      setImportResult({ ok: true, imported: result.imported, errors: [] });
      await refresh(statusFilter);
    } catch (err) {
      if (err.status === 422 && err.body && Array.isArray(err.body.errors)) {
        setImportResult({ ok: false, imported: 0, errors: err.body.errors });
      } else {
        setError(err.message);
      }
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
        {fineNotice ? (
          <p className="notice" data-testid="fine-notice" data-amount-cents={fineNotice.amount_cents}>
            Overdue fine: ${(fineNotice.amount_cents / 100).toFixed(2)}
          </p>
        ) : null}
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
                <th>Renewals</th>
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
                  <td>{loan.renew_count ?? 0}</td>
                  <td>
                    <button
                      type="button"
                      data-testid={`renew-btn-${loan.id}`}
                      data-reason={loan.renew_block_reason || ''}
                      disabled={!loan.renewable}
                      onClick={() => handleRenew(loan.id)}
                    >
                      Renew
                    </button>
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
              <th />
              <th />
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
                <td>
                  <button type="button" data-testid={`queue-btn-${book.id}`} onClick={() => handleQueue(book.id)}>
                    Queue
                  </button>
                </td>
                <td>
                  <button
                    type="button"
                    data-testid={`reserve-btn-${book.id}`}
                    onClick={() => handleReserve(book.id)}
                  >
                    Reserve
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {queue ? (
          <div data-testid="reservation-queue" data-book-id={queue.book_id}>
            <h3>Reservation queue</h3>
            {queue.items.length === 0 ? (
              <p>No active reservations.</p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>Position</th>
                    <th>Reader</th>
                    <th>Status</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {queue.items.map((item) => (
                    <tr key={item.id} data-testid={`reservation-row-${item.id}`}>
                      <td>
                        <span data-testid={`reservation-position-${item.id}`} data-position={item.position}>
                          Position {item.position}
                        </span>
                      </td>
                      <td>{readerById[item.reader_id]?.name || `#${item.reader_id}`}</td>
                      <td>{item.status}</td>
                      <td>
                        <button
                          type="button"
                          data-testid={`cancel-reservation-${item.id}`}
                          onClick={() => handleCancelReservation(item)}
                        >
                          Cancel
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        ) : null}
      </section>

      <section className="panel">
        <h2>Unpaid fines</h2>
        {fines.length === 0 ? (
          <p>No unpaid fines.</p>
        ) : (
          <table>
            <tbody>
              {fines.map((fine) => (
                <tr key={fine.id} data-testid={`fine-row-${fine.id}`} data-amount-cents={fine.amount_cents}>
                  <td>{readerById[fine.reader_id]?.name || `#${fine.reader_id}`}</td>
                  <td>${(fine.amount_cents / 100).toFixed(2)}</td>
                  <td>
                    <button type="button" data-testid={`pay-fine-btn-${fine.id}`} onClick={() => handlePayFine(fine.id)}>
                      Pay fine
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel">
        <h2>Due &amp; overdue reminders</h2>
        {reminders.length === 0 ? (
          <p>No reminders.</p>
        ) : (
          <ul data-testid="reminders-list">
            {reminders.map((item) => (
              <li key={item.loan_id} data-testid={`reminder-row-${item.loan_id}`} data-segment={item.segment}>
                {item.book_title || `#${item.book_id}`} — due {item.due_date} ({item.days_until_due} day
                {Math.abs(item.days_until_due) === 1 ? '' : 's'})
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel">
        <h2>Import books</h2>
        <form className="import-form" onSubmit={handleImport}>
          <label>
            Books CSV
            <textarea rows={6} aria-label="Books CSV" value={csvText} onChange={(e) => setCsvText(e.target.value)} />
          </label>
          <button type="submit">Import books</button>
        </form>
        {importResult && importResult.ok ? (
          <div data-testid="import-success" data-imported={importResult.imported}>
            Imported {importResult.imported} book(s).
          </div>
        ) : null}
        {importResult && !importResult.ok ? (
          <div className="error-box" data-testid="import-errors">
            <table>
              <thead>
                <tr>
                  <th>Line</th>
                  <th>Field</th>
                  <th>Code</th>
                  <th>Message</th>
                </tr>
              </thead>
              <tbody>
                {importResult.errors.map((item, index) => (
                  <tr
                    key={index}
                    data-testid={`import-error-row-${index}`}
                    data-line={item.line}
                    data-field={item.field}
                    data-code={item.code}
                  >
                    <td>{item.line}</td>
                    <td>{item.field}</td>
                    <td>{item.code}</td>
                    <td>{item.message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </section>
    </div>
  );
}
