#!/usr/bin/env python3
"""Build SAT question database from the two PDF question banks.

For every question it produces
  * a cropped image of the question (stem + choices)      <id>_q.webp
  * a cropped image of the rationale                      <id>_r.webp
  * one JSONL record: metadata, answer key, text-layer text, flags, hashes

Usage: build_db.py --pdf 1|2 --out DIR [--start N] [--limit N] [--scale 1.5] [--quality 65]
Resumable: records already in the JSONL are skipped.
"""
import argparse, hashlib, html, json, os, re, sys, time
import pypdfium2 as pdfium
from PIL import Image, ImageChops

PDFS = {
    1: dict(file='/mnt/user-data/uploads/questionbank-export-2026-11-26.pdf',
            bbox='/home/claude/work/bb1.html', key='math', subject='Math'),
    2: dict(file='/mnt/user-data/uploads/questionbank-export-2026-11-26_2.pdf',
            bbox='/home/claude/work/bb2.html', key='rw', subject='Reading and Writing'),
}
WORD = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>')
X0, X1 = 14, 598          # horizontal crop in points
PAGE_TOP, PAGE_BOTTOM = 10, 784


class Bbox:
    def __init__(self, path):
        self.t = open(path, encoding='utf-8', errors='replace').read()
        self.offs = [m.start() for m in re.finditer(r'<page ', self.t)]
        self.offs.append(len(self.t))
        self.n = len(self.offs) - 1
        self.cache = {}

    def page(self, p):  # 1-based
        if p not in self.cache:
            if len(self.cache) > 12:
                self.cache.pop(next(iter(self.cache)))
            seg = self.t[self.offs[p - 1]:self.offs[p]]
            self.cache[p] = [(float(a), float(b), float(c), float(d), html.unescape(w))
                             for a, b, c, d, w in WORD.findall(seg)]
        return self.cache[p]


def is_standalone(words, i):
    x0, y0, x1, y1, _ = words[i]
    for j, w in enumerate(words):
        if j != i and abs(w[1] - y0) < 1.5 and w[0] > x1 - 0.5 and re.search(r'\w', w[4]):
            return False
    return True


def find_starts(bb):
    """Question starts from the header 'Question ID: xxxx' on each page."""
    starts = []
    for p in range(1, bb.n + 1):
        ws = bb.page(p)
        for i, w in enumerate(ws[:6]):
            if w[4] == 'Question' and w[0] < 20 and w[1] < 45 and i + 2 < len(ws) and ws[i + 1][4] == 'ID:':
                starts.append((ws[i + 2][4], p))
                break
    return starts


def locate_markers(bb, pages):
    """Return dict of markers as (pageno, word tuple) in reading order."""
    m = {}
    for p in pages:
        ws = bb.page(p)
        for i, w in enumerate(ws):
            if w[0] > 21 or (w[3] - w[1]) > 20:
                continue
            t = w[4]
            if t == 'Question' and 'q' not in m and p == pages[0] and w[1] > 80 and is_standalone(ws, i):
                m['q'] = (p, w)
            elif t == 'Answer' and 'q' in m and 'a' not in m and 'c' not in m and 'r' not in m and is_standalone(ws, i):
                m['a'] = (p, w)
            elif t == 'Correct' and 'q' in m and 'c' not in m and 'r' not in m and i + 1 < len(ws) \
                    and ws[i + 1][4] == 'Answer:' and abs(ws[i + 1][1] - w[1]) < 1.5:
                m['c'] = (p, w)
            elif t == 'Rationale' and 'q' in m and 'r' not in m and is_standalone(ws, i):
                m['r'] = (p, w)
    return m


def region_text(bb, pages, start, end):
    """Text-layer words between (page,y) start and (page,y) end, as text with line breaks."""
    out, last_y = [], None
    for p in pages:
        for (x0, y0, x1, y1, t) in bb.page(p):
            pos = (p, y0)
            if pos < start or pos >= end:
                continue
            if last_y is not None and (p, round(y0)) != last_y and abs(y0 - last_y[1]) > 3 or (last_y and last_y[0] != p):
                out.append('\n')
            out.append(t + ' ')
            last_y = (p, y0)
    return re.sub(r'[ \t]*\n[ \t]*', '\n', ''.join(out)).strip()


def seg_trim(img):
    g = img.convert('L').point(lambda v: 255 if v < 246 else 0)
    b = g.getbbox()
    if not b:
        return None
    top, bot = max(0, b[1] - 3), min(img.height, b[3] + 3)
    return img.crop((0, top, img.width, bot))


def compose(segs):
    segs = [s for s in segs if s is not None]
    if not segs:
        return None
    h = sum(s.height for s in segs) + 4 * (len(segs) - 1) + 12
    out = Image.new('RGB', (segs[0].width, h), 'white')
    y = 6
    for s in segs:
        out.paste(s, (0, y))
        y += s.height + 4
    return out


