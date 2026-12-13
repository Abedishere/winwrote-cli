#!/usr/bin/env python
"""win: token-lean Windows app CLI for AI agents, over UI Automation.
Docs: README.md next to this file. Needs: comtypes, pywin32, Pillow (shot only)."""
import sys, os, json, time, ctypes, re, array, unicodedata
from ctypes import wintypes

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixel coordinates
except Exception:
    pass

import comtypes
comtypes.CoInitialize()
try:  # comtypes.client costs ~40ms a call: only needed once, to generate the wrapper
    from comtypes.gen import UIAutomationClient as U
except ImportError:
    import comtypes.client
    comtypes.client.GetModule('UIAutomationCore.dll')
    from comtypes.gen import UIAutomationClient as U
import win32gui, win32con, win32process, win32api

try:  # CUIAutomation8 elements also expose IUIAutomationElement3 (ShowContextMenu)
    UIA = comtypes.CoCreateInstance(U.CUIAutomation8._reg_clsid_, interface=U.IUIAutomation6)
    # On by default, AutoSetFocus focuses the target before every Invoke/Toggle/Scroll/SetValue. A background
    # window can't take focus, so each action stalled exactly 2s (measured 2.00s -> 0.00s) and some apps
    # grabbed the foreground. Off = instant and no focus change.
    UIA.AutoSetFocus = False
except Exception:  # pre-Windows 10 1809
    UIA = comtypes.CoCreateInstance(U.CUIAutomation._reg_clsid_, interface=U.IUIAutomation)
STATE = os.path.join(os.path.expanduser('~'), '.win-cli', 'state.json')
user32 = ctypes.windll.user32


class Fail(Exception):
    pass


# ---------- UIA ids ----------
P = dict(rid=30000, rect=30001, pid=30002, type=30003, kbfocus=30008, enabled=30010, aid=30011, cls=30012,
         hwnd=30020, offscreen=30022, name=30005, inv=30031, val=30043, tog=30041, sel=30036, exp=30028,
         value=30045, ro=30046, toggle=30086, expstate=30070, selected=30079,
         scroll=30034, scrollitem=30035, range=30033, txt=30040)
T = {50000: 'button', 50001: 'calendar', 50002: 'checkbox', 50003: 'combobox', 50004: 'edit', 50005: 'link',
     50006: 'image', 50007: 'listitem', 50008: 'list', 50009: 'menu', 50010: 'menubar', 50011: 'menuitem',
     50012: 'progress', 50013: 'radio', 50014: 'scrollbar', 50015: 'slider', 50016: 'spinner', 50017: 'statusbar',
     50018: 'tab', 50019: 'tabitem', 50020: 'text', 50021: 'toolbar', 50022: 'tooltip', 50023: 'tree',
     50024: 'treeitem', 50025: 'custom', 50026: 'group', 50027: 'thumb', 50028: 'grid', 50029: 'dataitem',
     50030: 'document', 50031: 'splitbutton', 50032: 'window', 50033: 'pane', 50034: 'header', 50035: 'headeritem',
     50036: 'table', 50037: 'titlebar', 50038: 'separator', 50039: 'zoom', 50040: 'appbar'}
INTERACTIVE = {'button', 'checkbox', 'combobox', 'edit', 'link', 'listitem', 'menuitem', 'radio', 'slider', 'spinner',
               'tabitem', 'treeitem', 'dataitem', 'document', 'splitbutton', 'headeritem'}
SKIP = {'scrollbar', 'thumb', 'separator', 'tooltip', 'titlebar'}
FOLD_MIN = 8


def clip(s, n):
    s = re.sub(r'\s+', ' ', s or '').strip()
    return s if len(s) <= n else s[:n - 1] + '…'


# ---------- state ----------
# Classes whose whole-subtree fetch fails (a provider stalls ~3s then E_FAIL): read level by level instead.
# Seeded with the WinUI 3 host panes measured failing in WhatsApp. Other failures count only for this run.
# ponytail: not persisted, an unknown bad host costs ~3s per call; persist (with expiry) if that shows up
POISON = {'WinUIDesktopWin32WindowClass', 'Microsoft.UI.Content.DesktopChildSiteBridge', 'InputSiteWindowClass'}


def load():
    try:
        with open(STATE, encoding='utf8') as f:
            st = json.load(f)
    except Exception:
        st = {'n': 0, 'refs': {}}
    st.pop('poison', None), st.pop('fails', None)  # dropped experiments
    return st


def save(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    if len(st['refs']) > 3000:  # keep the newest refs only
        keep = sorted(st['refs'], key=lambda r: int(r[1:]))[-2000:]
        st['refs'] = {k: st['refs'][k] for k in keep}
    tmp = STATE + '.%d' % os.getpid()
    with open(tmp, 'w', encoding='utf8') as f:
        json.dump(st, f)
    os.replace(tmp, STATE)  # ponytail: atomic, last writer wins; a lock if parallel agents start clashing on refs


# ---------- windows ----------
def proc_name(hwnd):
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        buf = ctypes.create_unicode_buffer(512)
        n = wintypes.DWORD(512)
        ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n))
        ctypes.windll.kernel32.CloseHandle(h)
        return os.path.basename(buf.value).lower()
    except Exception:
        return '?'


def cloaked(hwnd):
    v = ctypes.c_int(0)
    ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(v), 4)
    return v.value != 0


