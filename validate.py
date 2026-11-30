# -*- coding: utf-8 -*-
import io, re, sys, zipfile
from lxml import etree

EPUB = r'C:\Users\38149\Desktop\DSH\主义主义.epub'
SRC = r'C:\Users\38149\Desktop\DSH\主义主义.docx'
OUT = io.open(r'C:\Users\38149\Desktop\DSH\docx2epub\validate.txt', 'w', encoding='utf-8')
w = OUT.write
fail = []

z = zipfile.ZipFile(EPUB)
infos = z.infolist()
w(u'entries: %d\n' % len(infos))
first = infos[0]
w(u'first entry: %s compress=%d size=%d\n' % (first.filename, first.compress_type, first.file_size))
if first.filename != 'mimetype' or first.compress_type != 0:
    fail.append('mimetype not first/stored')
if z.read('mimetype') != b'application/epub+zip':
    fail.append('bad mimetype content')

# 1. XML well-formedness
parsed = {}
for n in z.namelist():
    if n.endswith(('.xhtml', '.opf', '.ncx', '.xml')):
        try:
            parsed[n] = etree.fromstring(z.read(n))
        except Exception as e:
            fail.append('parse error %s: %s' % (n, e))
w(u'xml/xhtml files parsed: %d\n' % len(parsed))

XH = '{http://www.w3.org/1999/xhtml}'
opf = parsed['OEBPS/content.opf']
OPFNS = '{http://www.idpf.org/2007/opf}'
manifest = {}
for it in opf.iter(OPFNS + 'item'):
    manifest[it.get('id')] = (it.get('href'), it.get('media-type'), (it.get('properties') or ''))
w(u'manifest items: %d\n' % len(manifest))

# every manifest href exists
for i, (href, mt, props) in manifest.items():
    path = 'OEBPS/' + href
    if path not in z.namelist():
        fail.append('missing manifest file: %s' % path)

spine = [ir.get('idref') for ir in opf.iter(OPFNS + 'itemref')]
w(u'spine items: %d\n' % len(spine))
for s in spine:
    if s not in manifest:
        fail.append('spine idref not in manifest: %s' % s)

# 2. links + ids
ids = {}
for n, root in parsed.items():
    if n.endswith('.xhtml'):
        ids[n] = set(e.get('id') for e in root.iter() if e.get('id'))
    elif n.endswith('.ncx'):
        ids[n] = set()

def resolve(base, ref):
    if ref.startswith('http'):
        return None, None
    path, _, frag = ref.partition('#')
    if not path:
        return base, frag
    # relative to base dir
    import posixpath
    full = posixpath.normpath(posixpath.join(posixpath.dirname(base), path))
    return 'OEBPS/' + full if not full.startswith('OEBPS/') else full, frag

nlinks = 0
for n, root in parsed.items():
    if not n.endswith('.xhtml'):
        continue
    for a in root.iter(XH + 'a'):
        href = a.get('href')
        if not href:
            continue
        nlinks += 1
        tgt, frag = resolve(n, href)
        if tgt is None:
            continue
        if tgt not in z.namelist():
            fail.append('broken link %s -> %s' % (n, href))
        elif frag and frag not in ids.get(tgt, set()):
            fail.append('missing anchor %s -> %s' % (n, href))
w(u'internal links checked: %d\n' % nlinks)

# ncx targets
ncx = parsed['OEBPS/toc.ncx']
NCX = '{http://www.daisy.org/z3986/2005/ncx/}'
npts = list(ncx.iter(NCX + 'content'))
for c in npts:
    src = c.get('src')
    tgt, frag = resolve('OEBPS/toc.ncx', src)
    if tgt not in z.namelist():
        fail.append('ncx bad src %s' % src)
    elif frag and frag not in ids.get(tgt, set()):
        fail.append('ncx bad anchor %s' % src)
w(u'ncx navpoints: %d\n' % len(npts))

# nav.xhtml anchors
nav = parsed['OEBPS/nav.xhtml']
nav_a = [a.get('href') for a in nav.iter(XH + 'a')]
w(u'nav entries: %d\n' % len(nav_a))
for href in nav_a:
    tgt, frag = resolve('OEBPS/nav.xhtml', href)
    if tgt not in z.namelist() or (frag and frag not in ids.get(tgt, set())):
        fail.append('nav bad href %s' % href)

# 3. img src check
nimg = 0
for n, root in parsed.items():
    if not n.endswith('.xhtml'):
        continue
    for im in root.iter(XH + 'img'):
        nimg += 1
        src = im.get('src')
        tgt, _ = resolve(n, src)
        if tgt not in z.namelist():
            fail.append('missing image %s -> %s' % (n, src))
w(u'img tags checked: %d\n' % nimg)

# 4. text integrity: body text chars vs docx
def strip_ws(s):
    return re.sub(r'\s+', '', s)

body_chars = 0
per_file = []
for i, s in enumerate(spine):
    href = manifest[s][0]
    path = 'OEBPS/' + href
    if path not in parsed:
        continue
    root = parsed[path]
    body_el = root.find(XH + 'body')
    txt = ''.join(body_el.itertext() if body_el is not None else root.itertext())
    c = len(strip_ws(txt))
    body_chars += c
    per_file.append((href, c))
w(u'\nspine text chars (incl. nav/titlepage): %d\n' % body_chars)
w(u'largest files: %s\n' % sorted(per_file, key=lambda x: -x[1])[:4])

# source chars
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
dz = zipfile.ZipFile(SRC)
droot = etree.fromstring(dz.read('word/document.xml'))
dbody = droot.find(W + 'body')
dparas = dbody.findall('.//' + W + 'p')
src_txt = ''.join(''.join(t.text or '' for t in p.iter(W + 't')) for p in dparas[368:207561])
src_chars = len(strip_ws(src_txt))
w(u'source chars (paras 368..207560): %d\n' % src_chars)

# generated body text without nav/titlepage/cover
gen = 0
for href, c in per_file:
    if href.startswith('text/part'):
        gen += c
w(u'generated chapter text chars: %d\n' % gen)
diff = src_chars - gen
w(u'difference: %d\n' % diff)
if abs(diff) > 0:
    # find first divergence
    w(u'WARNING: text mismatch\n')

w(u'\nFAILURES (%d):\n' % len(fail))
for f in fail[:60]:
    w(u'  %s\n' % f)
OUT.close()
print('failures:', len(fail))
