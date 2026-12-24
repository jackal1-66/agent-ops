-- Search uses vectors and re-ranking only. Keywords added nothing: most questions are in another language
-- than the documents, and word stems only match within one language.

DROP MATERIALIZED VIEW lexeme_stats;
DROP MATERIALIZED VIEW lang_stats;
-- Its index goes with it.
ALTER TABLE chunks DROP COLUMN tsv;