def windows():
    out = []

    def cb(h, _):
        if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h) and not cloaked(h) \
                and not (win32gui.GetWindowLong(h, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW):
            out.append(h)
        return True

    win32gui.EnumWindows(cb, None)
    return out  # z-order, topmost first


def wid(h):
    return 'w%x' % h


def find_window(arg):
    if not arg:
        raise Fail('needs a window: id from win list, or part of its title or exe name')
    if re.fullmatch(r'w[0-9a-f]+', arg):
        h = int(arg[1:], 16)
        if not win32gui.IsWindow(h):
            raise Fail(f'window {arg} is gone, run win list')
        return h
    a = arg.lower()
    for h in windows():
        if a in win32gui.GetWindowText(h).lower() or a == proc_name(h) or a + '.exe' == proc_name(h):
            return h
    raise Fail(f'no window matches "{arg}", run win list')


def head(h):
    st = ' [min]' if win32gui.IsIconic(h) else ''
    return f'@ {wid(h)} "{clip(win32gui.GetWindowText(h), 80)}" {proc_name(h)}{st}'


# ---------- tree ----------
def cache_req(scope=7):
    r = UIA.CreateCacheRequest()
    for v in P.values():
        r.AddProperty(v)
    r.TreeScope = scope  # 1 element, 3 + children, 7 + whole subtree
    r.TreeFilter = UIA.ControlViewCondition
    return r


def node(e):
    """One cached element -> dict (no children)."""
    g = e.GetCachedPropertyValue
    return {'el': e, 'type': T.get(g(P['type']), 'custom'), 'name': g(P['name']) or '', 'aid': g(P['aid']) or '',
            'cls': g(P['cls']) or '', 'rid': list(g(P['rid']) or []), 'off': bool(g(P['offscreen'])),
            'enabled': bool(g(P['enabled'])), 'inv': bool(g(P['inv'])), 'val': bool(g(P['val'])),
            'tog': bool(g(P['tog'])), 'sel': bool(g(P['sel'])), 'exp': bool(g(P['exp'])),
            'scroll': bool(g(P['scroll'])), 'scrollitem': bool(g(P['scrollitem'])), 'range': bool(g(P['range'])),
            'txt': bool(g(P['txt'])),
            'value': g(P['value']) if g(P['val']) else None, 'toggle': g(P['toggle']) if g(P['tog']) else None,
            'selected': bool(g(P['selected'])) if g(P['sel']) else None,
            'expstate': g(P['expstate']) if g(P['exp']) else None, 'rect': g(P['rect']), 'kids': []}


def cached_kids(e):
    try:
        arr = e.GetCachedChildren()
    except Exception:
        return []
    return [arr.GetElement(i) for i in range(arr.Length)] if arr else []


def snapshot(h, el=None):
    """Control tree of a window (or one element) -> nested dicts."""
    n = read_tree(h, el)
    # Electron apps (VS Code, Obsidian, Discord...) build page content only once a query reaches the document,
    # so the first read sees it empty. ponytail: up to 1s of re-reads; a truly blank page pays that once.
    if el is None and win32gui.GetClassName(h) == 'Chrome_WidgetWin_1':
        for _ in range(10):
            if not any(d['type'] == 'document' and not d['kids'] for d in walk(n)):
                break
            time.sleep(0.1)
            n = read_tree(h)
    return n


def read_tree(h, el=None):
    """One cross-process call when the app allows; if a provider makes the subtree fetch fail,
    that branch is read level by level and its class skipped for the rest of this run."""
    full, level = cache_req(7), cache_req(3)

    def deep(e):  # e has the whole subtree cached
        n = node(e)
        n['kids'] = [deep(k) for k in cached_kids(e)]
        return n

    built, missing = set(), []

    def build(e, cls):
        if cls not in POISON:
            try:
                return deep(e.BuildUpdatedCache(full))
            except comtypes.COMError:
                POISON.add(cls)  # for the rest of this run (win do, wait loops)
        try:
            c = e.BuildUpdatedCache(level)
        except comtypes.COMError:
            missing.append(cls)  # this branch is unreadable, the rest of the window still is
            return None
        n = node(c)
        if n['rid'] and tuple(n['rid']) in built:  # level-by-level walks can loop (e.g. open dropdowns)
            return None
        built.add(tuple(n['rid']))
        n['kids'] = [x for x in (build(k, k.CachedClassName or '') for k in cached_kids(c)) if x]
        return n

    root = el or UIA.ElementFromHandle(h)
    n = build(root, root.CurrentClassName or '')
    if not n:
        raise Fail('the app refused to expose its controls (UI Automation failed). Try win shot or win ocr')
    seen = set()  # WebView2 hosts expose the same web content under two parents: keep the first

    def dedupe(x):
        x['kids'] = [k for k in x['kids'] if not (k['rid'] and tuple(k['rid']) in seen)]
        for k in x['kids']:
            if k['rid']:
                seen.add(tuple(k['rid']))
        for k in x['kids']:
            dedupe(k)
    dedupe(n)
    n['partial'] = bool(missing)  # callers that decide on absence or uniqueness must not trust a partial read
    return n


def interactive(n):
    return n['type'] in INTERACTIVE or n['inv'] or n['tog']


class Refs:
    def __init__(self, st, h):
        self.st, self.h = st, h
        self.byrid = {tuple(v['rid']): k for k, v in st['refs'].items() if v['hwnd'] == h and v['rid']}

    def get(self, n):
        k = self.byrid.get(tuple(n['rid'])) if n['rid'] else None
        if not k:
            self.st['n'] += 1
            k = 'c%d' % self.st['n']
            if n['rid']:
                self.byrid[tuple(n['rid'])] = k
        old = self.st['refs'].get(k) or {}
        # label = last non-empty name: web inputs drop their name while they hold text (WhatsApp search)
        self.st['refs'][k] = {'hwnd': self.h, 'rid': n['rid'], 'type': n['type'], 'name': n['name'], 'aid': n['aid'],
                              'label': n['name'] or old.get('label', '')}
        return k


def tok(n, refs):
    s = f'[{refs.get(n)} {n["type"]} "{clip(n["name"], 60)}"'
    if n['toggle'] is not None and n['type'] in ('checkbox', 'radio', 'button', 'menuitem', 'listitem', 'treeitem'):
        s += ' [x]' if n['toggle'] == 1 else ' [-]' if n['toggle'] == 2 else ' [ ]'
    if n['selected']:
        s += ' selected'
    if n['value'] is not None and n['type'] in ('edit', 'combobox', 'document', 'spinner', 'slider') or \
            (n['value'] and n['type'] not in ('link',)):
        s += f' ="{clip(str(n["value"]), 50)}"'
    elif n['type'] == 'combobox':  # XAML comboboxes (Settings) hold their choice in the Selection pattern only
        try:
            arr = n['el'].GetCurrentPattern(10001).QueryInterface(U.IUIAutomationSelectionPattern).GetCurrentSelection()
            s += f' ="{clip(", ".join(arr.GetElement(i).CurrentName for i in range(arr.Length)), 50)}"'
        except Exception:
            pass
    if n['expstate'] in (0, 1) and n['type'] in ('combobox', 'treeitem', 'menuitem', 'splitbutton', 'button'):
        s += ' collapsed' if n['expstate'] == 0 else ' expanded'
    if not n['enabled']:
        s += ' disabled'
    return s + ']'


def norm(s):
    """Field text compared loosely on whitespace only: editors add newlines and nbsp."""
    return ' '.join(s.split())


def plain(s):
    """Text without bidi/format marks and with single spaces, for comparing names."""
    return ' '.join(''.join(c for c in s if unicodedata.category(c) != 'Cf').split())


def sig(n):
    return n['type'] + '.' + n['cls']


def outline(root, refs, o):
    """Render a snapshot as compact lines. Unnamed containers are transparent."""
    show_all = o.get('all')

    def visible(n):
        return n['type'] not in SKIP and (show_all or not n['off'])

    def render(n, depth, out, row=''):
        """row = name of the nearest clickable ancestor: parts that only repeat it are left out."""
        if not visible(n):
            return
        ind = '  ' * depth
        repeats = bool(n['name']) and plain(n['name']) in plain(row) or \
            bool(row) and not n['name'] and n['type'] in ('group', 'custom', 'dataitem', 'listitem')  # unnamed part of a row
        if interactive(n):
            vk = [k for k in n['kids'] if visible(k)]
            if not (n['inv'] or n['tog'] or n['sel'] or n['exp'] or n['val']) and len(vk) == 1 \
                    and interactive(vk[0]) and vk[0]['name'] == n['name']:
                return render(vk[0], depth, out, row)  # pattern-less wrapper of its clickable twin (WhatsApp rows)
            if repeats and not (n['inv'] or n['tog']) and n['type'] in ('dataitem', 'listitem', 'treeitem', 'group', 'custom', 'text'):
                return children(n, depth, out, row)  # a piece of the row: clicking the row does it
            out.append(ind + tok(n, refs))
            # a button's text children just repeat its name. Open children when they add something:
            # expanded menus/trees, list rows, clickable containers (web apps put Invoke on divs), documents
            if n['kids'] and (n['expstate'] == 1 or not n['name'] or
                              n['type'] in ('dataitem', 'listitem', 'document', 'group', 'pane', 'custom')):
                children(n, depth + 1, out, n['name'] if n['type'] != 'document' else row)
            return
        if n['type'] in ('text', 'image', 'statusbar', 'progress'):
            if (n['name'] or n['value']) and not repeats:
                extra = f' ={clip(str(n["value"]), 40)}' if n['type'] == 'progress' and n['value'] else ''
                out.append(ind + ('img "%s"' % clip(n['name'], 80) if n['type'] == 'image' else clip(n['name'], 200)) + extra)
            children(n, depth, out, row)
            return
        if not repeats and (n['name'] and n['type'] not in ('pane', 'custom') or n['type'] in ('menubar', 'toolbar', 'list', 'tree', 'tab', 'grid', 'table', 'menu', 'group') and n['name']):
            sub = []
            children(n, depth + 1, sub, row)
            out.append(ind + (f'{n["type"]} "{clip(n["name"], 50)}":' if sub else clip(n['name'], 200)))  # empty: just its label
            out.extend(sub)
        else:
            children(n, depth, out, row)

    def children(n, depth, out, row=''):
        kids = [k for k in n['kids'] if visible(k)]
        i = 0
        while i < len(kids):
            j = i
            while j < len(kids) and sig(kids[j]) == sig(kids[i]):
                j += 1
            run = kids[i:j]
            show = o.get('show')
            if show and len(run) >= max(FOLD_MIN, show + 3):
                for k in run[:show]:
                    render(k, depth, out, row)
                out.append('  ' * depth + f'…+{len(run) - show} similar (win tree {wid(refs.h)} --expand {refs.get(n)})')
            else:
                for k in run:
                    render(k, depth, out, row)
            i = j

    def draw(show):
        out = []
        o['show'] = show
        render(root, 0, out)
        return join(out)

    mx = float('inf') if o.get('raw') else int(o.get('max') or 8000)
    lines = draw(None)
    if not o.get('nofold') and len('\n'.join(lines)) > mx:
        for show in (40, 20, 10, 5):
            lines = draw(show)
            if len('\n'.join(lines)) <= mx:
                break
    if o.get('interactive'):
        lines = [l for l in lines if '[c' in l or l.rstrip().endswith(':') or 'similar (win' in l]
    if o.get('lines'):
        extra = len(lines) - o['lines']
        lines = lines[:o['lines']] + ([f'…+{extra} lines (win tree)'] if extra > 0 else [])
    s = '\n'.join(lines)
    if len(s) > mx:
        s = s[:int(mx)] + f'\n…truncated, {len(s) / 1000:.1f}k chars. Narrow with --region <ref> or --max N'
    return s or '(no controls)'


def join(lines):
    """Merge runs of sibling tokens at the same indent into one line (<=160 chars)."""
    out = []
    for l in lines:
        st = l.lstrip()
        if out and st.startswith('[c') and out[-1].lstrip().startswith('[c') and \
                len(l) - len(st) == len(out[-1]) - len(out[-1].lstrip()) and len(out[-1]) + len(st) < 160 \
                and ' similar ' not in out[-1]:
            out[-1] += ' ' + st
        else:
            out.append(l)
    return out


def walk(n):
    yield n
    for k in n['kids']:
        yield from walk(k)


# ---------- resolve a ref back to a live element ----------
HIT = []  # what a selector resolved to, echoed after the action
SEL_WAIT = [3.0]  # seconds a selector waits for its control (--t)


def is_ref(s):
    return bool(re.fullmatch(r'c\d+', s or '') or re.fullmatch(r'[^/]+/.+', s or ''))


def select_node(st, sel, wait=3.0):
    """'<win>/<type:text>' -> the one control it names. Exact name beats prefix beats substring; a plain
    wrapper loses to its clickable twin; two separate matches = error (never a guess). Waits for the
    control to appear, so a do-batch can step through screens."""
    w, q = sel.split('/', 1)
    role = None
    m = re.fullmatch(r'([a-z]+):(.*)', q)
    if m:
        role, q = m.group(1), m.group(2)
    said, q = q, plain(q).lower()
    end = time.time() + wait
    while True:
        h = find_window(w)
        label = {tuple(v['rid']): v.get('label', '') for v in st['refs'].values() if v['hwnd'] == h and v['rid']}
        name = lambda n: plain(n['name'] or label.get(tuple(n['rid']), ''))
        hits, inside = [], {}  # inside: id of a hit -> ids of the hits it sits within (a piece of that row)
        def scan(n, under):
            ok = not n['off'] and n['type'] not in SKIP and (n['type'] == role if role else interactive(n)) \
                and q in (name(n) + ' ' + n['aid']).lower()
            if ok:
                hits.append(n)
                inside[id(n)] = under
            for k in n['kids']:
                scan(k, under + (id(n),) if ok else under)
        scan(snapshot(h), ())
        for tier in (lambda s: s == q, lambda s: s.startswith(q), lambda s: True):
            best = [n for n in hits if tier(name(n).lower())]
            if best:
                break
        acts = [n for n in best if n['inv'] or n['tog'] or n['sel'] or n['exp'] or n['val']]
        best = acts or best
        ids = {id(n) for n in best}
        best = [n for n in best if not ids & set(inside[id(n)])]
        if len(best) == 1:
            refs = Refs(st, h)
            HIT.append(tok(best[0], refs))
            return h, best[0], None
        if best or time.time() > end:
            break
        time.sleep(0.2)
    if not best:
        raise Fail(f'nothing matches "{sel}" (waited {wait:g}s). win find {w} "{said}" to look')
    refs = Refs(st, h)
    raise Fail(f'"{sel}" is ambiguous, be more specific or use a ref:\n' + '\n'.join(tok(n, refs) for n in best[:8]))


def resolve(st, ref):
    if is_ref(ref) and '/' in ref:
        return select_node(st, ref, SEL_WAIT[0])
    if not re.fullmatch(r'c\d+', ref or ''):
        raise Fail('needs a ref like c12 (from win tree or win find), or a selector like notepad/button:Save')
    r = st['refs'].get(ref)
    if not r:
        raise Fail(f'unknown ref {ref}, run win tree or win find again')
    h = r['hwnd']
    if not win32gui.IsWindow(h):
        raise Fail(f'window for {ref} is gone, run win list')
    n = by_rid(h, r['rid'])
    if n:
        return h, n, None
    # element re-created: same type+name+aid, but only if exactly one control matches
    root = snapshot(h)
    same = [x for x in walk(root) if x['type'] == r['type'] and x['name'] == r['name'] and x['aid'] == r['aid']]
    if len(same) != 1 or root['partial']:
        raise Fail(f'stale ref {ref}, run win tree or win find again')
    return h, same[0], None


def by_rid(h, rid):
    """Direct lookup by RuntimeId: one provider-side search instead of re-reading the whole window."""
    if not rid:
        return None
    try:
        e = UIA.ElementFromHandle(h).FindFirstBuildCache(
            7, UIA.CreatePropertyCondition(P['rid'], array.array('i', rid)), cache_req(1))
    except comtypes.COMError:
        return None
    return node(e) if e else None


def pattern(n, pid, iface):
    return n['el'].GetCurrentPattern(pid).QueryInterface(iface)


# ---------- real input (only with --real; takes focus) ----------
def front(h):
    if win32gui.IsIconic(h):
        win32gui.ShowWindow(h, win32con.SW_RESTORE)
    try:
        win32api.keybd_event(0x12, 0, 0, 0)  # alt tap lifts the foreground lock
        win32gui.SetForegroundWindow(h)
        win32api.keybd_event(0x12, 0, 2, 0)
    except Exception:
        pass
    time.sleep(0.15)


def real_click(h, n, double=False, right=False, at=None):
    front(h)
    if at:
        x, y = at
    else:
        r = n['el'].CurrentBoundingRectangle
        x, y = (r.left + r.right) // 2, (r.top + r.bottom) // 2
    if not ours(win32gui.WindowFromPoint((x, y)), h):  # real input goes to whatever is on top
        raise Fail('another window covers that point (or it is outside the window), not clicking')
    down, up = (win32con.MOUSEEVENTF_RIGHTDOWN, win32con.MOUSEEVENTF_RIGHTUP) if right else \
        (win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP)
    old = win32api.GetCursorPos()
    win32api.SetCursorPos((x, y))
    for _ in range(2 if double else 1):
        win32api.mouse_event(down, 0, 0)
        win32api.mouse_event(up, 0, 0)
    time.sleep(0.05)
    win32api.SetCursorPos(old)


def ours(w, h):
    """Window w belongs to app window h (same root, or a popup it owns)."""
    if not w:
        return False
    r, rh = win32gui.GetAncestor(w, 2), win32gui.GetAncestor(h, 2)  # GA_ROOT
    return r == rh or win32gui.GetWindow(r, 4) == rh  # GW_OWNER


def post_click(h, x, y, double=False, right=False):
    """Background click at screen x,y: mouse messages posted to the deepest child window there.
    No cursor move, no focus change. Works for most Win32/canvas apps; some apps ignore posted input."""
    hw = h
    while True:  # walk down child windows at that point (works even if the window is covered)
        cx, cy = win32gui.ScreenToClient(hw, (x, y))
        c = win32gui.ChildWindowFromPointEx(hw, (cx, cy), 1 | 4)  # skip invisible + transparent
        if not c or c == hw:
            break
        hw = c
    cx, cy = win32gui.ScreenToClient(hw, (x, y))
    lp = (cy & 0xFFFF) << 16 | (cx & 0xFFFF)
    dn, upm, dbl, mk = (0x204, 0x205, 0x206, 2) if right else (0x201, 0x202, 0x203, 1)
    win32api.PostMessage(hw, 0x200, 0, lp)  # WM_MOUSEMOVE
    win32api.PostMessage(hw, dn, mk, lp)
    win32api.PostMessage(hw, upm, 0, lp)
    if double:
        win32api.PostMessage(hw, dbl, mk, lp)
        win32api.PostMessage(hw, upm, 0, lp)


VK = {'enter': 0x0D, 'tab': 0x09, 'escape': 0x1B, 'esc': 0x1B, 'backspace': 0x08, 'delete': 0x2E, 'space': 0x20,
      'up': 0x26, 'down': 0x28, 'left': 0x25, 'right': 0x27, 'home': 0x24, 'end': 0x23, 'pageup': 0x21,
      'pagedown': 0x22, 'f1': 0x70, 'f2': 0x71, 'f3': 0x72, 'f4': 0x73, 'f5': 0x74, 'f6': 0x75, 'f7': 0x76,
      'f8': 0x77, 'f9': 0x78, 'f10': 0x79, 'f11': 0x7A, 'f12': 0x7B, 'win': 0x5B,
      'arrowup': 0x26, 'arrowdown': 0x28, 'arrowleft': 0x25, 'arrowright': 0x27}
MOD = {'ctrl': 0x11, 'control': 0x11, 'shift': 0x10, 'alt': 0x12, 'win': 0x5B}


def parse_combo(combo):
    parts = combo.split('+')
    key = parts[-1].lower()
    mods = []
    for m in parts[:-1]:
        if m.lower() not in MOD:
            raise Fail(f'unknown modifier {m}')
        mods.append(MOD[m.lower()])
    if key in VK:
        vk = VK[key]
    elif len(key) == 1:
        vk = win32api.VkKeyScan(key) & 0xFF
    else:
        raise Fail(f'unknown key {parts[-1]}, use Enter Tab Escape Backspace Delete Up Down Left Right Home End F1-F12 or one character')
    return mods, vk


def send_combo(combo):
    mods, vk = parse_combo(combo)
    for m in mods:
        win32api.keybd_event(m, 0, 0, 0)
    win32api.keybd_event(vk, 0, 0, 0)
    win32api.keybd_event(vk, 0, 2, 0)
    for m in reversed(mods):
        win32api.keybd_event(m, 0, 2, 0)


def post_key(hwnd, combo):
    """Background key: posted straight to the window, no focus change. Modifiers can't be posted reliably."""
    mods, vk = parse_combo(combo)
    if mods:
        raise Fail(f'{combo} needs modifiers, which only work with --real (takes focus)')
    win32api.PostMessage(hwnd, win32con.WM_KEYDOWN, vk, 0)
    if vk == 0x0D:
        win32api.PostMessage(hwnd, win32con.WM_CHAR, 0x0D, 0)
    win32api.PostMessage(hwnd, win32con.WM_KEYUP, vk, 0xC0000001)


class KI(ctypes.Structure):
    _fields_ = [('wVk', wintypes.WORD), ('wScan', wintypes.WORD), ('dwFlags', wintypes.DWORD),
                ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [('ki', KI), ('pad', ctypes.c_byte * 32)]
    _fields_ = [('type', wintypes.DWORD), ('u', _U)]


def send_text(text):
    data = text.encode('utf-16-le')  # UTF-16 units, so emoji go as surrogate pairs
    for j in range(0, len(data), 2):
        for flags in (4, 6):  # KEYEVENTF_UNICODE, + KEYUP
            i = INPUT(type=1)
            i.u.ki = KI(0, int.from_bytes(data[j:j + 2], 'little'), flags, 0, 0)
            if not user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT)):
                raise Fail('keyboard input was blocked (an elevated window or the lock screen has focus)')


