# -*- coding: utf-8 -*-
"""
Build an EPUB 3 from 主义主义.docx

Source facts (inspected):
  - 207562 paragraphs, no tables, 54 embedded images (word/media/image1..54)
  - body text = ASR transcript segments (avg ~17 chars, only 2% end with punctuation)
  - real structure = 364 styled headings (styleId 3..6 -> h1..h4) that exactly match
    the hand-made TOC at the top of the document (paragraphs 1..364, style 61)
  - 14 extra styled "headings" are an inline outline block + 审校信息 -> kept as
    indented paragraphs, not part of the navigation
"""
import io, os, re, shutil, sys, zipfile, uuid, hashlib
from lxml import etree

SRC = r'C:\Users\38149\Desktop\DSH\主义主义.docx'
WORK = r'C:\Users\38149\Desktop\DSH\docx2epub\epub_build'
OUT = r'C:\Users\38149\Desktop\DSH\主义主义.epub'

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
WP = '{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}'

TITLE = u'主义主义'
AUTHOR = u'未明子'
LANG = u'zh-CN'
SOURCE = u'https://www.bilibili.com/video/BV11Y41187nu'
DESC = (u'未明子《主义主义》系列讲稿全集（转录稿）。全书分实在论、形而上学、观念论、'
        u'实践四部分，按 1-1-1-1 至 4-4-4-4 的编号体系逐条讲解各种意识形态。'
        u'文字由 B 站视频转录整理，保留原文插图、加粗与着重标记。')

def esc(s):
    return (s.replace(u'&', u'&amp;').replace(u'<', u'&lt;')
             .replace(u'>', u'&gt;').replace(u'"', u'&quot;'))

def clean_text(s):
    s = s.replace(u'\u3000', u' ').replace(u'\u00a0', u' ')
    s = re.sub(r'[ \t\r\n]+', u' ', s)
    return s

# ---------------------------------------------------------------- read docx
z = zipfile.ZipFile(SRC)
root = etree.fromstring(z.read('word/document.xml'))
body = root.find(W + 'body')
paras = body.findall('.//' + W + 'p')

rels = {}
for r in etree.fromstring(z.read('word/_rels/document.xml.rels')):
    rels[r.get('Id')] = r.get('Target')

def pstyle(p):
    ppr = p.find(W + 'pPr')
    if ppr is None:
        return None
    ps = ppr.find(W + 'pStyle')
    return ps.get(W + 'val') if ps is not None else None

def ptext(p):
    return u''.join(t.text or u'' for t in p.iter(W + 't'))

styles = [pstyle(p) for p in paras]
texts = [clean_text(ptext(p)) for p in paras]

# ---------------------------------------------------------------- inline runs
IMAGE_SIZE = {}          # media target -> (cx, cy)
USED_IMAGES = []         # ordered list of media file names

def run_wrap(html, rpr):
    if not html:
        return u''
    if rpr is None:
        return html
    b = rpr.find(W + 'b')
    if b is not None and b.get(W + 'val') not in ('0', 'false'):
        html = u'<strong>%s</strong>' % html
    it = rpr.find(W + 'i')
    if it is not None and it.get(W + 'val') not in ('0', 'false'):
        html = u'<em>%s</em>' % html
    u = rpr.find(W + 'u')
    if u is not None and u.get(W + 'val') not in ('none', '0', 'false'):
        html = u'<span class="u">%s</span>' % html
    if rpr.find(W + 'strike') is not None or rpr.find(W + 'dstrike') is not None:
        html = u'<del>%s</del>' % html
    h = rpr.find(W + 'highlight')
    if h is not None and h.get(W + 'val') == 'yellow':
        html = u'<mark>%s</mark>' % html
    return html

def img_from_drawing(dr):
    blip = None
    for b in dr.iter(A + 'blip'):
        if b.get(R + 'embed'):
            blip = b.get(R + 'embed')
            break
    if not blip:
        return None
    target = rels.get(blip)
    if not target or not target.startswith('media/'):
        return None
    name = os.path.basename(target)
    if name not in USED_IMAGES:
        USED_IMAGES.append(name)
    width = 0.0
    ext = dr.find('.//' + WP + 'extent')
    if ext is not None:
        try:
            width = int(ext.get('cx')) / 914400.0 * 1.02
        except (TypeError, ValueError):
            width = 0.0
    style = u' style="width:%.2fin"' % min(width, 6.0) if width else u''
    return u'<div class="ill"><img src="../images/%s" alt="插图"%s/></div>' % (name, style)

