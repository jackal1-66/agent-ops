-- Source documents and their sections (an article of a law, a question of an FAQ, ...).

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE documents (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- The same text in two languages is one work and two documents.
    work         text NOT NULL CHECK (work ~ '^[a-z0-9-]+$'),
    lang         text NOT NULL CHECK (lang IN ('de', 'fr', 'en')),
    kind         text NOT NULL CHECK (kind IN ('law', 'ordinance', 'directive', 'notice', 'faq', 'page')),
    title        text NOT NULL CHECK (title <> ''),
    short_title  text NOT NULL CHECK (short_title <> ''),
    publisher    text NOT NULL,
    source_url   text NOT NULL,
    licence      text NOT NULL,
    -- NULL for web pages that carry no date.
    version_date date,
    retrieved_at timestamptz NOT NULL,
    sha256       text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    UNIQUE (work, lang),
    -- Target of the foreign key in sections, which keeps sections.lang equal to documents.lang.
    UNIQUE (id, lang)
);

CREATE TABLE sections (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL,
    lang        text NOT NULL,
    ordinal     integer NOT NULL CHECK (ordinal >= 0),
    -- Identifier inside the work, equal in all languages where the source numbers its sections.
    anchor      text NOT NULL CHECK (anchor <> ''),
    label       text NOT NULL,
    heading     text NOT NULL,
    -- Titles of the enclosing chapters, outermost first.
    path        text[] NOT NULL DEFAULT '{}',
    url         text NOT NULL,
    text        text NOT NULL CHECK (text <> ''),
    FOREIGN KEY (document_id, lang) REFERENCES documents (id, lang) ON DELETE CASCADE,
    UNIQUE (document_id, ordinal),
    UNIQUE (document_id, anchor),
    UNIQUE (id, lang)
);