def native_hwnd(n, h):
    try:
        x = n['el'].CurrentNativeWindowHandle
        return x or h
    except Exception:
        return h


# ---------- commands ----------
def c_list(st, a, f):
    fg = win32gui.GetForegroundWindow()
    rows = []
    for h in windows():
        mark = '*' if h == fg else ' '
        mn = ' [min]' if win32gui.IsIconic(h) else ''
        rows.append(f'{mark} {wid(h)} "{clip(win32gui.GetWindowText(h), 60)}" {proc_name(h)}{mn}')
    return '\n'.join(rows) or 'no windows'


def opts(f):
    return {'max': f.get('max'), 'raw': f.get('raw'), 'all': f.get('all'), 'interactive': f.get('i') or f.get('interactive'),
            'nofold': bool(f.get('expand') or f.get('raw'))}


def c_tree(st, a, f):
    h = find_window(a[0] if a else None)
    refs = Refs(st, h)
    r = f.get('expand') or f.get('region')
    if r:  # read only that part of the window
        rr = st['refs'].get(r)
        n = rr and rr['hwnd'] == h and by_rid(h, rr['rid'])
        if not n:
            raise Fail(f'stale or unknown region ref {r}')
        root = snapshot(h, n['el'])
    else:
        root = snapshot(h)
    o = opts(f)
    if f.get('lines'):
        o['lines'] = int(f['lines'])
    out = head(h) + '\n' + outline(root, refs, o)
    if not r and proc_name(h).lower() in BROWSERS and not any(n['type'] == 'document' for n in walk(root)):
        out += '\n(page content hidden: Chromium shows it only to screen readers. For web pages use the web CLI)'
    return out


