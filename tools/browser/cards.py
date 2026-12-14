# ruff: noqa  (a check script, kept dependency-free)
"""Every button on a Review card does what it says (README.md here): on a TEST instance
(:8898) and its jobs.db, taps Right, Hold, Wrong and each choice under "What is it?", a
pressing choice, Undo, and the frame stepper; checks the card, the toast and the database.
"""
import sqlite3, sys, os
sys.path.insert(0, os.path.dirname(__file__))
from phone import Page
DB = sys.argv[1]
B = 'http://100.126.74.24:8898'
fails = []
def db(sql, *a):
    c = sqlite3.connect(DB); return c.execute(sql, a).fetchall()
def verdict(job, rkey):
    r = db("select verdict from ratings where job=? and rkey=?", job, rkey); return r[0][0] if r else None
def mark(job, rkey, name):
    r = db("select value from marks where job=? and rkey=? and name=?", job, rkey, name); return r[0][0] if r else None
def check(what, ok, got=''):
    print(('PASS ' if ok else 'FAIL ') + what + ('' if ok else f'  (got {got!r})')); ok or fails.append(what)
p = Page()
def card_js(i, expr):
    return p.js(f"(() => {{ const c = [...document.querySelectorAll('section.rv')].filter(s => !s.hidden)[{i}]; c.scrollIntoView(); {expr} }})()", 1.5)
def plain(i):  # the i-th card still showing that has Right (no pressing question)
    return card_js(i, "return [c.dataset.job, c.dataset.rkey, !!c.querySelector('[data-v=\"1\"]')]")
p.go(B + '/review', 5)
cards = p.js("[...document.querySelectorAll('section.rv')].map(c => [c.dataset.job, c.dataset.rkey, !!c.querySelector('.rv-pick')])")
print(len(cards), 'cards')
plain_idx = [i for i, c in enumerate(cards) if not c[2]]
press_idx = [i for i, c in enumerate(cards) if c[2]]
badge = lambda: p.js("(document.querySelector('a[data-tab=\"review\"] .badge')||{}).textContent||'0'")
def tap(job, rkey, sel, wait=2):
    return p.js(f"(() => {{ const c = document.querySelector('section.rv[data-job=\"{job}\"][data-rkey=\"{rkey}\"]'); c.scrollIntoView(); const b = c.querySelector('{sel}'); if (!b) return 'missing'; b.click(); return 'ok'; }})()", wait)
toast = lambda: p.js("document.querySelector('.rv-toast').innerText")
hidden = lambda job, rkey: p.js(f"document.querySelector('section.rv[data-job=\"{job}\"][data-rkey=\"{rkey}\"]').hidden")
undo = lambda: p.js("document.querySelector('.rv-toast button').click(); 'u'", 2)
# Right, Hold: save, leave, Undo
for v, word in ((1, 'Marked right'), (2, 'Held')):
    job, rkey, _ = cards[plain_idx[0]]
    b0 = badge()
    tap(job, rkey, f'.rv-btns [data-v="{v}"]')
    check(f'{word}: saved', verdict(job, rkey) == v, verdict(job, rkey))
    check(f'{word}: card left', hidden(job, rkey) is True)
    check(f'{word}: toast', word in toast(), toast())
    check(f'{word}: badge dropped', int(badge()) == int(b0) - 1, (b0, badge()))
    undo()
    check(f'{word}: Undo cleared it', verdict(job, rkey) in (None, 0), verdict(job, rkey))
    check(f'{word}: Undo brought the card back', hidden(job, rkey) is False)
# Wrong, then each choice under "What is it?"
job, rkey, _ = cards[plain_idx[1]]
for act, test in (('dunno', lambda: verdict(job, rkey) == -1),
                  ('repeat', lambda: mark(job, rkey, 'row') == 'repeat'),
                  ('none', lambda: mark(job, rkey, 'row') == 'none'),
                  ('unknown', lambda: db("select count(*) from unknown where job=?", job)[0][0] > 0)):
    tap(job, rkey, '.rv-btns [data-v="-1"][aria-pressed="false"]')  # a second tap would clear it
    check(f'Wrong: saved before {act}', verdict(job, rkey) == -1, verdict(job, rkey))
    check(f'Wrong: "What is it?" shown', p.js(f"!document.querySelector('section.rv[data-job=\"{job}\"][data-rkey=\"{rkey}\"] .rv-wrong').hidden"))
    tap(job, rkey, f'.rv-alts [data-act="{act}"]')
    check(f'{act}: saved', test())
    check(f'{act}: card left', hidden(job, rkey) is True)
    if act in ('repeat', 'none'):
        undo(); check(f'{act}: Undo cleared the ruling', mark(job, rkey, 'row') in (None, ''), mark(job, rkey, 'row'))
    else:
        p.js(f"document.querySelector('section.rv[data-job=\"{job}\"][data-rkey=\"{rkey}\"]').hidden = false")
# a pressing choice: pressing and Right together
if press_idx:
    job, rkey, _ = cards[press_idx[0]]
    val = p.js(f"document.querySelector('section.rv[data-job=\"{job}\"][data-rkey=\"{rkey}\"] .rv-pick').dataset.val")
    tap(job, rkey, '.rv-pick')
    check('pressing: saved', mark(job, rkey, 'pressing') == val and verdict(job, rkey) == 1, (mark(job, rkey, 'pressing'), verdict(job, rkey)))
    check('pressing: toast says Confirmed', 'Confirmed' in toast(), toast())
    undo(); check('pressing: Undo cleared both', mark(job, rkey, 'pressing') in (None, '') and verdict(job, rkey) in (None, 0))
# the frame stepper
job, rkey, _ = cards[plain_idx[0]]
before = p.js(f"document.querySelector('section.rv[data-job=\"{job}\"][data-rkey=\"{rkey}\"] .stepper img').src")
tap(job, rkey, '.st-btn[data-dir="1"]', 5)
after = p.js(f"[document.querySelector('section.rv[data-job=\"{job}\"][data-rkey=\"{rkey}\"] .stepper img').src, document.querySelector('section.rv[data-job=\"{job}\"][data-rkey=\"{rkey}\"] .st-t').innerText, document.querySelector('section.rv[data-job=\"{job}\"][data-rkey=\"{rkey}\"] .stepper img').naturalWidth]")
check('stepper: › shows a later frame', after and after[0] != before and '/step?' in after[0] and after[2] > 0 and after[1].startswith('+'), after)
print('errors', p.errors, 'blocked', p.blocked)
p.close()
print('FAILED:', fails if fails else 'none')
