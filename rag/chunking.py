"""
rag/chunking.py

Stage 2a of the dual-representation pipeline (Section 4.1) — the
VECTOR side. Converts ParsedElement objects (rag/ingestion.py output)
into Chunk objects ready for embedding into Qdrant.

Design rules (see Step 5 discussion):
- Tables are NEVER split — one table becomes exactly one chunk, no matter
  its size, because splitting mid-row destroys the row/column relationships
  that table-aware parsing was built to preserve.
- Narrative text IS split, using token-based sizing (not character-based),
  since the downstream consumer (embedding model, LLM context window) both
  budget in tokens.
- Every chunk is tagged with `section_title` — the nearest preceding Title
  element — so retrieval results carry human-readable context, not just
  a raw page number.
"""

from dataclasses import dataclass, field

import tiktoken
from langchain_text_splitters import RecursiveCharacterTextSplitter

from rag.ingestion import ParsedElement, ElementKind

# Chunk sizing, in tokens. 400/60 is a reasonable starting point for dense
# technical prose (soil science papers run long, information-dense
# sentences) — small enough for precise retrieval, with enough overlap
# that a sentence split across a chunk boundary isn't orphaned from context.
CHUNK_SIZE_TOKENS = 400
CHUNK_OVERLAP_TOKENS = 60

_ENCODING = tiktoken.get_encoding("cl100k_base")


@dataclass
class Chunk:
    chunk_id: str
    text: str
    kind: ElementKind                 # NARRATIVE or TABLE
    source_document: str
    section_title: str | None
    page_number: int | None
    token_count: int
    metadata: dict = field(default_factory=dict)


def _token_len(text: str) -> int:
    return len(_ENCODING.encode(text))


MIN_TITLE_LENGTH = 4  # filters stray single/double-character "titles" like "F"

def _is_plausible_title(text: str) -> bool:
    """
    Cheap guard against Title-misclassification noise (running header
    fragments, drop-caps, stray characters). Not a full heading detector —
    just filters the worst offenders so section_title metadata stays
    trustworthy enough for citation purposes.
    """
    stripped = text.strip()
    return len(stripped) >= MIN_TITLE_LENGTH


def _make_splitter() -> RecursiveCharacterTextSplitter:
    """
    Token-aware splitter. We use tiktoken's encoder as the length function
    so chunk boundaries respect actual token budgets, not character counts
    (a technical soil-science sentence and a casual one differ a lot in
    tokens-per-character, so character-based sizing would be inconsistent).
    """
    return RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE_TOKENS,
        chunk_overlap=CHUNK_OVERLAP_TOKENS,
        length_function=_token_len,
        separators=["\n\n", "\n", ". ", " ", ""],
    )


def chunk_elements(elements: list[ParsedElement]) -> list[Chunk]:
    """
    Converts a document's ParsedElements into retrieval-ready Chunks.

    Walks elements in order, tracking the most recent Title as section
    context. Narrative text is buffered and flushed (split) whenever a
    Table or a new Title is hit, so narrative chunks never silently
    straddle a table or a section boundary.
    """
    splitter = _make_splitter()
    chunks: list[Chunk] = []
    chunk_counter = 0

    current_section: str | None = None
    narrative_buffer: list[str] = []
    buffer_page: int | None = None

    def flush_narrative_buffer():
        nonlocal chunk_counter, narrative_buffer, buffer_page
        if not narrative_buffer:
            return
        full_text = "\n\n".join(narrative_buffer)
        for piece in splitter.split_text(full_text):
            chunk_counter += 1
            chunks.append(
                Chunk(
                    chunk_id=f"{elements[0].source_document}-{chunk_counter:04d}",
                    text=piece,
                    kind=ElementKind.NARRATIVE,
                    source_document=elements[0].source_document if elements else "",
                    section_title=current_section,
                    page_number=buffer_page,
                    token_count=_token_len(piece),
                )
            )
        narrative_buffer = []
        buffer_page = None

    for el in elements:
        if el.kind == ElementKind.TITLE:
            flush_narrative_buffer()
            if _is_plausible_title(el.text):
                current_section = el.text.strip()

        elif el.kind == ElementKind.TABLE:
            flush_narrative_buffer()
            chunk_counter += 1
            chunks.append(
                Chunk(
                    chunk_id=f"{el.source_document}-{chunk_counter:04d}",
                    text=el.text,               # kept whole, HTML intact
                    kind=ElementKind.TABLE,
                    source_document=el.source_document,
                    section_title=current_section,
                    page_number=el.page_number,
                    token_count=_token_len(el.text),
                )
            )

        elif el.kind == ElementKind.NARRATIVE:
            if buffer_page is None:
                buffer_page = el.page_number
            narrative_buffer.append(el.text)

        # ElementKind.OTHER is intentionally dropped — headers/footers/
        # page numbers etc. add noise, not retrieval value.

    flush_narrative_buffer()
    return chunks


if __name__ == "__main__":
    from rag.ingestion import parse_corpus

    corpus = parse_corpus()
    for filename, elements in corpus.items():
        chunks = chunk_elements(elements)
        n_narrative = sum(1 for c in chunks if c.kind == ElementKind.NARRATIVE)
        n_table = sum(1 for c in chunks if c.kind == ElementKind.TABLE)
        avg_tokens = sum(c.token_count for c in chunks) / len(chunks) if chunks else 0
        print(
            f"{filename}: {len(chunks)} chunks "
            f"({n_narrative} narrative, {n_table} table), "
            f"avg {avg_tokens:.0f} tokens/chunk"
        )