def run_text(r):
    txt = []
    for ch in r:
        if ch.tag == W + 't':
            txt.append(ch.text or u'')
        elif ch.tag == W + 'tab':
            txt.append(u' ')
        elif ch.tag == W + 'br':
            txt.append(u' ')
    return clean_text(u''.join(txt))

def walk(el, txt_parts, imgs):
    """depth-first over a paragraph's inline content, keeping document order"""
    for ch in el:
        t = ch.tag
        if t == W + 'r':
            dr = ch.find(W + 'drawing')
            if dr is not None:
                h = img_from_drawing(dr)
                if h:
                    imgs.append(h)
            s = run_text(ch)
            if s.strip():
                txt_parts.append(run_wrap(esc(s), ch.find(W + 'rPr')))
        elif t in (W + 'ins', W + 'smartTag', W + 'sdt', W + 'sdtContent',
                   W + 'fldSimple', W + 'hyperlink', W + 'customXml'):
            walk(ch, txt_parts, imgs)
        elif t == W + 'del':
            continue          # tracked deletion: not part of the text
        elif t == W + 'drawing':
            h = img_from_drawing(ch)
            if h:
                imgs.append(h)

def para_html(p):
    """-> (inline text html, list of image html) for one paragraph"""
    txt_parts = []
    imgs = []
    walk(p, txt_parts, imgs)
    return u''.join(txt_parts), imgs

# ---------------------------------------------------------------- walk body
REAL_HEADS = {'3': 1, '4': 2, '5': 3, '6': 4, '7': 99, '8': 99, '9': 99,
              '10': 99, '11': 99}
SENT_END = u'。！？…”」』）!?'
START = 368            # first real heading ("1 实在论"); 0..367 = manual TOC
END = 207561           # empty trailing heading

# titles listed in the document's own TOC (paragraphs 1..364) -> nav whitelist
def _norm(s):
    return re.sub(r'\s+', '', s)
TOC_TITLES = set()
for i in range(1, 365):
    t = _norm(texts[i])
    t = re.sub(r'\d+$', '', t)     # strip trailing page number
    if t:
        TOC_TITLES.add(t)

chapters = []          # list of dict(title,level,id,file,html)
nav = []               # (level, title, file, id)
used_ids = set()

def new_id(prefix, n):
    i = u'%s%d' % (prefix, n)
    while i in used_ids:
        n += 1
        i = u'%s%d' % (prefix, n)
    used_ids.add(i)
    return i

buf = []
buflen = 0
cur = None
part_no = 0
head_no = 0
subheads = 0

def flush():
    global buf, buflen
    if buf and cur is not None:
        txt = u''.join(buf)
        cur['html'].append(u'<p>%s</p>' % txt)
    buf = []
    buflen = 0

nbuf_empty = 0
for i in range(START, END):
    p = paras[i]
    st = styles[i]
    s = texts[i]
    lvl = REAL_HEADS.get(st) if st is not None else None

    if lvl is not None and s.strip():
        in_toc = _norm(s.strip()) in TOC_TITLES
        if lvl <= 2:
            flush()
            part_no += 1
            head_no += 1
            hid = new_id(u'sec', head_no)
            name = u'part%03d.xhtml' % part_no
            cur = {'title': s.strip(), 'level': lvl, 'id': hid,
                   'file': u'text/' + name, 'html': [],
                   'h': u'<h%d id="%s">%s</h%d>' % (lvl, hid, esc(s.strip()), lvl)}
            chapters.append(cur)
            cur['html'].append(cur['h'])
            if in_toc:
                nav.append((lvl, s.strip(), cur['file'], hid))
        else:
            flush()
            head_no += 1
            hid = new_id(u'sec', head_no)
            if lvl == 99:
                subheads += 1
                cur['html'].append(u'<p class="outline">%s</p>' % esc(s.strip()))
            else:
                cur['html'].append(u'<h%d id="%s">%s</h%d>'
                                   % (lvl, hid, esc(s.strip()), lvl))
                if in_toc:
                    nav.append((lvl, s.strip(), cur['file'], hid))
        continue

    if not s.strip():
        # image-only paragraph still has to be kept
        if cur is not None and p.find('.//' + W + 'drawing') is not None:
            _html, _imgs = para_html(p)
            if _imgs:
                flush()
                for im in _imgs:
                    cur['html'].append(im)
                continue
        # an empty line: separator between blocks
        flush()
        continue

    if cur is None:
        continue

    html, imgs = para_html(p)
    if imgs:
        flush()
        if html.strip():
            cur['html'].append(u'<p>%s</p>' % html)
        for im in imgs:
            cur['html'].append(im)
        continue

    if not html.strip():
        continue

    buf.append(html)
    buflen += len(s)
    if (buflen >= 100 and s[-1] in SENT_END) or buflen >= 260:
        flush()