BROWSERS = {'chrome.exe', 'opera.exe', 'msedge.exe', 'brave.exe', 'vivaldi.exe'}


def c_find(st, a, f):
    if len(a) < 2:
        raise Fail('find needs a window and text: win find notepad "Save" (or type:text, e.g. button:Save)')
    h = find_window(a[0])
    q = ' '.join(a[1:])
    role = None
    m = re.fullmatch(r'([a-z]+):(.*)', q)
    if m:
        role, q = m.group(1), m.group(2)
    q = q.lower()
    refs = Refs(st, h)
    hits = []
    for n in walk(snapshot(h)):
        if n['type'] in SKIP or (n['off'] and not f.get('all')):
            continue
        if role and n['type'] != role:
            continue
        hay = (n['name'] + ' ' + n['aid'] + ' ' + str(n['value'] or '')).lower()
        if q in hay and (interactive(n) or role or n['type'] in ('text', 'list', 'tree', 'pane', 'group', 'window', 'menu', 'toolbar')):
            hits.append(tok(n, refs) if interactive(n) or role else f'[{refs.get(n)} {n["type"]} "{clip(n["name"], 70)}"]')
        if len(hits) >= 30:
            break
    return '\n'.join(hits) or 'no match'


def parse_at(h, s):
    m = re.fullmatch(r'\s*(-?\d+)\s*,\s*(-?\d+)\s*', s or '')
    if not m:
        raise Fail('--at needs x,y in window pixels, as in win shot / win ocr output, e.g. --at 120,48')
    l, t, r, b = win32gui.GetWindowRect(h)
    x, y = l + int(m.group(1)), t + int(m.group(2))
    if not (l <= x < r and t <= y < b):
        raise Fail(f'--at {s} is outside the window ({r - l}x{b - t})')
    return x, y


