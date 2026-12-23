-- One row per answered question, with the passages the answer cites.

CREATE TABLE requests (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at    timestamptz NOT NULL DEFAULT now(),
    question      text NOT NULL CHECK (question <> ''),
    lang          text NOT NULL CHECK (lang IN ('de', 'fr', 'en')),
    outcome       text NOT NULL CHECK (outcome IN ('answered', 'refused')),
    refusal_reason text CHECK (
        refusal_reason IN ('no_passages', 'not_in_documents', 'no_valid_citation')
    ),
    answer        text NOT NULL,
    model         text NOT NULL,
    retrieval_ms  integer NOT NULL CHECK (retrieval_ms >= 0),
    generation_ms integer NOT NULL CHECK (generation_ms >= 0),
    -- A refusal has a reason, an answer has none.
    CHECK ((outcome = 'refused') = (refusal_reason IS NOT NULL))
);

CREATE INDEX requests_created_at_idx ON requests (created_at);

CREATE TABLE citations (
    request_id bigint NOT NULL REFERENCES requests (id) ON DELETE CASCADE,
    position   integer NOT NULL CHECK (position >= 1),
    -- Re-ingesting a document deletes its sections. The citation keeps its own copy of what was
    -- quoted, and only loses the link.
    section_id bigint REFERENCES sections (id) ON DELETE SET NULL,
    label      text NOT NULL,
    url        text NOT NULL,
    quote      text NOT NULL CHECK (quote <> ''),
    PRIMARY KEY (request_id, position)
);

CREATE INDEX citations_section_id_idx ON citations (section_id);