flush()

# ---------------------------------------------------------------- cover + css
os.makedirs(WORK, exist_ok=True)
for d in ('META-INF', 'OEBPS/text', 'OEBPS/images', 'OEBPS/css'):
    os.makedirs(os.path.join(WORK, d), exist_ok=True)

from PIL import Image, ImageDraw, ImageFont
CW, CH = 1200, 1800
cover = Image.new('RGB', (CW, CH), (16, 17, 20))
d = ImageDraw.Draw(cover)
GOLD = (200, 164, 92)
INK = (238, 235, 226)

def font(path, size):
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()

f_series = font(r'C:\Windows\Fonts\msyh.ttc', 34)
f_title = font(r'C:\Windows\Fonts\msyhbd.ttc', 200)
f_sub = font(r'C:\Windows\Fonts\msyh.ttc', 56)
f_small = font(r'C:\Windows\Fonts\msyh.ttc', 30)

def center(text, f, y, fill):
    w = d.textlength(text, font=f)
    d.text(((CW - w) / 2, y), text, font=f, fill=fill)

center(u'未 明 子 · 系列讲稿', f_series, 300, GOLD)
d.line([(360, 380), (840, 380)], fill=(70, 66, 58), width=2)
center(u'主义主义', f_title, 620, INK)
d.line([(300, 960), (900, 960)], fill=GOLD, width=3)
center(u'实在论 · 形而上学 · 观念论 · 实践', f_sub, 1030, (176, 174, 168))
center(u'第 1—4 卷合订本', f_small, 1400, (128, 126, 120))
center(u'B 站视频编号 BV11Y41187nu', f_small, 1560, (104, 102, 96))
cover.save(os.path.join(WORK, 'OEBPS/images/cover.jpg'), 'JPEG', quality=90)

CSS = u"""@charset "utf-8";
html { font-size: 100%; }
body { margin: 0 5%; padding: 0; color: #1b1b1b;
  font-family: "Songti SC", "STSong", "Noto Serif CJK SC", "Source Han Serif SC",
               "SimSun", "宋体", serif;
  line-height: 1.75; text-align: justify; }
p { margin: 0.42em 0; text-indent: 2em; orphans: 2; widows: 2; }
h1, h2, h3, h4 { font-family: "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC",
  "Source Han Sans SC", "Heiti SC", sans-serif; text-indent: 0; text-align: left;
  font-weight: bold; color: #111; }
h1 { font-size: 1.9em; margin: 2.4em 0 1.2em; line-height: 1.35;
  border-bottom: 2px solid #c8a45c; padding-bottom: 0.5em; }
h2 { font-size: 1.5em; margin: 2.2em 0 0.9em; line-height: 1.4; }
h3 { font-size: 1.24em; margin: 1.9em 0 0.7em; }
h4 { font-size: 1.1em; margin: 1.6em 0 0.6em; color: #2b2b2b; }
p.outline { text-indent: 0; font-weight: bold; margin: 0.5em 0 0.5em 1.5em;
  color: #333; font-size: 0.95em; }
.u { text-decoration: underline; }
mark { background: #ffeaa8; color: inherit; }
del { text-decoration: line-through; }
.ill { text-align: center; text-indent: 0; margin: 1.1em 0; }
.ill img { max-width: 100%; height: auto; }
.title { margin-top: 3em; border: none; text-align: center; }
.tp-author { text-align: center; text-indent: 0; font-size: 1.2em; margin-top: 1.5em; }
.tp-note { text-align: center; text-indent: 0; color: #666; font-size: 0.92em; }
"""

with io.open(os.path.join(WORK, 'OEBPS/css/style.css'), 'w', encoding='utf-8') as f:
    f.write(CSS)

# ---------------------------------------------------------------- chapter files
IDENT = 'urn:uuid:' + str(uuid.uuid5(uuid.NAMESPACE_URL, 'ismism-epub-2026'))

