"""Static alignment of the pages, files and updaters for the exact v3.3.0 workbook.

Offline, standard library only: no browser, network or profile activation.
A PASS here is not publication approval; validate.py remains the publication gate.
"""
import collections
import datetime
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import zipfile
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'docs/offline'))
import migrate_progress as m
from successor_gate import TARGET, TEST_KEYS, updater_pins

REL = ROOT/'docs/releases'
WORKBOOK = 'MCU_Expanded_Multiverse_Community_v3.3.0_262215DEC26_CST.xlsx'
WORKBOOK_SHA = 'd2ba6e5d111898d16086b595e32c8160e24a337f172048209dcbee2be379b11d'
WORKBOOK_SIZE = 1629492
OBSOLETE = ('5be4bac0ee9aa5bac317392a835fe91344e928e91a78029b82b4ace5caab39d0',
            'b234eb6804666defda4a593ba2a822a7c5ee99abc1fda19160c4e3b291c2db0f')
HISTORICAL = {
    'MCU_Expanded_Multiverse_Community_v3.0.0_252142NOV26_CST.xlsx': 'ba4d079841d40e34f59520f8ca43cd3b75344eafa31820b033cd8f9d3a4df8fe',
    'MCU_Expanded_Multiverse_Community_v3.1.0_301018NOV26_CST.xlsx': '187a7ccb869321a0d9581e6819f742e7485de06088c6d49ca925f84978f41758',
    'MCU_Expanded_Multiverse_Community_v3.2.0_181209DEC26_CST.xlsx': '8f315a4a89a7bfa914532643fb2a372d2eb4d3264c5c3786428d8111573918ad',
    'MCU_Community_v3.2.0_Distribution.zip': 'c267a53623f44895325437f5b0920f8f34876ccdb08a49e6e07ac4cf3df99dd4',
    'MCU_Community_v3.0.0_Distribution.zip': 'bcb59c7f8c892f84402f60491738383f2880c9153b4b45d7bb654a2539b09c2f',
    'MCU_Community_v3.1.0_Distribution.zip': '2cc956f506224411a5efd1ca6474b4a93a38fff21d2e89cbf25bdd9eeb238489'}
INVENTORY = {'main': 732, 'optional': 115, 'documentary': 147, 'future': 18}
SHEETS = {'main': 'Canon Release Checklist', 'optional': 'Optional & Excluded',
          'documentary': 'Documentaries & Extras', 'future': 'Future Releases'}
MEMBERS = {'LICENSING.md': 'LICENSING.md', WORKBOOK: 'docs/releases/'+WORKBOOK, 'RELEASE_NOTES.md': 'docs/releases/v3.3.0.md', 'SHA256SUMS.txt': 'docs/releases/v3.3.0_SHA256SUMS.txt',
           'SHA256SUMS.sig.json': 'docs/releases/v3.3.0_SHA256SUMS.sig.json',
           'UPGRADE.md': 'docs/offline/UPGRADE.md', 'migrate_progress.py': 'docs/offline/migrate_progress.py',
           'licenses/CC-BY-NC-SA-4.0.txt': 'docs/licenses/CC-BY-NC-SA-4.0.txt', 'licenses/MIT.txt': 'docs/licenses/MIT.txt'}
BLOB = 'https://github.com/MultiverseArchivist/expanded-mcu-multiverse/blob/main/'
LICENSES = {'CC-BY-NC-SA-4.0.txt': 'e66c269d4819aaab34b49ef5220c4ddab6756f21bb5180761a4eb8561f2b7bbd',
            'MIT.txt': '099f34e7aee4a9f865d6a8d316e3adc8a97a436cf7fa49fb6aab9f449ef243b0'}
ZIP = 'MCU_Community_v3.3.0_Distribution.zip'


PROFILE = json.loads((ROOT/'tools/validation/profile.json').read_text(encoding='utf-8'))


def activated():
    return PROFILE.get('activation') == 'APPROVED'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def local_links(text):
    return [t.split('#')[0] for t in re.findall(r'\]\((?!https?://|mailto:|#)([^)\s]+)\)', text)]