def colorful(img):
    r, g, b = img.split()
    return max(ImageChops.difference(r, g).getextrema()[1], ImageChops.difference(g, b).getextrema()[1]) > 24


def save_webp(img, path, quality):
    if not colorful(img):
        img = img.convert('L')
    img.save(path, 'WEBP', quality=quality, method=4)
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pdf', type=int, required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--start', type=int, default=0)
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--every', type=int, default=1, help='take every Nth question (sampling)')
    ap.add_argument('--scale', type=float, default=1.5)
    ap.add_argument('--quality', type=int, default=65)
    a = ap.parse_args()
    cfg = PDFS[a.pdf]
    imgdir = os.path.join(a.out, 'images', cfg['key'])
    os.makedirs(imgdir, exist_ok=True)
    os.makedirs(os.path.join(a.out, 'data'), exist_ok=True)
    jl = os.path.join(a.out, 'data', cfg['key'] + '.jsonl')
    done = set()
    if os.path.exists(jl):
        for line in open(jl):
            try:
                done.add(json.loads(line)['id'])
            except Exception:
                pass

    bb = Bbox(cfg['bbox'])
    starts = find_starts(bb)
    print(f'PDF{a.pdf}: bbox pages={bb.n} question starts={len(starts)}', flush=True)
    doc = pdfium.PdfDocument(cfg['file'])
    S = a.scale
    items = list(enumerate(starts))[a.start::a.every]
    if a.limit:
        items = items[:a.limit]
    fh = open(jl, 'a')
    t0 = time.time()
    for n_done, (k, (qid, p0)) in enumerate(items):
        if qid in done:
            continue
        pe = (starts[k + 1][1] - 1) if k + 1 < len(starts) else bb.n
        pages = list(range(p0, pe + 1))
        flags = []
        mk = locate_markers(bb, pages)
        ws0 = bb.page(p0)

        # ---- metadata table
        meta = {}
        hdr = {w[4]: w for w in ws0 if w[1] < 90 and w[4] in ('Assessment', 'Test', 'Domain', 'Skill', 'Difficulty')}
        qy = mk['q'][1][1] if 'q' in mk else 200
        if len(hdr) == 5:
            cols = sorted(hdr.items(), key=lambda kv: kv[1][0])
            hy = max(w[3] for w in hdr.values())
            vals = {name: [] for name, _ in cols}
            for w in ws0:
                if w[1] > hy and w[3] < qy - 2:
                    col = [name for name, hw in cols if hw[0] - 1 <= w[0]][-1:]
                    if col:
                        vals[col[0]].append(w)
            for name, lst in vals.items():
                lst.sort(key=lambda w: (round(w[1] / 3), w[0]))
                meta[name] = ' '.join(w[4] for w in lst)
        else:
            flags.append('metadata_table_not_parsed')

        if 'q' not in mk:
            flags.append('missing_question_label')
        if 'r' not in mk:
            flags.append('missing_rationale_label')

        # ---- text-layer text and answer
        ans_val, ans_type = None, 'none'
        if 'c' in mk:
            cp, cw = mk['c']
            line = [w for w in bb.page(cp) if abs(w[1] - cw[1]) < 1.5 and w[4] not in ('Correct', 'Answer:') and w[0] > cw[0] + 40]
            ans_val = ' '.join(w[4] for w in sorted(line, key=lambda w: w[0])).strip()
            if re.fullmatch(r'[A-D]', ans_val):
                ans_type = 'mc'
            elif ans_val:
                ans_type = 'free_response'
            else:
                ans_type = 'unknown'
                flags.append('answer_value_empty')
        else:
            flags.append('no_answer_key_line')

        q_end_marker = mk.get('c') or mk.get('r')
        stem = choices_txt = rat_txt = ''
        choice_labels, choices = [], {}
        if 'q' in mk and q_end_marker:
            qs = (mk['q'][0], mk['q'][1][3])
            qe = (q_end_marker[0], q_end_marker[1][1] - 1)
            full = region_text(bb, pages, qs, qe)
            # split stem / choices at standalone 'Answer' label
            if 'a' in mk:
                asplit = (mk['a'][0], mk['a'][1][1] - 0.5)
                stem = region_text(bb, pages, qs, asplit)
                body = region_text(bb, pages, (mk['a'][0], mk['a'][1][3]), qe)
                # choice labels from word boxes
                cand = []
                for p in pages:
                    pw = bb.page(p)
                    for (x0, y0, x1, y1, t) in pw:
                        if (p, y0) >= (mk['a'][0], mk['a'][1][3]) and (p, y0) < qe and x0 < 31 and re.fullmatch(r'[A-D]\.', t):
                            # must be the first real word of its line
                            if any(abs(w[1] - y0) < 1.5 and w[0] < x0 - 0.5 and re.search(r'\w', w[4]) for w in pw):
                                continue
                            cand.append((p, y0, t[0]))
                lab_words, want = [], 'A'
                for c in cand:                       # greedy A -> B -> C -> D
                    if c[2] == want:
                        lab_words.append(c)
                        want = chr(ord(want) + 1)
                choice_labels = [t for _, _, t in lab_words]
                for i, (lp, ly, lt) in enumerate(lab_words):
                    nxt = (lab_words[i + 1][0], lab_words[i + 1][1] - 0.5) if i + 1 < len(lab_words) else qe
                    choices[lt] = region_text(bb, pages, (lp, ly + 0.1), nxt)
            else:
                stem = full
            if ans_type == 'mc':
                if choice_labels != ['A', 'B', 'C', 'D']:
                    flags.append('mc_choice_labels_unexpected:' + ''.join(choice_labels))
                elif ans_val not in choice_labels:
                    flags.append('answer_letter_not_in_choices')
            elif ans_type == 'free_response' and choice_labels:
                flags.append('free_response_but_has_choices')
        if 'r' in mk:
            rat_txt = region_text(bb, pages, (mk['r'][0], mk['r'][1][3]), (pe + 1, 0))
            if ans_type == 'mc':
                mm = re.search(r'Choice\s+([A-D])\s+is\s+(?:the\s+best\s+answer|correct)', rat_txt)
                if mm and mm.group(1) != ans_val:
                    flags.append(f'key_conflicts_with_rationale:key={ans_val},rationale={mm.group(1)}')

        # ---- images
        images, hashes = {}, {}
        try:
            rend = {}
            for p in pages:
                pg = doc[p - 1]
                rend[p] = pg.render(scale=S).to_pil().convert('RGB')
                pg.close()

            def crop_seg(p, y0, y1):
                y0 = max(PAGE_TOP, y0)
                y1 = min(PAGE_BOTTOM, y1)
                if y1 - y0 < 2:
                    return None
                return seg_trim(rend[p].crop((int(X0 * S), int(y0 * S), int(X1 * S), int(y1 * S))))

            def region_img(start, end):
                segs = []
                for p in pages:
                    if p < start[0] or p > end[0]:
                        continue
                    y0 = start[1] if p == start[0] else PAGE_TOP
                    y1 = end[1] if p == end[0] else PAGE_BOTTOM
                    segs.append(crop_seg(p, y0, y1))
                return compose(segs)

            if 'q' in mk and q_end_marker:
                qi = region_img((mk['q'][0], mk['q'][1][3] + 2), (q_end_marker[0], q_end_marker[1][1] - 3))
                if qi is None:
                    flags.append('question_image_empty')
                else:
                    qi = save_webp(qi, os.path.join(imgdir, f'{qid}_q.webp'), a.quality)
                    images['question'] = f"images/{cfg['key']}/{qid}_q.webp"
                    images['question_size'] = [qi.width, qi.height]
                    hashes['question_image_sha1'] = hashlib.sha1(qi.convert('L').tobytes()).hexdigest()
                    if qi.height < 20:
                        flags.append('question_image_very_short')
                    if qi.height > 3500:
                        flags.append('question_image_very_tall')
            if 'r' in mk:
                ri = region_img((mk['r'][0], mk['r'][1][3] + 2), (pe, PAGE_BOTTOM))
                if ri is None:
                    flags.append('rationale_image_empty')
                else:
                    ri = save_webp(ri, os.path.join(imgdir, f'{qid}_r.webp'), a.quality)
                    images['rationale'] = f"images/{cfg['key']}/{qid}_r.webp"
                    images['rationale_size'] = [ri.width, ri.height]
            del rend
        except Exception as e:  # keep going, flag for manual review
            flags.append('image_error:' + type(e).__name__ + ':' + str(e)[:80])

        norm = re.sub(r'\W+', ' ', (stem + ' ' + ' '.join(choices.values())).lower()).strip()
        hashes['text_sha1'] = hashlib.sha1(norm.encode()).hexdigest()
        rec = dict(
            id=qid, subject=cfg['subject'],
            source=dict(pdf=os.path.basename(cfg['file']), pdf_key=cfg['key'], order_in_pdf=k + 1,
                        page_start=p0, page_end=pe),
            assessment=meta.get('Assessment'), test=meta.get('Test'),
            topic=meta.get('Domain'), subtopic=meta.get('Skill'),
            difficulty=meta.get('Difficulty'), difficulty_source='official',
            answer=dict(type=ans_type, value=ans_val),
            choices_found=choice_labels, images=images,
            text=dict(stem=stem, choices=choices, rationale=rat_txt,
                      note='text layer only; math symbols/graphs exist only in the images' if cfg['key'] == 'math' else 'text layer'),
            hashes=hashes, flags=flags,
        )
        fh.write(json.dumps(rec, ensure_ascii=False) + '\n')
        fh.flush()
        if (n_done + 1) % 50 == 0:
            el = time.time() - t0
            print(f'  {n_done + 1}/{len(items)}  {el:.0f}s  ({el / (n_done + 1):.2f}s/q)', flush=True)
    fh.close()
    print('finished', flush=True)


if __name__ == '__main__':
    main()