def c_click(st, a, f):
    if f.get('at'):  # coordinates: for canvas apps and games with no control tree
        h = find_window(a[0] if a else None)
        x, y = parse_at(h, f['at'])
        if f.get('real'):
            real_click(h, None, f.get('double'), f.get('right'), (x, y))
            return 'ok (real mouse click, took focus)'
        n = not (f.get('double') or f.get('right')) and control_at(h, x, y)
        r = n and pattern_click(n)  # a real control there: its pattern works where posted clicks are ignored
        if r:
            return f'{r} ({n["type"]} "{clip(n["name"], 40)}" at that point)'
        post_click(h, x, y, f.get('double'), f.get('right'))
        return 'ok (posted to the window; if nothing happened the app ignores posted input, rerun with --real)'
    h, n, _ = resolve(st, a[0] if a else None)
    if f.get('real') or f.get('double'):
        real_click(h, n, f.get('double'), f.get('right'))
        return 'ok (real mouse click, took focus)'
    if f.get('right'):
        try:
            n['el'].QueryInterface(U.IUIAutomationElement3).ShowContextMenu()
            return 'ok context menu (win tree to see it)'
        except Exception:
            raise Fail(f'{a[0]} has no background context menu. Rerun with --real (takes focus)')
    r = pattern_click(n)
    if r:
        return r
    try:
        pattern(n, 10018, U.IUIAutomationLegacyIAccessiblePattern).DoDefaultAction()
        return 'ok (default action)'
    except Exception:
        raise Fail(f'{a[0]} has no background click (no Invoke/Toggle/Select pattern). Rerun with --real to use the mouse (takes focus)')


def pattern_click(n):
    """Click through UIA patterns, no input at all. None if the element has none of them."""
    if n['tog']:  # before Invoke: checkboxes often expose both, Toggle reports the new state
        p = pattern(n, 10015, U.IUIAutomationTogglePattern)
        p.Toggle()
        return 'ok ' + ['[ ]', '[x]', '[-]'][p.CurrentToggleState]
    if n['inv']:
        pattern(n, 10000, U.IUIAutomationInvokePattern).Invoke()
        return 'ok'
    if n['sel']:
        pattern(n, 10010, U.IUIAutomationSelectionItemPattern).Select()
        return 'ok selected'
    if n['exp']:
        p = pattern(n, 10005, U.IUIAutomationExpandCollapsePattern)
        (p.Collapse if p.CurrentExpandCollapseState == 1 else p.Expand)()
        return 'ok ' + ('expanded' if p.CurrentExpandCollapseState == 1 else 'collapsed')
    return None


def control_at(h, x, y):
    """Smallest clickable control of window h whose box holds screen point x,y. Read from the tree, not
    hit-tested on screen, so it works while the window is covered. None on canvas apps.
    ponytail: smallest box wins, wrong only if a same-window popup overlaps a smaller control."""
    l, t, r, b = win32gui.GetWindowRect(h)
    best = None
    try:
        root = snapshot(h)
    except Exception:  # provider unreadable: the caller posts the click instead
        return None
    for n in walk(root):
        L, T, W, H = n['rect']  # cached rect = (left, top, width, height)
        if (n['off'] or not n['enabled'] or not (n['tog'] or n['inv'] or n['sel'] or n['exp'])
                or n['type'] in ('window', 'pane', 'document') or W * H * 4 > (r - l) * (b - t)):
            continue  # a box over a quarter of the window is a canvas or container: post there instead
        if L <= x < L + W and T <= y < T + H and (not best or W * H < best['rect'][2] * best['rect'][3]):
            best = n
    return best