def xhtml(doc_title, body_html):
    return (u'<?xml version="1.0" encoding="utf-8"?>\n'
            u'<!DOCTYPE html>\n'
            u'<html xmlns="http://www.w3.org/1999/xhtml" '
            u'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="%s" lang="%s">\n'
            u'<head><meta charset="utf-8"/><title>%s</title>'
            u'<link rel="stylesheet" type="text/css" href="../css/style.css"/></head>\n'
            u'<body>%s</body>\n</html>\n') % (LANG, LANG, esc(doc_title), body_html)

for ch in chapters:
    html = xhtml(ch['title'], u''.join(ch['html']))
    with io.open(os.path.join(WORK, 'OEBPS', ch['file']), 'w', encoding='utf-8') as f:
        f.write(html)

# cover page
with io.open(os.path.join(WORK, 'OEBPS/text/cover.xhtml'), 'w', encoding='utf-8') as f:
    f.write(u'''<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="%s" lang="%s">
<head><meta charset="utf-8"/><title>%s</title>
<link rel="stylesheet" type="text/css" href="../css/style.css"/>
<style type="text/css">html,body{margin:0;padding:0;} div.c{text-align:center;margin:0;padding:0;} img{max-width:100%%;height:auto;}</style>
</head>
<body><div class="c"><img src="../images/cover.jpg" alt="%s"/></div></body>
</html>
''' % (LANG, LANG, esc(TITLE), esc(TITLE)))

with io.open(os.path.join(WORK, 'OEBPS/text/titlepage.xhtml'), 'w', encoding='utf-8') as f:
    f.write(xhtml(u'%s — 扉页' % TITLE,
                  u'<h1 class="title">%s</h1>'
                  u'<p class="tp-author">%s 讲</p>'
                  u'<p class="tp-note">实在论 · 形而上学 · 观念论 · 实践</p>'
                  u'<p class="tp-note">文字整理自 B 站视频 · BV11Y41187nu</p>'
                  % (esc(TITLE), esc(AUTHOR))))

# ---------------------------------------------------------------- nav / ncx
def build_tree(items):
    root = {'children': [], 'level': 0}
    stack = [root]
    for lvl, title, file, hid in items:
        node = {'level': lvl, 'title': title, 'file': file, 'id': hid, 'children': []}
        while stack and stack[-1]['level'] >= lvl:
            stack.pop()
        if not stack:
            stack = [root]
        stack[-1]['children'].append(node)
        stack.append(node)
    return root['children']

tree = build_tree(nav)

def nav_ol(nodes, depth=0):
    if not nodes:
        return u''
    s = [u'<ol>']
    for n in nodes:
        s.append(u'<li><a href="%s#%s">%s</a>%s</li>'
                 % (n['file'], n['id'], esc(n['title']), nav_ol(n['children'], depth + 1)))
    s.append(u'</ol>')
    return u''.join(s)

with io.open(os.path.join(WORK, 'OEBPS/nav.xhtml'), 'w', encoding='utf-8') as f:
    f.write(u'''<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="%s" lang="%s">
<head><meta charset="utf-8"/><title>目录</title>
<link rel="stylesheet" type="text/css" href="css/style.css"/></head>
<body>
<nav epub:type="toc" id="toc"><h1>目录</h1>
%s
</nav>
<nav epub:type="landmarks" id="landmarks" hidden="hidden">
<ol><li><a epub:type="cover" href="text/cover.xhtml">封面</a></li>
<li><a epub:type="toc" href="nav.xhtml">目录</a></li>
<li><a epub:type="bodymatter" href="%s#%s">正文</a></li></ol>
</nav>
</body>
</html>
''' % (LANG, LANG, nav_ol(tree), chapters[0]['file'], chapters[0]['id']))

def ncx_points(nodes, counter=None):
    if counter is None:
        counter = [0]
    s = []
    for n in nodes:
        counter[0] += 1
        s.append(u'<navPoint id="np_%s" playOrder="%d"><navLabel><text>%s</text></navLabel>'
                 u'<content src="%s#%s"/>%s</navPoint>'
                 % (n['id'], counter[0], esc(n['title']), n['file'], n['id'],
                    ncx_points(n['children'], counter)))
    return u''.join(s)

