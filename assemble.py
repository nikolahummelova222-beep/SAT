#!/usr/bin/env python3
"""Turn the per-PDF JSONL output into the final, app-ready database files."""
import json, os, re, sys
from collections import Counter, defaultdict
from datetime import date

OUT = sys.argv[1] if len(sys.argv) > 1 else '/home/claude/work/sat_db'
recs = []
for key in ('math', 'rw'):
    recs += [json.loads(l) for l in open(f'{OUT}/data/{key}.jsonl')]

# ---- duplicates: identical content (image hash for Math, normalized text for R&W) -------------
groups = defaultdict(list)
for r in recs:
    if r['subject'] == 'Math' and 'question_image_sha1' in r['hashes']:
        groups[('m', r['hashes']['question_image_sha1'])].append(r)
    elif r['subject'] != 'Math' and (r['text']['stem'] or r['text']['choices']):
        groups[('t', r['hashes']['text_sha1'])].append(r)
for g in groups.values():
    if len(g) < 2:
        continue
    keep = g[0]
    for d in g[1:]:
        if d['answer']['value'] == keep['answer']['value']:
            d['active'] = False
            d['duplicate_of'] = keep['id']
            d['flags'].append('duplicate_removed')
        else:
            d['flags'].append(f"possible_duplicate_of:{keep['id']}(different answer key - kept)")
            keep['flags'].append(f"possible_duplicate_of:{d['id']}(different answer key - kept)")

# ---- light index + text files ----------------------------------------------------------------
light, text = [], {'math': {}, 'rw': {}}
for r in recs:
    ans = r['answer']
    accepted = [a.strip() for a in ans['value'].split(',')] if ans['type'] == 'free_response' and ans['value'] else None
    light.append(dict(
        id=r['id'], subject=r['subject'], topic=r['topic'], subtopic=r['subtopic'],
        difficulty=r['difficulty'], difficulty_source=r['difficulty_source'],
        answer=dict(type=ans['type'], value=ans['value'], accepted=accepted),
        images=r['images'], source=r['source'],
        active=r.get('active', True), duplicate_of=r.get('duplicate_of'),
        needs_review=bool([f for f in r['flags'] if f != 'duplicate_removed']), flags=r['flags']))
    text[r['source']['pdf_key']][r['id']] = r['text']

os.makedirs(f'{OUT}/data', exist_ok=True)
json.dump(light, open(f'{OUT}/data/questions.json', 'w'), ensure_ascii=False, separators=(',', ':'))
for k, v in text.items():
    json.dump(v, open(f'{OUT}/data/text_{k}.json', 'w'), ensure_ascii=False, separators=(',', ':'))

# ---- review queue --------------------------------------------------------------------------------
REASONS = {
    'no_answer_key_line': 'No "Correct Answer" line in the PDF; the answer only appears inside the rationale image.',
    'answer_value_empty': 'Answer line present but value could not be read.',
    'missing_question_label': 'Could not locate the Question section.',
    'missing_rationale_label': 'Could not locate the Rationale section.',
    'mc_choice_labels_unexpected': 'Choice labels A-D not all found in the text layer (see image).',
    'key_conflicts_with_rationale': 'PDF answer key disagrees with the rationale text - check source.',
    'possible_duplicate_of': 'Possible duplicate with a different answer key.',
}
queue = []
for r in light:
    fl = [f for f in r['flags'] if f != 'duplicate_removed']
    if fl:
        queue.append(dict(id=r['id'], subject=r['subject'], pdf=r['source']['pdf'], page_start=r['source']['page_start'],
                          page_end=r['source']['page_end'], flags=fl,
                          why=[REASONS.get(f.split(':')[0], f) for f in fl]))
json.dump(queue, open(f'{OUT}/data/review_queue.json', 'w'), ensure_ascii=False, indent=1)

# ---- manifest ---------------------------------------------------------------------------------------
act = [r for r in light if r['active']]
man = dict(
    schema_version=1, generated=str(date.today()),
    sources={'math': 'questionbank-export-2026-11-26.pdf', 'rw': 'questionbank-export-2026-11-26_2.pdf'},
    counts=dict(total_extracted=len(light), active=len(act), duplicates_removed=len(light) - len(act),
                needs_review=len(queue),
                by_subject=dict(Counter(r['subject'] for r in act)),
                by_topic={f"{k[0]} / {k[1]}": v for k, v in Counter((r['subject'], r['topic']) for r in act).items()},
                by_difficulty=dict(Counter(r['difficulty'] for r in act)),
                by_answer_type=dict(Counter(r['answer']['type'] for r in act))),
    files=dict(index='data/questions.json', text=['data/text_math.json', 'data/text_rw.json'],
               review_queue='data/review_queue.json', images='images/<math|rw>/<id>_q.webp and <id>_r.webp'),
    notes=['difficulty, topic (Domain) and subtopic (Skill) are the official labels printed in the PDFs; none were estimated',
           'order_in_pdf / page_start / page_end locate each question in its source PDF (the PDFs have no numbered questions; IDs are original)',
           'Math symbols, graphs and tables exist only in the images; text files are for search only',
           'records with active=false are exact duplicates of duplicate_of and are kept in the index only for traceability'])
json.dump(man, open(f'{OUT}/manifest.json', 'w'), indent=1)
print(json.dumps(man['counts'], indent=1))
print('review queue:', len(queue), Counter(f.split(':')[0] for q in queue for f in q['flags']))