def c_type(st, a, f):
    if len(a) < 1:
        raise Fail('type needs a ref and text')
    h, n, _ = resolve(st, a[0])
    text = ' '.join(a[1:])
    if f.get('real'):
        front(h)
        n['el'].SetFocus()
        # no own window = web/XAML content (WhatsApp): UIA claims focus but keys get lost until a real click
        if not native_hwnd(n, 0) or not n['el'].CurrentHasKeyboardFocus:
            real_click(h, n)
        if not ours(win32gui.GetForegroundWindow(), h):  # keys go to the foreground window: never someone else's
            raise Fail(f'could not bring {a[0]} to the front, nothing typed')
        p = pattern(n, 10002, U.IUIAutomationValuePattern) if n['val'] else None
        before = (p.CurrentValue or '') if p else ''
        send_combo('ctrl+a' if f.get('clear') else 'ctrl+end')
        if f.get('clear'):
            send_combo('delete')
        send_text(text)
        if p:  # the whole field must read as expected before anything else (Enter would send it)
            want = norm(text if f.get('clear') else before + text)
            for _ in range(10):
                got = norm(p.CurrentValue or '')
                if got == want:
                    break
                time.sleep(0.05)
            else:
                raise Fail(f'typed, but {a[0]} holds "{clip(got, 40)}", not "{clip(want, 40)}"; check it before going on')
        if f.get('enter'):
            send_combo('enter')
        return 'ok (real keyboard, took focus)'
    hw = native_hwnd(n, 0)
    if hw and hw != h and re.search(r'edit|richedit', win32gui.GetClassName(hw), re.I):
        # native edit: WM_SETTEXT sets text without the focus grab the UIA Win32 proxy does
        if f.get('append') and not f.get('clear'):
            ln = win32gui.SendMessage(hw, win32con.WM_GETTEXTLENGTH, 0, 0)
            buf = ctypes.create_unicode_buffer(ln + 1)
            user32.SendMessageW(hw, win32con.WM_GETTEXT, ln + 1, buf)
            text = buf.value + text
        user32.SendMessageW(hw, win32con.WM_SETTEXT, 0, ctypes.c_wchar_p(text))
        if f.get('enter'):
            post_key(hw, 'enter')
        return 'ok'
    if hw and 'TRACKBAR32' in win32gui.GetClassName(hw).upper():  # native slider: its MSAA Value is fake
        try:
            v = int(float(text))
        except ValueError:
            raise Fail(f'{a[0]} is a slider, give a number')
        user32.SendMessageW(hw, 0x405, 1, v)  # TBM_SETPOS
        vert = win32gui.GetWindowLong(hw, win32con.GWL_STYLE) & 2  # TBS_VERT
        user32.SendMessageW(win32gui.GetParent(hw), 0x115 if vert else 0x114, (v << 16) | 4, hw)  # WM_H/VSCROLL thumbpos
        return f'ok {user32.SendMessageW(hw, 0x400, 0, 0)}'  # TBM_GETPOS
    if not n['val'] and n['range']:  # slider / spinner without a text value
        try:
            v = float(text)
        except ValueError:
            raise Fail(f'{a[0]} is a slider, give a number')
        p = pattern(n, 10003, U.IUIAutomationRangeValuePattern)
        p.SetValue(v)
        return f'ok {p.CurrentValue:g} (range {p.CurrentMinimum:g}..{p.CurrentMaximum:g})'
    if not n['val']:
        raise Fail(f'{a[0]} is not a settable field (no Value pattern). Rerun with --real to type with the keyboard (takes focus)')
    p = pattern(n, 10002, U.IUIAutomationValuePattern)
    if p.CurrentIsReadOnly:
        raise Fail(f'{a[0]} is read-only')
    new = text if f.get('clear') or not f.get('append') else (p.CurrentValue or '') + text
    p.SetValue(new)
    for _ in range(5):  # some editors (WhatsApp's message box) accept SetValue and drop it: never report a fake ok
        got = p.CurrentValue or ''
        if norm(got) == norm(new):
            break
        time.sleep(0.05)
    else:
        raise Fail(f'{a[0]} ignored the background text (it holds "{clip(got, 40)}"). Rerun with --real (takes focus)')
    if f.get('enter'):
        post_key(native_hwnd(n, h), 'enter')
    return 'ok'


def win32_combo_select(n, want):
    """Native Win32/WinForms combobox: select by window messages, no popup and no focus."""
    hw = native_hwnd(n, 0)
    if not hw or 'combobox' not in win32gui.GetClassName(hw).lower():
        return None
    count = win32gui.SendMessage(hw, 0x146, 0, 0)  # CB_GETCOUNT
    items = []
    for i in range(count):
        ln = win32gui.SendMessage(hw, 0x149, i, 0)  # CB_GETLBTEXTLEN
        buf = ctypes.create_unicode_buffer(ln + 1)
        user32.SendMessageW(hw, 0x148, i, buf)  # CB_GETLBTEXT
        items.append(buf.value)
    idx = next((i for i, t in enumerate(items) if t.lower() == want.lower()), None)
    if idx is None:
        idx = next((i for i, t in enumerate(items) if want.lower() in t.lower()), None)
    if idx is None:
        raise Fail(f'no option "{want}". Options: ' + ' | '.join(clip(t, 30) for t in items[:30]))
    win32gui.SendMessage(hw, 0x14E, idx, 0)  # CB_SETCURSEL
    parent = win32gui.GetParent(hw)
    cid = win32gui.GetDlgCtrlID(hw) if hasattr(win32gui, 'GetDlgCtrlID') else user32.GetDlgCtrlID(hw)
    win32gui.SendMessage(parent, win32con.WM_COMMAND, (1 << 16) | (cid & 0xFFFF), hw)  # CBN_SELCHANGE
    return 'ok ' + items[idx]


def c_select(st, a, f):
    if len(a) < 2:
        raise Fail('select needs a ref and an option')
    h, n, root = resolve(st, a[0])
    want = ' '.join(a[1:]).lower()
    if n['type'] == 'combobox':
        r = win32_combo_select(n, ' '.join(a[1:]))
        if r:
            return r
    exp = None
    if n['exp']:
        exp = pattern(n, 10005, U.IUIAutomationExpandCollapsePattern)
        if exp.CurrentExpandCollapseState != 1:
            exp.Expand()
            time.sleep(0.2)
    ok = lambda x: x['sel'] and x['type'] in ('listitem', 'dataitem', 'treeitem', 'tabitem', 'radio')
    # options inside the target first (dropdown lists hang under the combobox), else anywhere in the window
    cand = [x for x in walk(snapshot(h, n['el'])) if ok(x)] or [x for x in walk(snapshot(h)) if ok(x)]
    hit = next((x for x in cand if x['name'].lower() == want), None) or next((x for x in cand if want in x['name'].lower()), None)
    if not hit:
        if exp:
            exp.Collapse()
        raise Fail(f'no option "{" ".join(a[1:])}". Options: ' + ' | '.join(clip(x['name'], 30) for x in cand[:20]))
    pattern(hit, 10010, U.IUIAutomationSelectionItemPattern).Select()
    if exp:
        try:
            exp.Collapse()
        except Exception:
            pass
    return 'ok ' + hit['name']


def c_key(st, a, f):
    if len(a) < 2:
        raise Fail('key needs a window (or ref) and a key: win key notepad ctrl+s')
    target, combo = a[0], a[1]
    if is_ref(target):
        h, n, _ = resolve(st, target)
        hw = native_hwnd(n, h)
    else:
        h = hw = find_window(target)
    if f.get('real'):
        front(h)
        if is_ref(target):
            n['el'].SetFocus()
        send_combo(combo)
        return 'ok (real keyboard, took focus)'
    post_key(hw, combo)
    return 'ok'


def c_text(st, a, f):
    h = find_window(a[0] if a else None)
    seen, out = set(), []
    mx = int(f.get('max') or 4000)
    for n in walk(snapshot(h)):
        if n['type'] in SKIP or n['off']:
            continue
        body = None
        if n['txt'] and n['type'] in ('document', 'edit') and not n['value']:  # Word, rich editors: TextPattern
            try:
                body = pattern(n, 10014, U.IUIAutomationTextPattern).DocumentRange.GetText(mx)
            except Exception:
                pass
        for t in (n['name'], n['value'] if isinstance(n['value'], str) else None, body):
            t = (t or '').strip()
            if t and t not in seen:
                seen.add(t)
                out.append(t)
    s = '\n'.join(out)
    return s[:mx] + (f'\n…+{(len(s) - mx) / 1000:.1f}k chars (--max N)' if len(s) > mx else '') if s else '(no text)'


