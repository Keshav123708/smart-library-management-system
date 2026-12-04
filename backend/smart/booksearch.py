"""Smart book search: TF-IDF over title, author, course and topic keywords.

Word n-grams catch topics ("graph algorithms"), character n-grams forgive
typos ("operting systms"). The index is rebuilt whenever the book table
changes (cheap: a few hundred rows).
"""
import re
import threading

from django.db.models import Count, Max

from library.models import Book

_lock = threading.Lock()
_index = {'signature': None}
CHAR_WEIGHT = 0.8  # character n-grams: tolerance for typos

STOPWORDS = {'book', 'books', 'on', 'about', 'for', 'the', 'a', 'an', 'of', 'to', 'i', 'need',
             'want', 'find', 'me', 'some', 'any', 'good', 'textbook', 'textbooks', 'learn',
             'study', 'studying', 'in', 'and', 'with', 'is', 'are', 'there', 'please', 'show'}


def _normalise_text(text):
    """Lower-case and fold simple plurals so "graphs" matches "graph"."""
    words = re.findall(r"[a-z0-9+#]+", text.lower())
    return ' '.join(w[:-1] if len(w) > 4 and w.endswith('s') and not w.endswith('ss') else w for w in words)


def _document(book):
    parts = [book.title, book.title, book.author, book.course_code, book.keywords,
             book.keywords, f'semester {book.semester}', book.branch or 'all branches']
    return _normalise_text(' '.join(p for p in parts if p))


def _signature():
    agg = Book.objects.aggregate(n=Count('id'), last=Max('id'))
    return (agg['n'], agg['last'])


def _build():
    from scipy.sparse import hstack
    from sklearn.feature_extraction.text import TfidfVectorizer

    books = list(Book.objects.all().order_by('id'))
    docs = [_document(b) for b in books]
    if not docs:
        return {'books': [], 'matrix': None}
    words = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words='english')
    chars = TfidfVectorizer(analyzer='char_wb', ngram_range=(3, 5), sublinear_tf=True)
    matrix = hstack([words.fit_transform(docs), CHAR_WEIGHT * chars.fit_transform(docs)]).tocsr()
    return {'books': books, 'matrix': matrix, 'words': words, 'chars': chars}


def _get_index():
    sig = _signature()
    with _lock:
        if _index.get('signature') != sig:
            _index.clear()
            _index.update(_build())
            _index['signature'] = sig
        return dict(_index)


def invalidate():
    with _lock:
        _index['signature'] = None


def _query_vector(index, query):
    from scipy.sparse import hstack

    q = _normalise_text(query)
    return hstack([index['words'].transform([q]), CHAR_WEIGHT * index['chars'].transform([q])]).tocsr()


def _normalise(vectors):
    from sklearn.preprocessing import normalize

    return normalize(vectors)


def search(query, limit=8, semester=None, branch=None):
    """Return ``[(book, score, matched_topics)]`` best first."""
    query = ' '.join(w for w in (query or '').split() if w.lower() not in STOPWORDS) or (query or '')
    query = query.strip()
    index = _get_index()
    if not query or index['matrix'] is None:
        return []
    matrix = _normalise(index['matrix'])
    q = _normalise(_query_vector(index, query))
    scores = (matrix @ q.T).toarray().ravel()
    terms = {t for t in _normalise_text(query).split() if len(t) > 2}
    results = []
    for i in scores.argsort()[::-1]:
        score = float(scores[i])
        if score < 0.08:
            break
        book = index['books'][i]
        if semester and book.semester != semester:
            continue
        if branch is not None and book.branch not in (branch, ''):
            continue
        topics = [k.strip() for k in book.keywords.split(',')
                  if k.strip() and any(t in _normalise_text(k) for t in terms)]
        results.append((book, round(score, 3), topics[:3]))
        if len(results) >= limit:
            break
    return results


def similar(book_id, limit=4):
    index = _get_index()
    ids = [b.id for b in index['books']]
    if book_id not in ids or index['matrix'] is None:
        return []
    matrix = _normalise(index['matrix'])
    i = ids.index(book_id)
    scores = (matrix @ matrix[i].T).toarray().ravel()
    out = []
    for j in scores.argsort()[::-1]:
        if j == i:
            continue
        if scores[j] < 0.05:
            break
        out.append((index['books'][j], round(float(scores[j]), 3)))
        if len(out) >= limit:
            break
    return out
