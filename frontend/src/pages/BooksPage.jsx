import { useEffect, useRef, useState } from 'react';
import { api } from '../api';

function SimilarList({ items }) {
  if (items == null) return <p className="muted">Looking…</p>;
  if (items.length === 0) return <p className="muted">Nothing similar in the catalogue.</p>;
  return (
    <ul className="similar">
      {items.map((s) => (
        <li key={s.id}>
          <strong>{s.title}</strong>
          {` — ${s.author}, sem ${s.semester}, shelf ${s.shelf_location || '—'}`}
        </li>
      ))}
    </ul>
  );
}

function BookCard({ book, extra }) {
  const [similar, setSimilar] = useState(null);
  const [open, setOpen] = useState(false);

  const toggle = async () => {
    setOpen((o) => !o);
    if (!similar) {
      try {
        setSimilar((await api(`/smart/books/${book.id}/similar/`)).results);
      } catch {
        setSimilar([]);
      }
    }
  };

  return (
    <li className="book">
      <div className="book-spine" aria-hidden="true" />
      <div>
        <h2>{book.title}</h2>
        <p>{book.author}</p>
        {extra}
        <dl>
          {book.course_code && (
            <>
              <dt>Course</dt>
              <dd>{book.course_code}</dd>
            </>
          )}
          <dt>Semester</dt>
          <dd>{book.semester}</dd>
          {book.shelf_location && (
            <>
              <dt>Shelf</dt>
              <dd>{book.shelf_location}</dd>
            </>
          )}
          <dt>Copies free</dt>
          <dd className={book.copies_available ? '' : 'count-full'}>{`${book.copies_available} of ${book.copies_total}`}</dd>
        </dl>
        <button type="button" className="link-button" aria-expanded={open} onClick={toggle}>
          {open ? 'Hide similar books' : 'Similar books'}
        </button>
        {open && <SimilarList items={similar} />}
      </div>
    </li>
  );
}

const EXAMPLES = ['graph algorithms', 'sql and transactions', 'neural networks', 'operating systems'];

export default function BooksPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState(null);
  const [searching, setSearching] = useState(false);
  const debounce = useRef(null);

  useEffect(() => {
    api('/books/mine/').then(setData).catch(setError);
  }, []);

  const search = async (q) => {
    const text = q.trim();
    if (text.length < 2) {
      setResults(null);
      return;
    }
    setSearching(true);
    try {
      setResults(await api(`/smart/books/search/?q=${encodeURIComponent(text)}`));
    } catch (err) {
      setResults({ query: text, results: [], error: err.message });
    } finally {
      setSearching(false);
    }
  };

  const onChange = (value) => {
    setQuery(value);
    window.clearTimeout(debounce.current);
    debounce.current = window.setTimeout(() => search(value), 300);
  };
  useEffect(() => () => window.clearTimeout(debounce.current), []);

  if (error) return <p className="form-error" role="alert">{error.message}</p>;
  if (!data) return <p className="page-loading">Loading your books…</p>;

  return (
    <div className="books-page">
      <section className="book-search" aria-label="Search the catalogue">
        <h1 className="page-title">Books</h1>
        <form onSubmit={(e) => { e.preventDefault(); search(query); }} role="search">
          <label htmlFor="book-q">Search the whole catalogue by topic, title or author</label>
          <div className="search-row">
            <input
              id="book-q"
              type="search"
              value={query}
              placeholder="e.g. graph algorithms"
              autoComplete="off"
              onChange={(e) => onChange(e.target.value)}
            />
            <button type="submit" className="btn-primary" disabled={searching}>Search</button>
          </div>
        </form>
        {!results && (
          <p className="muted search-examples">
            {'Try: '}
            {EXAMPLES.map((ex, i) => (
              <span key={ex}>
                {i > 0 && ', '}
                <button type="button" className="link-button" onClick={() => { setQuery(ex); search(ex); }}>{ex}</button>
              </span>
            ))}
            . Spelling mistakes are fine.
          </p>
        )}
      </section>

      {results && (
        <section aria-live="polite">
          <h2 className="section-title">
            {results.results.length
              ? `${results.results.length} match${results.results.length === 1 ? '' : 'es'} for “${results.query}”`
              : `No books match “${results.query}”`}
          </h2>
          <ul className="book-list">
            {results.results.map((b) => (
              <BookCard
                key={b.id}
                book={b}
                extra={(b.matched_topics?.length > 0 || b.in_your_semester) && (
                  <p className="book-tags">
                    {b.in_your_semester && <span className="tag-yours">Your semester</span>}
                    {b.matched_topics?.map((t) => <span key={t}>{t}</span>)}
                  </p>
                )}
              />
            ))}
          </ul>
          <button type="button" className="btn-quiet btn-small" onClick={() => { setQuery(''); setResults(null); }}>
            Back to my semester books
          </button>
        </section>
      )}

      {!results && (
        <section>
          <h2 className="section-title">{`Your semester ${data.semester} books`}</h2>
          <p className="lede">
            {`Picked for ${data.branch}, year ${data.year}, from your roll number. `}
            If this looks wrong, the library desk can correct your branch or semester.
          </p>
          {data.books.length === 0 ? (
            <p className="empty">No books are listed for this semester yet. The library adds them at the start of each term.</p>
          ) : (
            <ul className="book-list">
              {data.books.map((b) => <BookCard key={b.id} book={b} />)}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}