def c_wait(st, a, f):
    if not a:
        raise Fail('wait needs a window title, or a window and text: win wait notepad "Saved"')
    end = time.time() + float(f.get('t') or 10)
    q = ' '.join(a[1:])
    while time.time() < end:
        try:
            h = find_window(a[0])
            if not q:
                return 'ok ' + head(h)[2:]
            root = snapshot(h)
            hay = '\n'.join((n['name'] or '') + ' ' + str(n['value'] or '') for n in walk(root))
            # gone: needs a complete read, an unreadable branch could still hold the text
            if q.startswith('gone:') and q[5:] not in hay and not root['partial'] or not q.startswith('gone:') and q in hay:
                return 'ok'
        except Fail:
            pass
        time.sleep(0.3)
    raise Fail(f'timeout after {f.get("t") or 10}s waiting for {" ".join(a)}')


def c_launch(st, a, f):
    if not a:
        raise Fail('launch needs a command, e.g. win launch notepad')
    before = set(windows())
    import subprocess
    subprocess.Popen(' '.join(a), shell=True)
    end = time.time() + float(f.get('t') or 15)
    while time.time() < end:
        time.sleep(0.3)
        new = [h for h in windows() if h not in before]
        if new:
            time.sleep(0.4)
            return 'ok ' + head(new[0])[2:]
    raise Fail('started, but no new window appeared. It may have reused an existing window: run win list')


def window_pattern(h):
    return UIA.ElementFromHandle(h).GetCurrentPattern(10009).QueryInterface(U.IUIAutomationWindowPattern)


def c_close(st, a, f):
    h = find_window(a[0] if a else None)
    try:
        window_pattern(h).Close()
    except Exception:
        win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
    time.sleep(0.3)
    return 'ok closed' if not win32gui.IsWindow(h) else 'ok close requested (window still open, maybe a save prompt: win tree it)'


def c_state(state):
    def run(st, a, f):
        h = find_window(a[0] if a else None)
        if state == 'focus':
            front(h)
        else:
            win32gui.ShowWindow(h, {'min': win32con.SW_MINIMIZE, 'max': win32con.SW_MAXIMIZE, 'restore': win32con.SW_SHOWNOACTIVATE}[state])
        return 'ok'
    return run


def c_scroll(st, a, f):
    if not a:
        raise Fail('scroll needs a window or ref, then up|down|left|right (or into, for a ref)')
    d = (a[1] if len(a) > 1 else 'down').lower()
    if is_ref(a[0]):
        h, n, _ = resolve(st, a[0])
        if d == 'into':
            if not n['scrollitem']:
                raise Fail(f'{a[0]} cannot scroll itself into view')
            pattern(n, 10017, U.IUIAutomationScrollItemPattern).ScrollIntoView()
            return 'ok'
        cand, e, walker = [], n['el'], UIA.ControlViewWalker
        while e:  # the element, then its ancestors, nearest first
            cand.append(e)
            e = walker.GetParentElement(e)
    else:
        h = find_window(a[0])
        big = [x for x in walk(snapshot(h)) if x['scroll'] and not x['off']]
        area = lambda x: x['rect'][2] * x['rect'][3] if x['rect'] else 0  # UIA rect = left, top, width, height
        cand = [x['el'] for x in sorted(big, key=area, reverse=True)]
    step = 4 if f.get('small') else 3  # small/large increment
    amt = {'down': (2, step), 'up': (2, step - 3), 'right': (step, 2), 'left': (step - 3, 2)}.get(d)
    if not amt:
        raise Fail(f'unknown direction {d}, use up down left right into')
    vert, p = d in ('up', 'down'), None
    for e in cand:  # first pane that can actually scroll on this axis
        if e.GetCurrentPropertyValue(P['scroll']):
            q = e.GetCurrentPattern(10004).QueryInterface(U.IUIAutomationScrollPattern)
            if q.CurrentVerticallyScrollable if vert else q.CurrentHorizontallyScrollable:
                p = q
                break
    if not p:
        raise Fail(f'nothing scrolls {d} there. Try win key <win> pagedown, or --real')
    for _ in range(int(f.get('n') or 1)):
        p.Scroll(*amt)
    v, hz = p.CurrentVerticalScrollPercent, p.CurrentHorizontalScrollPercent
    return 'ok' + (f' v={v:.0f}%' if v >= 0 else '') + (f' h={hz:.0f}%' if hz >= 0 else '')


def grab(st, target):
    """Pixels of a window (or one ref's box) even behind other windows -> (PIL image, left, top) in screen px."""
    crop = None
    if is_ref(target):
        h, n, _ = resolve(st, target)
        r = n['el'].CurrentBoundingRectangle
        crop = (r.left, r.top, r.right, r.bottom)
    else:
        h = find_window(target)
    import win32ui
    from PIL import Image
    was_min = win32gui.IsIconic(h)
    if was_min:  # minimized windows have no pixels: restore without activating, then put it back
        win32gui.ShowWindow(h, win32con.SW_SHOWNOACTIVATE)
        time.sleep(0.4)
    try:
        l, t, r_, b = win32gui.GetWindowRect(h)
        w, hh = r_ - l, b - t
        hdc = win32gui.GetWindowDC(h)
        mfc = win32ui.CreateDCFromHandle(hdc)
        sdc = mfc.CreateCompatibleDC()
        bmp = win32ui.CreateBitmap()
        bmp.CreateCompatibleBitmap(mfc, w, hh)
        sdc.SelectObject(bmp)
        user32.PrintWindow(h, sdc.GetSafeHdc(), 2)  # PW_RENDERFULLCONTENT: works behind other windows
        info = bmp.GetInfo()
        img = Image.frombuffer('RGB', (info['bmWidth'], info['bmHeight']), bmp.GetBitmapBits(True), 'raw', 'BGRX', 0, 1)
        win32gui.DeleteObject(bmp.GetHandle()); sdc.DeleteDC(); mfc.DeleteDC(); win32gui.ReleaseDC(h, hdc)
        wd, md = user32.GetDpiForWindow(h), ctypes.c_uint()
        ctypes.windll.shcore.GetDpiForMonitor(user32.MonitorFromWindow(h, 2), 0, ctypes.byref(md), ctypes.byref(ctypes.c_uint()))
        if wd and md.value and wd != md.value:  # DPI-unaware app: PrintWindow gives its unscaled pixels top-left
            img = img.crop((0, 0, round(w * wd / md.value), round(hh * wd / md.value))).resize((w, hh), Image.LANCZOS)
    finally:
        if was_min:
            win32gui.ShowWindow(h, win32con.SW_MINIMIZE)
    if crop:
        img = img.crop((crop[0] - l, crop[1] - t, crop[2] - l, crop[3] - t))
        return h, img, crop[0] - l, crop[1] - t
    return h, img, 0, 0


def c_shot(st, a, f):
    if not a:
        raise Fail('shot needs a window or ref')
    import tempfile
    _, img, _, _ = grab(st, a[0])
    out = f.get('o') or os.path.join(tempfile.gettempdir(), f'win-shot-{int(time.time() * 1000)}.png')
    img.save(out)
    return out


