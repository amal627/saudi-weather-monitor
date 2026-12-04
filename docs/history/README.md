# Recorded source and execution revisions

The original execution identifiers in logs, screenshots, the report and source
indexes identify the revisions actually executed. `commit-id-map.csv` maps those
source and execution revisions to the current history.

On 3 December 2026, eight automatic bot Co-Authored-By trailers were removed while
preserving primary author and committer metadata, dates and file contents.
The original Claude-Session metadata remains.

A later publication cleanup withdrew internal team material from published
snapshots. The map covers source and execution history; withdrawn publication-only
snapshots are omitted. Application source, SQL, tests, recorded evidence and human
author records remain intact. Recovery copies are retained locally.

On 4 December 2026, academic email addresses exposing student IDs were replaced
in author/committer contact metadata with the ID-based noreply addresses of the
four GitHub accounts supplied by the team. Author and committer names, timestamps,
messages (apart from contact redaction) and application source were preserved.
Public contact fields in historical collaboration logs were also redacted.
The mapping includes aliases from both the original execution history and the
earlier published history. The current public author CSV omits the email column.
The original unredacted handoff remains in the team’s private local archive.

Use a fresh clone of the current public `main` when continuing work. This avoids
reintroducing retired contact metadata or the withdrawn private guide.