class Page(HTMLParser):
    """Records links with their own and inherited visibility and scripting state."""
    VOID = {'meta', 'link', 'input', 'br', 'img', 'hr'}

    def __init__(self, name):
        super().__init__(); self.stack = []; self.links = []; self.ids = []; self.text = []
        self.feed((ROOT/'docs'/name).read_text(encoding='utf-8'))
        self.words = ' '.join(' '.join(self.text).split())

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if 'id' in a: self.ids.append(a['id'])
        blocked = 'hidden' in a or tag == 'noscript' or bool(self.stack and self.stack[-1][1])
        if tag == 'a': self.links.append((a, blocked))
        if tag not in self.VOID: self.stack.append((tag, blocked))

    def handle_endtag(self, tag):
        while self.stack and self.stack.pop()[0] != tag: pass

    def handle_data(self, data): self.text.append(data)


class Identity(unittest.TestCase):
    def test_exact_published_workbook(self):
        data = (REL/WORKBOOK).read_bytes()
        self.assertEqual((len(data), sha(data)), (WORKBOOK_SIZE, WORKBOOK_SHA))
        self.assertEqual([p.name for p in REL.glob('*v3.3.0*.xlsx')], [WORKBOOK])

    def test_historical_assets_unchanged(self):
        for name, digest in HISTORICAL.items():
            with self.subTest(name=name): self.assertEqual(sha((REL/name).read_bytes()), digest)

    def test_no_obsolete_target_reference(self):
        for p in ROOT.rglob('*'):
            if not p.is_file() or p.relative_to(ROOT).parts[0] == '.git' or p == Path(__file__).resolve() or p.suffix in ('.xlsx', '.zip', '.pyc'): continue
            text = p.read_text(encoding='utf-8')
            for old in OBSOLETE: self.assertNotIn(old, text, p.name)
            self.assertNotIn('091658DEC26', text, p.name)

    def test_manifest(self):
        data = json.loads((REL/'latest.json').read_text(encoding='utf-8'))
        self.assertEqual((data['version'], data['file'], data['sha256'], data['inventory'], data['releaseNotes']),
                         ('3.3.0', WORKBOOK, WORKBOOK_SHA, INVENTORY, 'v3.3.0.md'))
        # Before approval: the workbook date. Approved: the publication date, never earlier than it.
        if activated(): self.assertGreaterEqual(datetime.date.fromisoformat(data['releaseDate']), datetime.date(2026, 12, 26))
        else: self.assertEqual(data['releaseDate'], '2026-12-26')
        self.assertEqual(data['distribution']['sha256'], sha((REL/data['distribution']['file']).read_bytes()))

    def test_repository_manifest(self):
        rows = [line.split('  ', 1) for line in (ROOT/'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines()]
        actual = {p.relative_to(ROOT).as_posix(): sha(p.read_bytes()) for p in ROOT.rglob('*')
                  if p.is_file() and p != ROOT/'SHA256SUMS.txt' and '__pycache__' not in p.parts and p.relative_to(ROOT).parts[0] != '.git'}
        self.assertEqual(len(rows), len(actual)); self.assertEqual({n: d for d, n in rows}, actual)


class Distribution(unittest.TestCase):
    def test_membership_and_parity(self):
        with zipfile.ZipFile(REL/ZIP) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(sorted(z.namelist()), sorted([*MEMBERS, 'README.md']))
            for member, source in MEMBERS.items():
                with self.subTest(member=member): self.assertEqual(z.read(member), (ROOT/source).read_bytes())
            sums = {n: d for d, n in (line.split('  ', 1) for line in z.read('SHA256SUMS.txt').decode().splitlines())}
            self.assertEqual(sums, {n: sha(z.read(n)) for n in z.namelist() if not n.startswith('SHA256SUMS')})
            for member in ('LICENSING.md', 'README.md', 'RELEASE_NOTES.md', 'UPGRADE.md'):
                for target in local_links(z.read(member).decode()):
                    with self.subTest(member=member, target=target): self.assertIn(target, z.namelist())


class Licensing(unittest.TestCase):
    """Local links must work beside the document; repository URLs must name real files."""
    def test_links_resolve_in_repository_and_distribution(self):
        text = (ROOT/'LICENSING.md').read_text(encoding='utf-8')
        self.assertEqual(set(local_links(text)), {'licenses/'+n for n in LICENSES})
        with zipfile.ZipFile(REL/ZIP) as z:
            self.assertEqual(z.read('LICENSING.md').decode(), text)
            for target in local_links(text):
                with self.subTest(target=target):
                    self.assertEqual(sha((ROOT/target).read_bytes()), LICENSES[Path(target).name])
                    self.assertEqual(sha(z.read(target)), LICENSES[Path(target).name])
            self.assertFalse([n for n in z.namelist() if n.startswith('docs/') or 'jszip' in n.lower() or n.endswith(('.js', '.html'))])

    def test_repository_urls_and_scope(self):
        text = (ROOT/'LICENSING.md').read_text(encoding='utf-8')
        urls = [u.removeprefix(BLOB) for u in re.findall(r'\]\((https?://[^)]+)\)', text) if u.startswith(BLOB)]
        self.assertEqual(urls, ['docs/vendor/JSZip-LICENSE.markdown', 'docs/vendor/THIRD_PARTY_NOTICES.md'])
        for path in urls: self.assertTrue((ROOT/path).is_file(), path)
        for phrase in ('Community Edition XLSX', 'project documentation', 'website source', 'browser migration source',
                       'Bundled JSZip 3.10.1', 'pako MIT and Zlib', '## Attribution', '## Third-party material'): self.assertIn(phrase, text)

    def test_license_copies_match(self):
        self.assertEqual(sorted(p.name for p in (ROOT/'licenses').iterdir()), sorted(LICENSES))
        for name, digest in LICENSES.items():
            for folder in ('licenses', 'docs/licenses'):
                with self.subTest(folder=folder, name=name): self.assertEqual(sha((ROOT/folder/name).read_bytes()), digest)

    def test_repository_document_links(self):
        for p in ROOT.rglob('*.md'):
            for target in local_links(p.read_text(encoding='utf-8')):
                with self.subTest(document=p.name, target=target): self.assertTrue((p.parent/target).is_file())


class WorkbookFacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with m.Workbook(REL/WORKBOOK) as w:
            assert not w.duplicates and not w.missing
            cls.rows = {pid: (e.sheet, m.normal(e.asset_role)) for pid, e in w.index.items()}

    def test_inventory_and_documented_counts(self):
        counts = collections.Counter(s for s, _ in self.rows.values())
        self.assertEqual({k: counts[s] for k, s in SHEETS.items()}, INVENTORY)
        released = [(s, r) for s, r in self.rows.values() if s != SHEETS['future']]
        actionable = [r for _, r in released if r not in m.HISTORICAL_ROLES]
        self.assertEqual((len(self.rows), len(released), len(actionable)), (1012, 994, 986))
        for page in ('index.html', 'changelog.html'):
            words = Page(page).words
            for number in ('732', '115', '147', '18', '986'): self.assertRegex(words, r'\b'+number+r'\b', page)
        notes = (REL/'v3.3.0.md').read_text(encoding='utf-8')
        self.assertIn('1,012 permanent records, with 986 actionable', notes); self.assertIn(WORKBOOK_SHA, notes)

    def test_no_published_id_lost(self):
        for name in HISTORICAL:
            if name.endswith('.xlsx'):
                with m.Workbook(REL/name) as w: self.assertLessEqual(set(w.index), set(self.rows), name)


class OfficialTarget(unittest.TestCase):
    """Both updaters contain the official workbook identity and refuse anything else."""
    def test_built_in_identity_matches_release(self):
        data = json.loads((REL/'latest.json').read_text(encoding='utf-8')); pins = updater_pins(ROOT); browser, offline = pins['browser'], pins['offline']
        self.assertEqual(browser, {'file': data['file'], 'size': (REL/data['file']).stat().st_size, 'sha256': data['sha256']})
        self.assertEqual((offline, m.OFFICIAL_TARGET_VERSION, browser), ((data['file'], data['sha256']), data['version'], TARGET))
        self.assertFalse(activated() and pins['key'] in TEST_KEYS, 'throwaway test key in an approved release')
        self.assertIn('Community Edition v'+data['version'], (ROOT/'docs/assets/update.js').read_text(encoding='utf-8'))
        self.assertIn('Community Edition v'+data['version'], Page('update.html').words)

    def test_offline_updater_checksum_is_published(self):
        digest = sha((ROOT/'docs/offline/migrate_progress.py').read_bytes())
        self.assertIn(digest, Page('update.html').words)
        self.assertIn('`'+digest+'`', (REL/'v3.3.0.md').read_text(encoding='utf-8'))

    def test_offline_updater_refuses_altered_target(self):
        source = REL/next(n for n in HISTORICAL if 'v3.1.0' in n and n.endswith('.xlsx'))
        with tempfile.TemporaryDirectory() as d:
            kit = official_kit(Path(d)/'kit'); altered = Path(d)/'altered.xlsx'; altered.write_bytes((REL/WORKBOOK).read_bytes())
            # Still a valid workbook: only a harmless archive comment is added.
            with zipfile.ZipFile(altered, 'a') as z: z.comment = b'altered'
            def run(name, target, folder=kit):
                out, report = Path(d)/(name+'.xlsx'), Path(d)/(name+'.json')
                p = subprocess.run([sys.executable, '-B', str(folder/'migrate_progress.py'), str(source), str(target),
                                    '--output', str(out), '--report', str(report)], capture_output=True, text=True, timeout=180)
                return p.returncode, out.exists(), json.loads(report.read_text(encoding='utf-8'))
            code, wrote, report = run('refused', altered)
            self.assertEqual((code, wrote, report['error_context']), (2, False, 'new'))
            self.assertIn('not the official blank Community Edition v3.3.0', report['error'])
            self.assertEqual(run('official', REL/WORKBOOK)[:2], (0, True))
            # The updater on its own, without the signed list from the ZIP beside it.
            code, wrote, report = run('alone', REL/WORKBOOK, ROOT/'docs/offline')
            self.assertEqual((code, wrote), (2, False)); self.assertIn('signed release list', report['error'])
            for file in ('SHA256SUMS.txt', 'SHA256SUMS.sig.json'):
                bad = official_kit(Path(d)/file); data = bytearray((bad/file).read_bytes()); data[-20] ^= 1; (bad/file).write_bytes(data)
                code, wrote, report = run('bad '+file, REL/WORKBOOK, bad)
                self.assertEqual((code, wrote), (2, False)); self.assertIn('signature is not valid', report['error'])

    def test_no_way_to_turn_the_check_off(self):
        text = (ROOT/'docs/offline/migrate_progress.py').read_text(encoding='utf-8')
        self.assertNotIn('unofficial', text); self.assertNotIn('environ', text)
        self.assertEqual(sorted(set(re.findall(r"add_argument\('([^']+)'", text))), ['--old-baseline', '--output', '--report', 'new', 'old'])
        self.assertEqual((text.count('check_official(args.new)'), text.count('check_signature(Path(__file__).resolve().parent)')), (1, 1))
        for p in (ROOT/'docs').rglob('*'):
            if p.suffix in ('.py', '.js', '.html', '.md'): self.assertNotIn('test_only_target', p.read_text(encoding='utf-8'), p.name)
        with zipfile.ZipFile(REL/ZIP) as z:
            self.assertEqual([n for n in z.namelist() if n.endswith('.py')], ['migrate_progress.py'])


def official_kit(folder):
    """The release ZIP, extracted as its guide says."""
    with zipfile.ZipFile(REL/ZIP) as z: z.extractall(folder)
    return folder


class Interruption(unittest.TestCase):
    """INT320-D02: stopping at any point leaves originals intact and nothing that looks finished."""
    def command(self, d):
        source = REL/next(n for n in HISTORICAL if 'v3.1.0' in n and n.endswith('.xlsx'))
        return [str(source), str(REL/WORKBOOK), '--output', str(Path(d)/'out.xlsx'), '--report', str(Path(d)/'out.json')]

    def stop_at(self, d, point):
        # Ends the process without any cleanup, as a power cut would, just before the named step.
        code = ("import os, sys; sys.path.insert(0, sys.argv.pop(1)); import migrate_progress as m\n"
                "real, calls = getattr(m, %r), []\n"
                "def stop(*a):\n calls.append(1)\n if len(calls) == %d: os._exit(9)\n return real(*a)\n"
                "setattr(m, %r, stop); sys.exit(m.main())") % (point[0], point[1], point[0])
        return subprocess.run([sys.executable, '-B', '-c', code, str(official_kit(Path(d)/'kit')), *self.command(d)], capture_output=True, timeout=180).returncode

    def test_forced_stop_before_every_step(self):
        with tempfile.TemporaryDirectory() as d:
            for point in (('staging_file', 1), ('check_official', 1), ('check_signature', 1), ('migrate', 1), ('staging_file', 2), ('publish', 1), ('publish', 2)):
                with self.subTest(point=point):
                    self.assertEqual(self.stop_at(d, point), 9)
                    names = {p.name for p in Path(d).iterdir() if p.suffix != '.partial' and p.name != 'kit'}
                    # Only the last step remains after the report has its name.
                    self.assertEqual(names, {'out.json'} if point == ('publish', 2) else set())
            (Path(d)/'out.json').unlink()
            p = subprocess.run([sys.executable, '-B', str(official_kit(Path(d)/'kit')/'migrate_progress.py'), *self.command(d)], capture_output=True, timeout=180)
            self.assertEqual(p.returncode, 0); self.assertTrue((Path(d)/'out.xlsx').is_file())

    def test_existing_file_is_never_replaced(self):
        with tempfile.TemporaryDirectory() as d:
            partial = m.staging_file(Path(d)); partial.write_bytes(b'new'); taken = Path(d)/'taken.xlsx'; taken.write_bytes(b'kept')
            for link in (m.os.link, unittest.mock.Mock(side_effect=OSError('no hard links here'))):
                with self.subTest(link=link), unittest.mock.patch.object(m.os, 'link', link):
                    with self.assertRaises(FileExistsError): m.publish(partial, taken)
                    self.assertEqual((taken.read_bytes(), partial.read_bytes()), (b'kept', b'new'))
                    m.publish(partial, Path(d)/'free.xlsx'); self.assertEqual((Path(d)/'free.xlsx').read_bytes(), b'new')
                    (Path(d)/'free.xlsx').unlink(); partial.write_bytes(b'new')

    @unittest.skipIf(sys.platform == 'win32', 'Windows uses the folder access list')
    def test_unfinished_file_is_private(self):
        with tempfile.TemporaryDirectory() as d: self.assertEqual(m.staging_file(Path(d)).stat().st_mode & 0o777, 0o600)


class ManualRoute(unittest.TestCase):
    def test_downloads_are_plain_links(self):
        for page, files in (('index.html', (WORKBOOK, ZIP)), ('update.html', (WORKBOOK, ZIP))):
            links = Page(page).links
            for file in files:
                found = [(a, blocked) for a, blocked in links if a.get('href') == 'releases/'+file+'?sha256='+sha((REL/file).read_bytes())]
                self.assertTrue(found, page+' '+file)
                for a, blocked in found:
                    self.assertFalse(blocked, 'Manual link hidden or conditional'); self.assertNotIn('data-release-file', a)
                    self.assertNotIn('id', a)

    def test_package_link_and_checksum_match_file(self):
        name = ZIP; digest = sha((REL/name).read_bytes())
        self.assertEqual(digest, json.loads((REL/'latest.json').read_text(encoding='utf-8'))['distribution']['sha256'])
        for page in ('index.html', 'changelog.html'):
            found = [blocked for a, blocked in Page(page).links if a.get('href') == 'releases/'+name+'?sha256='+digest]
            self.assertTrue(found and not any(found), page)
        words, key = Page('index.html').words, updater_pins(ROOT)['key']
        self.assertIn(digest, words); self.assertIn(key, words); self.assertIn(key, (REL/'v3.3.0.md').read_text(encoding='utf-8')); self.assertIn(key, (ROOT/'SECURITY.md').read_text(encoding='utf-8'))
        for page in ROOT.glob('docs/*.html'):
            text = page.read_text(encoding='utf-8')
            for marker in ('data-release-file', 'data-release-loading', 'data-release-error', 'data-release-ready'):
                self.assertNotIn(marker, text, page.name)

    def test_web_app_link(self):
        self.assertEqual([blocked for a, blocked in Page('index.html').links if a.get('href') == 'https://thearchivistsatlas.com/'], [False])

    def test_verification_instructions(self):
        page = Page('getting-started.html')
        self.assertIn('verify-download', page.ids)
        for text in (WORKBOOK, WORKBOOK_SHA, '1,629,492', 'Get-FileHash', 'no migration is needed'): self.assertIn(text, page.words)
        for name in ('index.html', 'update.html'):
            self.assertIn('getting-started.html#verify-download', [a.get('href') for a, _ in Page(name).links])

    def test_profile_state(self):
        # Consistency only. Approval is the strict gate's job, with its external manifest pin.
        self.assertFalse((REL/'latest.signed.json').exists() or (ROOT/'docs/assets/release-verifier.js').exists())
        self.assertIn(PROFILE['activation'], ('PROPOSED', 'APPROVED'))
        self.assertEqual((PROFILE['profile_version'], PROFILE['approved_release'], PROFILE['alignment_target']), (2, '3.3.0', TARGET))
        self.assertEqual(PROFILE['release_key'], updater_pins(ROOT)['key'])

    def test_unique_ids(self):
        for page in ROOT.glob('docs/*.html'):
            ids = Page(page.name).ids; self.assertEqual(len(ids), len(set(ids)), page.name)


if __name__ == '__main__': unittest.main(verbosity=2)
