# ruff: noqa  (a throwaway-style check script, kept dependency-free)
"""Browser tap check (README.md here): taps a pressing choice on a Review card and on
the record sheet of a TEST instance and reads the test jobs.db to see it saved."""
"""Browser tap check (tools/browser/README.md): taps a pressing choice on a Review card
and on the record sheet of a TEST instance and reads the test jobs.db to see it saved."""
import sqlite3, sys, json
sys.path.insert(0, __import__('os').path.dirname(__file__))
from phone import Page
DB = sys.argv[1]  # a test copy of jobs.db, served by a test instance on :8898
B = 'http://100.126.74.24:8898'; J = '931245916973'
def marks():
    c = sqlite3.connect(DB); return c.execute("select rkey,name,value from marks where job=? and name='pressing'", (J,)).fetchall() + \
        c.execute("select rkey,verdict from ratings where job=? and rkey like '91%'", (J,)).fetchall()
p = Page()
for w in (390, 1280):
    p.call('Emulation.setDeviceMetricsOverride', width=w, height=900, deviceScaleFactor=1, mobile=w < 600)
    p.go(B + '/review', 5)
    print(w, 'before', marks())
    print(p.js("var c=[...document.querySelectorAll('section.rv')].find(s=>s.dataset.rkey=='91.2'); c.scrollIntoView(); [c.dataset.rkey, [...c.querySelectorAll('.rv-pick, .rv-btns button')].map(b=>b.innerText.replace(/\\n/g,' | '))]"))
    if w == 390: p.shot('data/review/7-pressing-card.png')
    print(p.js("[...document.querySelectorAll('section.rv')].find(s=>s.dataset.rkey=='91.2').querySelector('.rv-pick').click(); 'tap'", 2))
    print('toast', p.js("document.querySelector('.rv-toast').innerText"), 'after', marks())
    # undo
    print(p.js("document.querySelector('.rv-toast button').click(); 'undo'", 2), marks())
# sheet, as pmg opens it: over the visit list
p.call('Emulation.setDeviceMetricsOverride', width=390, height=900, deviceScaleFactor=1, mobile=True)
c = sqlite3.connect(DB); c.execute("update marks set value='hold' where job=? and rkey='91.2' and name='pressing'", (J,)); c.execute("delete from ratings where job=? and rkey='91.2'", (J,)); c.commit()
p.go(B + f'/visits/ebe3f5172fb6#rec={J}/91.2', 8); print(p.js("[!!document.querySelector('#sheet .sh'), (document.querySelector('#sheet')||{}).hidden]"))
print('sheet buttons', p.js("[...document.querySelectorAll('#sheet .sh-pressing button')].map(b=>b.innerText)"))
p.js("document.querySelector('#sheet .sh-pressing button').click(); 'tap'", 3)
print('sheet after', marks(), p.js("location.pathname+location.hash"), p.js("(document.querySelector('#sheet .sh-saved')||{}).innerText"))
p.js("var b=[...document.querySelectorAll('#sheet .sh-pressing button')].find(b=>/Undo/.test(b.innerText)); b && b.click(); b ? 'undo' : 'no undo'", 3)
print('sheet undone', marks())
# the best record on a visit card opens that record's sheet, not the visit
p.go(B + '/visits', 6)
best = p.js("(() => { const a = document.querySelector('a.crate-best'); if (!a) return null; a.scrollIntoView({block: 'center'}); const b = a.getBoundingClientRect(); return [a.dataset.sheetOpen, a.querySelector('.artist').innerText, Math.round(b.height), document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2).closest('a') === a]; })()")
print('visit card: sheet, title, tap height, on top', best)
p.js("document.querySelector('a.crate-best').click(); 'tap'", 5)
print('opened', p.js("[location.pathname + location.hash, (document.querySelector('#sheet')||{}).hidden, ((document.querySelector('#sheet .sh')||{}).innerText||'').slice(0, 120)]"))
print('errors', p.errors, 'blocked', p.blocked)
p.close()
