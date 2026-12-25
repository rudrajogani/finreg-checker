"""The search tests need the database running and scripts/index_regulations.py done."""

import psycopg
import pytest

from app.retrieval import connect, fuse, search


@pytest.fixture(scope="module")
def conn():
    try:
        connection = connect()
        ready = connection.execute("SELECT to_regclass('regulation_chunks')").fetchone()[0]
    except psycopg.OperationalError:
        pytest.skip("database is not running")
    if not ready:
        pytest.skip("regulations are not indexed yet")
    with connection:
        yield connection


def test_fuse_rewards_appearing_in_both_lists():
    scores = fuse([[1, 2, 3], [4, 2, 5]])
    assert max(scores, key=scores.get) == 2


def test_finds_by_meaning_without_shared_key_words(conn):
    matches = search(conn, "Who has to approve an advert before it is published?", "brochure")
    assert matches[0].citation.startswith("2210(b)(1)")


@pytest.mark.parametrize("query, expected", [
    ("2210(d)(1)(B)", "2210(d)(1)(B)"), ("what does 2210(e) say", "2210(e)"), ("SEC 206(4)-1(a)(5)", "206(4)-1(a)(5)")])
def test_exact_citation_comes_first(conn, query, expected):
    assert search(conn, query, "brochure")[0].citation == expected


def test_can_spam_is_never_used_for_a_brochure(conn):
    query = "Can we charge people to unsubscribe from commercial email?"
    assert all(m.regulation != "CAN-SPAM Rule" for m in search(conn, query, "brochure", limit=20))
    assert search(conn, query, "email")[0].regulation == "CAN-SPAM Rule"


@pytest.mark.parametrize("query", ["", "   ", "???", "' OR 1=1; --", "& | !"])
def test_odd_queries_do_not_crash(conn, query):
    search(conn, query, "brochure")
