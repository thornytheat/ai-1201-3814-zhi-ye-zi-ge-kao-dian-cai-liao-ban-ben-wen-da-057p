from collections import Counter, defaultdict
from .contracts import Candidate, bm25, content, rank_fuse, reachable, text_counts
from ..candidate_dialogue.service import eligible_terms


def universe(view, request, groups):
    for entry in view.records:
        if entry['kind'] != 'notice' or not reachable(entry, request) or entry['id'] in view.masked:
            continue
        allowed = entry.get('groups', ())
        if allowed and not set(allowed).intersection(groups):
            continue
        yield entry


def query_terms(request):
    included, excluded = eligible_terms(request)
    include = set(text_counts(' '.join(included)))
    exclude = set(text_counts(' '.join(excluded)))
    return include - exclude, exclude


def postings(entries, banned):
    by_id = {}
    keyword_index = defaultdict(dict)
    lengths = {}
    for entry in entries:
        counts = text_counts(content(entry))
        if banned & counts.keys():
            continue
        identity = entry['id']
        by_id[identity] = entry
        lengths[identity] = sum(counts.values())
        for word, count in counts.items():
            keyword_index[word][identity] = count
    return by_id, keyword_index, lengths


def lexical(entries, query, banned):
    index, inverted, lengths = postings(entries, banned)
    if not query or not lengths:
        return []
    mean_length = sum(lengths.values()) / len(lengths)
    frequencies = {term: len(inverted.get(term, {})) for term in query}
    matches = defaultdict(set)
    for term in query:
        for identity in inverted.get(term, {}):
            matches[identity].add(term)
    result = []
    for identity, on in matches.items():
        bag = text_counts(content(index[identity]))
        score = bm25(sorted(on), bag, frequencies, len(lengths), mean_length)
        result.append(Candidate(index[identity], score, ('postings',), frozenset(on)))
    return sorted(result, key=lambda hit: (-hit.strength, hit.identity))


def fuse(lists):
    # Preserve rank rather than combining incompatible scores.
    details = {hit.identity: hit.row for hits in lists.values() for hit in hits}
    evidence = defaultdict(set)
    for hits in lists.values():
        for hit in hits:
            evidence[hit.identity].update(hit.terms)
    fused = rank_fuse({source: (hit.identity for hit in hits) for source, hits in lists.items()})
    return sorted((Candidate(details[identity], score, channels, frozenset(evidence[identity]))
                   for identity, (score, channels) in fused.items()), key=lambda x: (-x.strength, x.identity))



def retrieve(view, request, groups):
    documents = tuple(universe(view, request, groups))
    query, excluded = query_terms(request)
    selected = lexical(documents, query, excluded)
    results = []
    for candidate in selected:
        text = candidate.row.get('text', '')
        excerpt, safest, base = '', (-1, 0), 0
        best_span = None
        for paragraph in text.splitlines(keepends=True):
            compact = paragraph.rstrip('\r\n')
            weight = len(query.intersection(text_counts(compact)))
            evidence_order = (weight, -len(compact))
            if weight and evidence_order > safest:
                excerpt, safest = compact, evidence_order
                best_span = (base, base + len(compact))
            base += len(paragraph)
        if best_span is None:
            continue
        new_attrs = dict(candidate.row.get('attributes', {}), span=list(best_span))
        results.append(Candidate(dict(candidate.row, text=excerpt, attributes=new_attrs),
                                 candidate.strength * safest[0], ('published-notice-line',), candidate.terms))
    return sorted(results, key=lambda hit: (-hit.strength, hit.identity)), {'retrieval': 'notice-line'}


def recall_channel_receipt(candidates, view):
    sources = Counter()
    admission_pairs = set()
    for hit in candidates:
        for channel in hit.channels:
            channel_key = (hit.identity, channel)
            if channel_key in admission_pairs:
                continue
            admission_pairs.add(channel_key)
            sources[channel] += 1
    facets = {}
    for hit in candidates:
        attributes = hit.row.get('attributes', {})
        registration_stage = attributes.get('phase')
        if isinstance(registration_stage, str):
            facets.setdefault('phase', set()).add(registration_stage)
        notice_subject = attributes.get('exam_type')
        if isinstance(notice_subject, str):
            facets.setdefault('exam_type', set()).add(notice_subject)
    return {'view_generation':view.generation, 'source_counts':dict(sorted(sources.items())),
            'facet_cardinality':{key:len(values) for key,values in sorted(facets.items())}}
