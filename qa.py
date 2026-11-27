import json, re, subprocess, sys, os
from collections import Counter, defaultdict

OUT = '/home/claude/work/sat_db'
SRC = {'math': ('/home/claude/work/pdf1.txt', 'Math'), 'rw': ('/home/claude/work/pdf2.txt', 'Reading and Writing')}
rep = {}
allrecs = {}
for key, (txt, subj) in SRC.items():
    recs = [json.loads(l) for l in open(f'{OUT}/data/{key}.jsonl')]
    allrecs[key] = recs
    t = open(txt, encoding='utf-8', errors='replace').read()
    src_ids = re.findall(r'Question ID:\s*([0-9a-f]{8})', t)          # unanchored: independent of layout/indent
    r = {}
    r['source_count_unanchored_text_scan'] = len(src_ids)
    r['source_unique_ids'] = len(set(src_ids))
    r['extracted'] = len(recs)
    r['extracted_unique_ids'] = len({x['id'] for x in recs})
    r['ids_missing_from_extraction'] = sorted(set(src_ids) - {x['id'] for x in recs})[:10]
    r['ids_not_in_source_scan'] = sorted({x['id'] for x in recs} - set(src_ids))[:10]
    # images exist
    miss_q = [x['id'] for x in recs if 'question' not in x['images']]
    miss_r = [x['id'] for x in recs if 'rationale' not in x['images']]
    r['no_question_image'] = len(miss_q)
    r['no_rationale_image'] = len(miss_r)
    r['image_files_missing_on_disk'] = sum(1 for x in recs for k in ('question', 'rationale')
                                           if k in x['images'] and not os.path.exists(f"{OUT}/{x['images'][k]}"))
    r['answer_types'] = dict(Counter(x['answer']['type'] for x in recs))
    r['difficulty'] = dict(Counter(x['difficulty'] for x in recs))
    r['topics'] = dict(Counter(x['topic'] for x in recs))
    r['skills_count'] = len({x['subtopic'] for x in recs})
    r['multi_page'] = sum(1 for x in recs if x['source']['page_end'] > x['source']['page_start'])
    # answer <-> rationale consistency (MC only)
    chk = Counter(); bad = []
    for x in recs:
        if x['answer']['type'] != 'mc':
            continue
        m = re.search(r'Choice\s+([A-D])\s+is\s+(?:the\s+best\s+answer|correct)', x['text']['rationale'])
        if not m:
            chk['rationale_has_no_explicit_choice_statement'] += 1
        elif m.group(1) == x['answer']['value']:
            chk['key_matches_rationale'] += 1
        else:
            chk['KEY_CONFLICTS_WITH_RATIONALE'] += 1; bad.append((x['id'], x['answer']['value'], m.group(1)))
    r['answer_vs_rationale'] = dict(chk); r['answer_conflicts'] = bad[:20]
    # choices complete?
    mc = [x for x in recs if x['answer']['type'] == 'mc']
    r['mc_with_4_choice_labels'] = sum(1 for x in mc if x['choices_found'] == ['A', 'B', 'C', 'D'])
    r['mc_total'] = len(mc)
    # flags
    fl = Counter()
    for x in recs:
        for f in x['flags']:
            fl[f.split(':')[0]] += 1
    r['flags'] = dict(fl)
    r['flagged_questions'] = sum(1 for x in recs if x['flags'])
    # duplicates within file
    byt = defaultdict(list); byi = defaultdict(list)
    for x in recs:
        if x['text']['stem'] or x['text']['choices']:
            byt[x['hashes']['text_sha1']].append(x['id'])
        if 'question_image_sha1' in x['hashes']:
            byi[x['hashes']['question_image_sha1']].append(x['id'])
    r['dup_groups_by_text'] = [v for v in byt.values() if len(v) > 1][:15]
    r['dup_groups_by_text_n'] = sum(1 for v in byt.values() if len(v) > 1)
    r['dup_groups_by_image'] = [v for v in byi.values() if len(v) > 1][:15]
    r['dup_groups_by_image_n'] = sum(1 for v in byi.values() if len(v) > 1)
    rep[key] = r
ids_m = {x['id'] for x in allrecs['math']}; ids_r = {x['id'] for x in allrecs['rw']}
rep['cross_file_id_overlap'] = sorted(ids_m & ids_r)
json.dump(rep, open(f'{OUT}/qa_report.json', 'w'), indent=1)
print(json.dumps(rep, indent=1))
