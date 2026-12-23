-- Searchable passages: a section, or a part of a long section.

CREATE TABLE chunks (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    section_id bigint NOT NULL,
    lang       text NOT NULL,
    ordinal    integer NOT NULL CHECK (ordinal >= 0),
    -- Document, article and heading: a paragraph alone often does not say what it is about.
    context    text NOT NULL,
    text       text NOT NULL CHECK (text <> ''),
    embedding  vector(1024) NOT NULL,
    -- PostgreSQL keeps this column up to date. The CASE is needed because generated columns only
    -- allow immutable expressions, and a cast from text to regconfig is not immutable.
    tsv        tsvector NOT NULL GENERATED ALWAYS AS (
        to_tsvector(
            CASE lang
                WHEN 'de' THEN 'german'::regconfig
                WHEN 'fr' THEN 'french'::regconfig
                ELSE 'english'::regconfig
            END,
            context || ' ' || text
        )
    ) STORED,
    FOREIGN KEY (section_id, lang) REFERENCES sections (id, lang) ON DELETE CASCADE,
    UNIQUE (section_id, ordinal)
);

CREATE INDEX chunks_tsv_idx ON chunks USING gin (tsv);
CREATE INDEX chunks_embedding_idx ON chunks USING hnsw (embedding vector_cosine_ops);

-- In how many chunks of a language each word stem occurs: rare words must weigh more.
-- Refreshed at the end of each ingestion.
CREATE MATERIALIZED VIEW lexeme_stats AS
SELECT c.lang, t.lexeme, count(*) AS chunk_count
FROM chunks AS c
CROSS JOIN LATERAL unnest(c.tsv) AS t
GROUP BY c.lang, t.lexeme;

CREATE UNIQUE INDEX lexeme_stats_key ON lexeme_stats (lang, lexeme);

-- Number of chunks and mean length (word stems, with repetitions) for each language.
CREATE MATERIALIZED VIEW lang_stats AS
SELECT
    c.lang,
    count(*) AS chunk_count,
    avg(l.length)::double precision AS mean_length
FROM chunks AS c
CROSS JOIN LATERAL (
    SELECT coalesce(sum(cardinality(t.positions)), 0) AS length FROM unnest(c.tsv) AS t
) AS l
GROUP BY c.lang;

CREATE UNIQUE INDEX lang_stats_key ON lang_stats (lang);