ncx_body = ncx_points(tree)
with io.open(os.path.join(WORK, 'OEBPS/toc.ncx'), 'w', encoding='utf-8') as f:
    f.write(u'''<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1" xml:lang="%s">
<head><meta name="dtb:uid" content="%s"/><meta name="dtb:depth" content="4"/>
<meta name="dtb:totalPageCount" content="0"/><meta name="dtb:maxPageNumber" content="0"/></head>
<docTitle><text>%s</text></docTitle>
<docAuthor><text>%s</text></docAuthor>
<navMap>%s</navMap>
</ncx>
''' % (LANG, IDENT, esc(TITLE), esc(AUTHOR), ncx_body))

# ---------------------------------------------------------------- opf
items = [u'<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
         u'<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
         u'<item id="css" href="css/style.css" media-type="text/css"/>',
         u'<item id="cover-img" href="images/cover.jpg" media-type="image/jpeg" properties="cover-image"/>',
         u'<item id="cover" href="text/cover.xhtml" media-type="application/xhtml+xml"/>',
         u'<item id="titlepage" href="text/titlepage.xhtml" media-type="application/xhtml+xml"/>']
spine = [u'<itemref idref="cover"/>', u'<itemref idref="titlepage"/>', u'<itemref idref="nav"/>']
for k, ch in enumerate(chapters, 1):
    items.append(u'<item id="c%d" href="%s" media-type="application/xhtml+xml"/>'
                 % (k, ch['file']))
    spine.append(u'<itemref idref="c%d"/>' % k)
for k, name in enumerate(USED_IMAGES, 1):
    ext = name.rsplit('.', 1)[-1].lower()
    mt = {'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
          'gif': 'image/gif'}.get(ext, 'image/png')
    items.append(u'<item id="img%d" href="images/%s" media-type="%s"/>' % (k, name, mt))

opf = u'''<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="%s">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="bookid">%s</dc:identifier>
<dc:title>%s</dc:title>
<dc:creator id="au">%s</dc:creator>
<dc:language>%s</dc:language>
<dc:date>2022-11-16</dc:date>
<dc:source>%s</dc:source>
<dc:description>%s</dc:description>
<meta property="dcterms:modified">2026-11-18T00:00:00Z</meta>
<meta name="cover" content="cover-img"/>
<meta refines="#au" property="role" scheme="marc:relators">aut</meta>
</metadata>
<manifest>
%s
</manifest>
<spine toc="ncx">
%s
</spine>
<guide>
<reference type="cover" title="封面" href="text/cover.xhtml"/>
<reference type="toc" title="目录" href="nav.xhtml"/>
<reference type="text" title="正文" href="%s"/>
</guide>
</package>
''' % (LANG, IDENT, esc(TITLE), esc(AUTHOR), LANG, esc(SOURCE), esc(DESC),
       u'\n'.join(items), u'\n'.join(spine), chapters[0]['file'])

with io.open(os.path.join(WORK, 'OEBPS/content.opf'), 'w', encoding='utf-8') as f:
    f.write(opf)

# ---------------------------------------------------------------- copy images + mimetype
for name in USED_IMAGES:
    with z.open('word/media/' + name) as fi, open(os.path.join(WORK, 'OEBPS/images', name), 'wb') as fo:
        shutil.copyfileobj(fi, fo)

with io.open(os.path.join(WORK, 'mimetype'), 'w', encoding='ascii', newline='') as f:
    f.write(u'application/epub+zip')

with io.open(os.path.join(WORK, 'META-INF/container.xml'), 'w', encoding='utf-8') as f:
    f.write(u'''<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>
''')

# ---------------------------------------------------------------- zip it
if os.path.exists(OUT):
    os.remove(OUT)
zf = zipfile.ZipFile(OUT, 'w', zipfile.ZIP_DEFLATED)
zf.write(os.path.join(WORK, 'mimetype'), 'mimetype', compress_type=zipfile.ZIP_STORED)
for base, dirs, files in os.walk(WORK):
    dirs.sort(); files.sort()
    for fn in files:
        full = os.path.join(base, fn)
        rel = os.path.relpath(full, WORK).replace('\\', '/')
        if rel == 'mimetype':
            continue
        zf.write(full, rel, compress_type=zipfile.ZIP_DEFLATED)
zf.close()

total_chars = sum(len(re.sub(r'\s+', '', t)) for t in texts[START:END])
print('files:', len(chapters), 'nav items:', len(nav), 'subheads:', subheads)
print('images used:', len(USED_IMAGES), 'source images:', len([n for n in z.namelist() if n.startswith('word/media/')]))
print('body non-space chars:', total_chars)
print('out:', OUT, os.path.getsize(OUT), 'bytes')