OCR_PS = r'''param($p)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$as = [System.WindowsRuntimeSystemExtensions].GetMethods() | ? { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | select -First 1
function Await($op, $t) { $k = $as.MakeGenericMethod($t).Invoke($null, @($op)); $null = $k.Wait(-1); $k.Result }
$f = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
$s = Await ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$d = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])
$b = Await ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$e = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$r = Await ($e.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = [Text.Encoding]::UTF8
foreach ($l in $r.Lines) { $w = $l.Words | % { $_.BoundingRect }
  "{0} {1} {2} {3}`t{4}" -f [int]($w | % X | measure -Min).Minimum, [int]($w | % Y | measure -Min).Minimum, [int]($w | % { $_.X + $_.Width } | measure -Max).Maximum, [int]($w | % { $_.Y + $_.Height } | measure -Max).Maximum, $l.Text }
'''


def c_ocr(st, a, f):
    """Text on screen via the Windows OCR engine, for apps with no control tree. No image goes to the agent."""
    if not a:
        raise Fail('ocr needs a window or ref')
    import subprocess, tempfile
    from PIL import Image
    h, img, ox, oy = grab(st, a[0])
    k = 2  # upscale: small UI fonts OCR much better
    d = tempfile.mkdtemp(prefix='win-ocr-')
    png, ps = os.path.join(d, 'i.png'), os.path.join(d, 'ocr.ps1')
    img.resize((img.width * k, img.height * k), Image.LANCZOS).save(png)
    with open(ps, 'w', encoding='utf-8-sig') as fh:
        fh.write(OCR_PS)
    try:
        r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ps, png],
                           capture_output=True, timeout=60)
    finally:
        for x in (png, ps):
            try:
                os.remove(x)
            except OSError:
                pass
        os.rmdir(d)
    if r.returncode:
        raise Fail('Windows OCR failed: ' + clip(r.stderr.decode('utf-8', 'replace'), 300))
    out = []
    for line in r.stdout.decode('utf-8', 'replace').splitlines():
        m = re.match(r'([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+)\t(.*)', line)
        if m:
            x0, y0, x1, y1 = (float(v) / k for v in m.groups()[:4])
            out.append(f'"{clip(m.group(5), 120)}" @{int(ox + (x0 + x1) / 2)},{int(oy + (y0 + y1) / 2)}')
    return '\n'.join(out) + f'\n(@x,y = window px: win click {wid(h)} --at x,y)' if out else '(no text found)'


def c_do(st, a, f):
    import shlex
    out = []
    lines = [l.strip() for l in sys.stdin.read().splitlines() if l.strip() and not l.strip().startswith('#')]
    for i, line in enumerate(lines, 1):
        toks = shlex.split(line, posix=True)
        if toks and toks[0] == 'win':
            toks = toks[1:]
        cmd, pos, fl = parse(toks)
        if cmd not in CMDS or cmd in ('do', 'selftest'):
            out.append(f'> {line}\nerror line {i}: unknown or unsupported in do: {cmd}')
            raise Fail('\n'.join(out))
        try:
            out.append(f'> {line}\n' + CMDS[cmd](st, pos, fl))
        except Fail as e:
            out.append(f'> {line}\nerror line {i}: {e}')
            raise Fail('\n'.join(out))
    return '\n'.join(out)


def c_selftest(st, a, f):
    import selftest
    out, bad = selftest.run(st, CMDS, f)
    if bad:
        raise Fail(out)
    return out


HELP = f"""win <cmd> [args]   (docs: {os.path.join(os.path.dirname(os.path.abspath(__file__)), 'README.md')})
  list                       top-level windows: * = foreground, w<id> "title" exe
  tree <win> [-i] [--all] [--region ref] [--expand ref] [--max N] [--raw]   control outline with refs
  find <win> <text|type:text>                  e.g. win find notepad button:Save
  click <ref> [--right] [--real] [--double]    background Invoke/Toggle/Select/context menu; --real uses the mouse
  click <win> --at x,y [--right] [--real]      window px from shot/ocr: the control there, else a posted click
  type <ref> <text> [--clear] [--append] [--enter] [--real]   (sliders: a number)
  select <ref> <option>      key <win|ref> <Enter|ctrl+s|...> [--real]
  scroll <win|ref> [up|down|left|right|into] [--n N] [--small]
  text <win> [--max N]       wait <win> [text|gone:text] [--t s]
  launch <cmd>               close|focus|min|max|restore <win>
  shot <win|ref> [--o file]  ocr <win|ref>   do (commands on stdin)   selftest
<win> = w<id> from list, or part of the title, or exe name (notepad)."""

CMDS = {'list': c_list, 'tree': c_tree, 'find': c_find, 'click': c_click, 'type': c_type, 'select': c_select,
        'key': c_key, 'text': c_text, 'wait': c_wait, 'launch': c_launch, 'close': c_close, 'shot': c_shot,
        'scroll': c_scroll, 'ocr': c_ocr,
        'focus': c_state('focus'), 'min': c_state('min'), 'max': c_state('max'), 'restore': c_state('restore'),
        'do': c_do, 'selftest': c_selftest, 'help': lambda st, a, f: HELP}
def keep_focus(fn):
    """Some UIA providers focus the app while acting. Background actions hand focus straight back."""
    def run(st, a, f):
        fg = win32gui.GetForegroundWindow()
        SEL_WAIT[0] = float(f.get('t') or 3)
        HIT.clear()
        out = fn(st, a, f)
        if HIT:  # selector: say what was hit, so a wrong match shows
            out += ' -> ' + HIT[0]
        if f.get('real') or f.get('double') or not fg or win32gui.GetForegroundWindow() == fg:
            return out
        try:
            win32api.keybd_event(0x12, 0, 0, 0)
            win32gui.SetForegroundWindow(fg)
            win32api.keybd_event(0x12, 0, 2, 0)
        except Exception:
            pass
        return out + (' (app grabbed focus, handed back)' if win32gui.GetForegroundWindow() == fg else ' (app grabbed focus)')
    return run


for _c in ('click', 'type', 'select', 'key', 'scroll'):
    CMDS[_c] = keep_focus(CMDS[_c])
BOOL = {'real', 'double', 'right', 'clear', 'append', 'enter', 'raw', 'all', 'i', 'interactive', 'small'}


def parse(argv):
    pos, fl = [], {}
    i = 0
    while i < len(argv):
        x = argv[i]
        if x.startswith('--') and len(x) > 2:
            k = x[2:]
            if k in BOOL:
                fl[k] = True
            else:
                i += 1
                fl[k] = argv[i] if i < len(argv) else ''
        elif x == '-i':
            fl['i'] = True
        else:
            pos.append(x)
        i += 1
    cmd = pos.pop(0) if pos else 'help'
    return cmd, pos, fl


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    cmd, pos, fl = parse(sys.argv[1:])
    if cmd not in CMDS:
        print(f'error: unknown command {cmd}, run win help', file=sys.stderr)
        return 1
    st = load()
    try:
        out = CMDS[cmd](st, pos, fl)
        print(out)

        return 0
    except Fail as e:
        msg = str(e)
        if cmd == 'do' or cmd == 'selftest':
            print(msg)
        else:
            print('error: ' + msg, file=sys.stderr)
        return 1
    except comtypes.COMError as e:
        print(f'error: UI Automation call failed ({e.args[1] if len(e.args) > 1 else e}). The element may be gone: run win tree again', file=sys.stderr)
        return 1
    finally:
        save(st)


if __name__ == '__main__':
    sys.exit(main())
