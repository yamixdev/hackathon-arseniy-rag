"""Small reviewed lexical families; source text, identifiers and versions stay intact."""

FAMILIES = (
    ("габарит", "габаритн", "габар"),
    ("площадк", "поверхн"),
    ("порядок", "порядк"),
    ("рекомендова", "рекоменду", "рекомендуем", "рекомендац"),
    ("заправк", "заправок"),
)
CANONICAL = {term: family[0] for family in FAMILIES for term in family}
ALTERNATIVES = {family[0]: family for family in FAMILIES}


def canonical(term: str) -> str:
    """Normalize one stem to its reviewed concept without adding required query terms."""
    return CANONICAL.get(term, term)


def alternatives(terms: set[str]) -> set[str]:
    """Also match older indexes containing the original, unnormalized stems."""
    return {variant for term in terms for variant in ALTERNATIVES.get(term, (term,))}
