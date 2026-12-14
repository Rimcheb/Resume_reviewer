# Checking SQLite reads

From the project root after installing the [requirements](../README.md#quick-start),
run the comparison test, then print the exact SQLAlchemy statements, bound
parameters and SQLite plans.

```sh
python -m unittest discover -s tests -p test_query_plans.py
python -c "import sys; sys.path.insert(0, 'tests'); from test_query_plans import compare_reads; compare_reads(True)"
```

The [fixture](../tests/test_query_plans.py) builds a new temporary file, adds
four accounts, 100 résumés, 200 comments and 200 ratings, and runs the same
[storage functions](../backend/sqlite_storage.py) twice. Only the secondary
indexes on résumés and comments change. Primary keys and unique constraints
stay in place. The test compares all returned records and checks selected IDs
and totals independently. The test never takes an existing database path.

## Results on SQLite 3.49.1

| Operation and generated query shape | Without secondary indexes | With the model indexes |
|---|---|---|
| Browse, `share_token IS NULL ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?` | Scan résumés and sort using a temporary B-tree | Scan `ix_resumes_created_at_id` in order. The peer-feedback EXISTS check searches `ix_comments_resume_author` by résumé. |
| My Resumes, `user_id = ?` with the same ordering | Scan and sort | Search `ix_resumes_user_created_at_id` on its leading user column. The rest provides the order. |
| Filter, `canonical_field(target_field) = ?` | Scan and sort | Scan the chronological index and evaluate the field condition. This does not seek directly to a category. |
| Discussion, join comments to users by author, `WHERE resume_id = ? ORDER BY created_at, id` | Scan comments, look up each author by primary key and sort | Search `ix_comments_resume_created_id` and look up authors by primary key. No separate sort in this plan. |
| Ratings, join comments and résumés, require the owner as rater and exclude self and deleted feedback | Scan comments and search the unique rating index | Find comments with `ix_comments_resume_author`, then use the unique pair `(comment_id, rater_id)` for the rating. |
| Reviewer scores, sums and counts restricted by author | Scan comments | Search `ix_comments_author_id` and look up the résumé owner and qualifying rating. |

All submission timestamps tie. Public pages of size three returned 100, 98, 97
and then 96, 95, 94. Private 99 appeared only in its owner's list. The second
Finance page returned 87, 84, 81. Discussion 50 kept comments 99 and 100 and
both ratings. Reviewer 3 kept 100 helpful votes from 100 ratings.

An index costs storage and extra work whenever a row is inserted, deleted or
an indexed value changes. The unique rating pair already supports a lookup
by comment, so another index on just that column would duplicate a prefix.
The two résumé order indexes have different leading columns. A single owner's
timeline and the entire feed need different starting points. The discussion
order and author lookup also serve different paths. No additional production
index or schema change is needed for this comparison.

These are plans on a small fixed fixture. Plan choice can change with the
SQLite version, statistics and data distribution. The test asserts results
instead of exact planner text. It makes no timing or PostgreSQL claim.
