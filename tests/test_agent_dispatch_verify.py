import os, pathlib, subprocess, tempfile, unittest

HELPER = os.environ.get('VERIFY_TEST_SOURCE', str(pathlib.Path(__file__).resolve().parents[1] / 'bin' / 'agent-dispatch-verify'))
F = '```'

class VerifyTest(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.r = pathlib.Path(self.t.name)
        self.wt = self.r / 'wt'; self.wt.mkdir(); self.out = self.r / 'out.md'
    def tearDown(self): self.t.cleanup()
    def run_helper(self, issue):
        (self.r / 'issue.md').write_text(issue)
        p = subprocess.run(['python3', HELPER, str(self.wt), str(self.r / 'issue.md'), str(self.out)], capture_output=True, text=True)
        return p.returncode, self.out.read_text() if self.out.exists() else ''

    def test_pass(self):
        rc, rep = self.run_helper(f'## 仕様\n{F}verify\ntrue\n# comment\necho hi\n{F}\n'); self.assertEqual(rc, 0); self.assertIn('2 件中 2 件成功', rep)
    def test_block_indented_inside_list_item(self):
        rc, rep = self.run_helper(f'- 検証方法:\n  - 説明\n  {F}verify\n  echo hi\n  {F}\n'); self.assertEqual(rc, 0); self.assertIn('1 件中 1 件成功', rep)
    def test_fail_reports_tail(self):
        rc, rep = self.run_helper(f'{F}verify\necho boom >&2; exit 7\n{F}\n'); self.assertEqual(rc, 1); self.assertIn('終了コード 7', rep); self.assertIn('boom', rep)
    def test_only_missing_commands_is_environment_problem(self):
        rc, rep = self.run_helper(f'{F}verify\nno-such-command-for-test\ntrue\n{F}\n'); self.assertEqual(rc, 4); self.assertIn('終了コード 127', rep)
    def test_missing_and_real_failure_is_failure(self):
        rc, _ = self.run_helper(f'{F}verify\nno-such-command-for-test\nexit 7\n{F}\n'); self.assertEqual(rc, 1)
    def test_no_block_is_not_a_pass(self):
        rc, rep = self.run_helper('検証方法: pytest を実行\n'); self.assertEqual(rc, 3)
    def test_last_block_wins(self):
        rc, _ = self.run_helper(f'{F}verify\nfalse\n{F}\n\n{F}verify\ntrue\n{F}\n'); self.assertEqual(rc, 0)
    def test_runs_in_worktree_and_writes_there(self):
        rc, _ = self.run_helper(f'{F}verify\ntouch made-here\n{F}\n'); self.assertEqual(rc, 0); self.assertTrue((self.wt / 'made-here').exists())
    def test_no_network_and_no_home(self):
        home = pathlib.Path.home()
        rc, rep = self.run_helper(f'{F}verify\ntest ! -e {home}/.env\n(exec 3<>/dev/tcp/1.1.1.1/53) 2>/dev/null && exit 9 || true\n{F}\n')
        self.assertEqual(rc, 0, rep)
    def test_sandbox_sees_the_same_cpus_and_memory_as_the_host(self):
        # LXC では LXCFS の /proc を重ねないと、ホスト全体の CPU とメモリが見える
        probe = 'echo $(grep -c ^processor /proc/cpuinfo) $(grep ^MemTotal /proc/meminfo)'
        host = subprocess.run(['bash', '-c', probe], capture_output=True, text=True).stdout.strip()
        rc, rep = self.run_helper(f'{F}verify\ntest "$({probe})" = "{host}"\n{F}\n')
        self.assertEqual(rc, 0, rep)
    def test_timeout_is_failure(self):
        import importlib.machinery, importlib.util
        spec = importlib.util.spec_from_loader('v', importlib.machinery.SourceFileLoader('v', HELPER)); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        m.TIMEOUT = 1; (self.r / 'issue.md').write_text(f'{F}verify\nsleep 5\n{F}\n')
        self.assertEqual(m.main(str(self.wt), str(self.r / 'issue.md'), str(self.out)), 1)


def load():
    import importlib.machinery, importlib.util
    spec = importlib.util.spec_from_loader('v', importlib.machinery.SourceFileLoader('v', HELPER)); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m

GOOD = {'resolved': 'https://registry.npmjs.org/a/-/a-1.0.0.tgz', 'integrity': 'sha512-x'}

class PrepareTest(unittest.TestCase):
    def setUp(self):
        self.m = load(); self.t = tempfile.TemporaryDirectory(); self.r = pathlib.Path(self.t.name)
        self.wt = self.r / 'wt'; self.wt.mkdir()
    def tearDown(self): self.t.cleanup()
    def lock(self, **pkgs):
        import json
        return json.dumps({'lockfileVersion': 3, 'packages': {'': {}, **pkgs}})
    def test_lockfile_accepts_registry_tarballs_and_relative_links(self):
        self.m.check_lockfile(self.lock(**{'node_modules/a': GOOD, 'node_modules/w': {'link': True, 'resolved': 'packages/w'},
                                           'node_modules/a/node_modules/b': {'inBundle': True}}))
    def test_lockfile_rejects_other_sources(self):
        for bad in ({'resolved': 'git+ssh://git@example.test/x.git#abc', 'integrity': 'sha512-x'},
                    {'resolved': 'https://evil.example.test/a-1.0.0.tgz', 'integrity': 'sha512-x'},
                    {'resolved': 'https://registry.npmjs.org/a/-/a-1.0.0.tgz', 'integrity': 'sha1-x'},
                    {'resolved': 'https://registry.npmjs.org/a/-/a-1.0.0.tgz'},
                    {'resolved': 'file:../outside'}, {'link': True, 'resolved': '../../outside'}, {'link': True, 'resolved': '/abs'}):
            with self.subTest(bad=bad), self.assertRaises(self.m.PrepError):
                self.m.check_lockfile(self.lock(**{'node_modules/a': bad}))
        with self.assertRaises(self.m.PrepError):
            self.m.check_lockfile('{"lockfileVersion": 1, "dependencies": {}}')
    def test_requirements_keep_pins_and_follow_r_inside(self):
        (self.wt / 'base.txt').write_text('# 本番の依存\nDjango>=5.0,<6  # web 用\nrequests[socks]==2.32.3\npywin32==306 ; sys_platform == "win32"\n')
        (self.wt / 'dev.txt').write_text('-r base.txt\n\nruff==0.15.16\n')
        self.assertEqual(self.m.read_requirements(str(self.wt), 'dev.txt'),
                         ['Django>=5.0,<6', 'requests[socks]==2.32.3', 'pywin32==306 ; sys_platform == "win32"', 'ruff==0.15.16'])
    def test_requirements_reject_sources_and_options(self):
        (self.r / 'outside.txt').write_text('x==1\n')
        for bad in ('--index-url https://evil.example.test/simple', '-i https://evil.example.test/simple', '--extra-index-url https://x',
                    'pkg @ https://evil.example.test/pkg.whl', 'git+https://example.test/x.git', '-e .', './local', '-r ../outside.txt',
                    '--trusted-host x', 'https://example.test/x.whl'):
            with self.subTest(bad=bad), self.assertRaises(self.m.PrepError):
                (self.wt / 'req.txt').write_text(f'ok==1\n{bad}\n'); self.m.read_requirements(str(self.wt), 'req.txt')
    def test_fetch_sandbox_has_no_home_and_cannot_write_outside(self):
        home = pathlib.Path.home(); d = self.r / 'store'; d.mkdir()
        self.m.fetch([str(d)], str(d), ['bash', '-c', f'test ! -e {home}/.netrc && test ! -e {self.wt} && touch ok && (touch {self.r}/escape || true)'])
        self.assertTrue((d / 'ok').exists()); self.assertFalse((self.r / 'escape').exists())
        with self.assertRaises(self.m.PrepError): self.m.fetch([str(d)], str(d), ['false'])
    def git_worktree(self, origin):
        subprocess.run(['git', 'init', '-q', str(self.wt)], check=True); subprocess.run(['git', '-C', str(self.wt), 'remote', 'add', 'origin', origin], check=True)
    def run_main(self, home):
        (self.r / 'issue.md').write_text(f'{F}verify\ntrue\n{F}\n')
        p = subprocess.run(['python3', HELPER, str(self.wt), str(self.r / 'issue.md'), str(self.r / 'out.md')], capture_output=True, text=True, env={**os.environ, 'HOME': str(home)})
        return p.returncode, (self.r / 'out.md').read_text()
    def test_bad_lockfile_stops_before_the_commands_with_code_5(self):
        self.git_worktree('https://forge.example.test/gitea/proj.git')
        (self.wt / 'package.json').write_text('{"name": "p"}'); (self.wt / 'package-lock.json').write_text(self.lock(**{'node_modules/a': {'resolved': 'git+ssh://x', 'integrity': 'sha512-x'}}))
        rc, rep = self.run_main(self.r / 'home'); self.assertEqual(rc, 5, rep); self.assertIn('検証コマンドは実行していません', rep); self.assertIn('git+ssh://x', rep)
    def test_npmrc_in_the_worktree_stops_with_code_5(self):
        self.git_worktree('https://forge.example.test/gitea/proj.git')
        (self.wt / 'package.json').write_text('{"name": "p"}'); (self.wt / 'package-lock.json').write_text(self.lock()); (self.wt / '.npmrc').write_text('registry=https://evil.example.test/\n')
        rc, rep = self.run_main(self.r / 'home'); self.assertEqual(rc, 5, rep); self.assertIn('.npmrc', rep)
    def test_workspaces_copy_member_package_files_and_bind_their_node_modules(self):
        (self.wt / 'package.json').write_text('{"workspaces": ["apps/*"]}')
        (self.wt / 'package-lock.json').write_text(self.lock(**{'apps/web': {'name': '@x/web'}, 'node_modules/@x/web': {'link': True, 'resolved': 'apps/web'},
                                                                'node_modules/a': GOOD}))
        (self.wt / 'apps/web').mkdir(parents=True); (self.wt / 'apps/web/package.json').write_text('{"name": "@x/web", "bin": {"web-cli": "bin/cli.js"}}')
        def fake_fetch(rw, cwd, argv, env=()):  # npm ci の代わりに、直下と workspace の node_modules を作る
            self.assertIn('"bin"', (pathlib.Path(cwd) / 'apps/web/package.json').read_text())
            self.assertTrue((pathlib.Path(cwd) / 'apps/web/bin/cli.js').exists())  # bin のリンクを作らせる置き場
            for flag in ('--ignore-scripts', '--allow-git=none', '--allow-remote=none', '--allow-file=none'): self.assertIn(flag, argv)
            (pathlib.Path(cwd) / 'node_modules').mkdir(); (pathlib.Path(cwd) / 'apps/web/node_modules').mkdir()
        self.m.fetch = fake_fetch; self.m.MIN_FREE = 0; notes = self.m.Notes(); (self.r / 'store').mkdir()
        binds, _ = self.m.prepare_npm(str(self.wt), '.', str(self.r / 'store'), notes)
        targets = binds[2::3]
        self.assertEqual(targets, [str(self.wt / 'node_modules'), str(self.wt / 'apps/web/node_modules')])
        self.assertEqual(sorted(notes.created), sorted(targets))
    def test_workspace_entries_must_stay_inside_and_have_no_source(self):
        self.assertEqual(self.m.check_lockfile(self.lock(**{'apps/web': {}, 'node_modules/a': GOOD})), ['apps/web'])
        for bad in ({'../outside': {}}, {'/abs': {}}, {'apps/web': {'resolved': 'https://evil.example.test/x.tgz'}}):
            with self.subTest(bad=bad), self.assertRaises(self.m.PrepError):
                self.m.check_lockfile(self.lock(**bad))
    def test_npm_dirs_takes_root_and_named_subdirs_only(self):
        for d in ('.', 'web', 'other', 'web/node_modules/x'):
            (self.wt / d).mkdir(parents=True, exist_ok=True); (self.wt / d / 'package.json').write_text('{}'); (self.wt / d / 'package-lock.json').write_text('{}')
        self.assertEqual(sorted(self.m.npm_dirs(str(self.wt), ['cd web && npm test'])), ['.', 'web'])
    def test_npm_dirs_includes_lockfiles_under_a_named_dir(self):
        for d in ('frontend', 'frontend/tools/lint', 'deploy/studio'):
            (self.wt / d).mkdir(parents=True, exist_ok=True); (self.wt / d / 'package.json').write_text('{}'); (self.wt / d / 'package-lock.json').write_text('{}')
        self.assertEqual(sorted(self.m.npm_dirs(str(self.wt), ['cd frontend && npm run lint'])), ['frontend', 'frontend/tools/lint'])
        # 上の階層の名前が一部だけ出ても拾わない (deploy/studio は --deploy に釣られない)
        self.assertEqual(self.m.npm_dirs(str(self.wt), ['cd server && python manage.py check --deploy']), [])
    def test_symlinked_or_huge_package_files_are_refused(self):
        secret = self.r / 'secret.json'; secret.write_text('{"token": "S3CRET"}')
        (self.wt / 'package.json').symlink_to(secret); (self.wt / 'package-lock.json').write_text(self.lock())
        with self.assertRaises(self.m.PrepError): self.m.prepare_npm(str(self.wt), '.', str(self.r / 'store'), self.m.Notes())
        (self.wt / 'package.json').unlink(); (self.wt / 'package.json').symlink_to('/dev/zero')
        with self.assertRaises(self.m.PrepError): self.m.prepare_npm(str(self.wt), '.', str(self.r / 'store'), self.m.Notes())
        self.assertFalse((self.r / 'store').exists())
    def test_malformed_lockfiles_raise_prep_error(self):
        for bad in ('[]', '{"lockfileVersion": "3", "packages": {}}', '{"lockfileVersion": 3, "packages": {"x": 1}}',
                    '{"lockfileVersion": 3, "packages": {"node_modules/a": {"resolved": 1}}}'):
            with self.subTest(bad=bad), self.assertRaises(self.m.PrepError): self.m.check_lockfile(bad)
    def test_bundled_entry_with_a_source_is_checked(self):
        with self.assertRaises(self.m.PrepError):
            self.m.check_lockfile(self.lock(**{'node_modules/x': {'inBundle': True, 'resolved': 'http://127.0.0.1:1/x.tgz'}}))
    def test_requirements_reject_hidden_line_breaks_and_bytes(self):
        for sep in ('\x0c', '\x0b', '\x1c', '\x85', ' '):
            with self.subTest(sep=repr(sep)), self.assertRaises(self.m.PrepError):
                (self.wt / 'req.txt').write_text(f'mkr==1.0 ; python_version > "0"{sep}--index-url http://127.0.0.1:1/simple\n'); self.m.read_requirements(str(self.wt), 'req.txt')
        (self.wt / 'req.txt').write_bytes(b'\xff\xfeok==1\n')
        with self.assertRaises(self.m.PrepError): self.m.read_requirements(str(self.wt), 'req.txt')
    def test_npmrc_allows_only_listed_keys(self):
        rc = self.wt / '.npmrc'; rc.write_text('# note\nlegacy-peer-deps=true\n')
        self.assertEqual(self.m.npmrc_flags(str(rc)), ['--legacy-peer-deps=true'])
        for bad in ('registry=https://evil.example.test/', '//r.example.test/:_authToken=x', 'legacy-peer-deps=maybe', 'git=/bin/sh'):
            with self.subTest(bad=bad), self.assertRaises(self.m.PrepError):
                rc.write_text(bad + '\n'); self.m.npmrc_flags(str(rc))
    def test_malformed_package_json_returns_code_5_not_1(self):
        self.git_worktree('https://forge.example.test/gitea/proj.git')
        (self.wt / 'package.json').write_text('1'); (self.wt / 'package-lock.json').write_text(self.lock())
        rc, rep = self.run_main(self.r / 'home'); self.assertEqual(rc, 5, rep)
    def test_node_modules_mountpoint_is_removed_and_zero_dependency_sets_bind(self):
        self.git_worktree('https://forge.example.test/gitea/proj.git')
        (self.wt / 'package.json').write_text('{"name": "p"}'); (self.wt / 'package-lock.json').write_text(self.lock())
        home = self.r / 'home'
        m = self.m; m.MIN_FREE = 0
        m.fetch = lambda rw, cwd, argv, env=(): None  # 取得はしない。依存 0 件の一式を作る経路だけを通す
        os.environ['HOME'], old = str(home), os.environ.get('HOME')
        try:
            (self.r / 'issue.md').write_text(f'{F}verify\ntest -d node_modules\n{F}\n')
            self.assertEqual(m.main(str(self.wt), str(self.r / 'issue.md'), str(self.r / 'out.md')), 0, (self.r / 'out.md').read_text())
            self.assertEqual(m.main(str(self.wt), str(self.r / 'issue.md'), str(self.r / 'out.md')), 0, (self.r / 'out.md').read_text())
        finally:
            os.environ['HOME'] = old
        self.assertFalse((self.wt / 'node_modules').exists())
    def run_with_setup(self, setup, block):
        self.m.prepare = lambda wt, cmds, notes: setup
        (self.r / 'issue.md').write_text(f'{F}verify\n{block}\n{F}\n')
        return self.m.main(str(self.wt), str(self.r / 'issue.md'), str(self.r / 'out.md')), (self.r / 'out.md').read_text()
    def test_startup_step_and_env_reach_each_command(self):
        rc, rep = self.run_with_setup(([], '', [('DATABASE_URL', 'postgres://x@//tmp/pg/x')], 'touch /tmp/started\n'),
                                      'test -e /tmp/started && test "$DATABASE_URL" = postgres://x@//tmp/pg/x\nrm /tmp/started')
        self.assertEqual(rc, 0, rep)
    def test_database_that_cannot_start_is_an_environment_problem(self):
        rc, rep = self.run_with_setup(([], '', [], f'echo "{self.m.PG_START_MESSAGE}"; exit {self.m.PG_START_FAILED}\n'), 'true')
        self.assertEqual(rc, 4, rep)
    def test_exit_125_from_the_command_itself_is_a_failure(self):
        rc, rep = self.run_with_setup(([], '', [], ''), "echo x | xargs sh -c 'kill -9 $$'")
        self.assertEqual(rc, 1, rep)
    def fake_postgres(self, keep_old, fresh_old=True):
        home = self.r / 'home'; fake = self.r / 'fakebin'; fake.mkdir()
        (fake / 'apt-cache').write_text('#!/bin/sh\necho "Version: 2"\n'); (fake / 'apt-get').write_text('#!/bin/sh\nexit 100\n')
        for f in fake.iterdir(): f.chmod(0o755)
        root = home / '.cache/agent-verify/.postgresql'
        if keep_old:
            old = root / 'pg-1'
            for f in ('root/usr/lib/postgresql/17/bin/initdb', 'root/usr/lib/x86_64-linux-gnu/libpq.so.5', '.complete'):
                (old / f).parent.mkdir(parents=True, exist_ok=True); (old / f).touch()
        env = {**os.environ, 'HOME': str(home), 'PATH': f'{fake}:{os.environ["PATH"]}'}
        old_env = dict(os.environ); os.environ.update(env)
        try:
            self.m.PG_REPOS = {'app': 'DATABASE_URL'}
            notes = self.m.Notes(); return self.m.prepare_postgres('app', notes), notes, root
        finally:
            os.environ.clear(); os.environ.update(old_env)
    def test_postgres_falls_back_to_the_kept_version_when_download_fails(self):
        self.m.MIN_FREE = 0
        (extra, env, pre), notes, root = self.fake_postgres(True)
        self.assertEqual(extra[1], str(root / 'pg-1')); self.assertIn('保管済みの 1 を使いました', ''.join(notes))
        self.assertEqual(env, [('DATABASE_URL', 'postgres://app@//tmp/pg/app')]); self.assertIn('initdb', pre)
        self.assertEqual(sorted(p.name for p in root.glob('pg-*')), ['pg-1'])
    def test_postgres_download_failure_without_a_kept_version_raises(self):
        self.m.MIN_FREE = 0
        with self.assertRaises(self.m.PrepError): self.fake_postgres(False)
    def test_only_listed_packages_may_build_from_source(self):
        (self.wt / 'req.txt').write_text('py-ubjson==0.16.1\nDjango==5.2\n')
        calls = []; self.m.fetch = lambda rw, cwd, argv, env=(): calls.append(argv); self.m.MIN_FREE = 0
        self.m.PYTHON_SDIST = {'app': ('py-ubjson',)}
        for repo, want in (('app', ['--no-binary=py-ubjson']), ('other', [])):
            with self.subTest(repo=repo):
                calls.clear(); store = self.r / 'store' / repo; store.mkdir(parents=True)
                self.m.prepare_python(str(self.wt), 'req.txt', str(store), self.m.Notes())
                pip = calls[-1]; self.assertIn('--only-binary=:all:', pip); self.assertEqual([a for a in pip if a.startswith('--no-binary')], want)
    def test_prune_removes_only_stale_store_entries(self):
        s = self.r / 'store'; old, new, other = s / ('npm-' + 'a' * 64), s / ('py-' + 'b' * 64), s / 'keep'
        for d in (old, new, other): d.mkdir(parents=True); (d / '.complete').touch()
        os.utime(old / '.complete', (0, 0)); self.m.prune(str(s))
        self.assertFalse(old.exists()); self.assertTrue(new.exists()); self.assertTrue(other.exists())
    def test_prune_removes_stale_pub_entries_with_overlay_workdirs(self):
        s = self.r / 'store'; old = s / ('pub-' + 'c' * 64); w = old / 'sdk-work' / 'work'
        w.mkdir(parents=True); (old / '.complete').touch(); os.utime(old / '.complete', (0, 0)); w.chmod(0)
        self.m.prune(str(s)); self.assertFalse(old.exists())

PUBSPEC = 'name: app\ndependencies:\n  flutter:\n    sdk: flutter\n  dio: ^5.7.0\n  any_pkg:\ndev_dependencies:\n  lints: {version: ^5.0.0}\n'
def publock(**pkgs):
    import json  # JSON は YAML としても読める
    return json.dumps({'packages': {'flutter': {'source': 'sdk', 'description': 'flutter'},
                                    'dio': {'source': 'hosted', 'description': {'name': 'dio', 'url': 'https://pub.dev', 'sha256': 'a' * 64}}, **pkgs}})

class FlutterPrepareTest(unittest.TestCase):
    def setUp(self):
        self.m = load(); self.t = tempfile.TemporaryDirectory(); self.r = pathlib.Path(self.t.name)
        self.wt = self.r / 'wt'; (self.wt / 'mobile').mkdir(parents=True); self.m.MIN_FREE = 0
    def tearDown(self): self.t.cleanup()
    def test_pubspec_accepts_pub_dev_and_flutter_sdk_only(self):
        self.m.check_pubspec(PUBSPEC.encode(), 'p')
        for bad in ('  x:\n    git: https://e.test/x.git\n', '  x:\n    path: ../x\n', '  x:\n    hosted: https://e.test\n    version: ^1.0.0\n',
                    '  x:\n    sdk: dart\n'):
            with self.subTest(bad=bad), self.assertRaises(self.m.PrepError):
                self.m.check_pubspec((PUBSPEC + 'dependency_overrides:\n' + bad).encode(), 'p')
        for bad in (PUBSPEC + 'workspace:\n  - a\n', PUBSPEC + 'resolution: workspace\n', '- a\n', 'a: [\n'):
            with self.subTest(bad=bad), self.assertRaises(self.m.PrepError):
                self.m.check_pubspec(bad.encode(), 'p')
    def test_publock_accepts_pub_dev_with_sha256_and_flutter_sdk_only(self):
        self.m.check_publock(publock().encode(), 'l')
        for bad in ({'source': 'git', 'description': {'url': 'https://e.test/x.git'}},
                    {'source': 'hosted', 'description': {'url': 'https://e.test', 'sha256': 'a' * 64}},
                    {'source': 'hosted', 'description': {'url': 'https://pub.dev'}},
                    {'source': 'path', 'description': {'path': '..'}}, {'source': 'sdk', 'description': 'dart'}, 'x'):
            with self.subTest(bad=bad), self.assertRaises(self.m.PrepError):
                self.m.check_publock(publock(x=bad).encode(), 'l')
    def test_large_pub_yaml_is_refused_before_parsing(self):
        with self.assertRaises(self.m.PrepError): self.m.check_publock(b'packages: [' + b'a,' * (1 << 20) + b'a]', 'l')
    def test_pub_dir_with_a_quote_in_its_name_keeps_the_startup_step_parseable(self):
        d = self.wt / 'a"b'; d.mkdir(); (d / 'pubspec.yaml').write_text(PUBSPEC)
        def fake_fetch(rw, cwd, argv, env=(), extra=(), path_prefix=''):
            (pathlib.Path(cwd) / 'pubspec.lock').write_text(publock()); (pathlib.Path(cwd) / '.dart_tool').mkdir()
            (pathlib.Path(cwd) / '.dart_tool/package_config.json').write_text('{}')
        self.m.fetch = fake_fetch; (self.r / 'store').mkdir()
        _, _, pre = self.m.prepare_flutter(str(self.wt), 'a"b', str(self.r / 'store'), self.m.Notes(), '/opt/flutter')
        self.assertEqual(subprocess.run(['bash', '-n', '-c', pre + 'true']).returncode, 0)
    def test_pub_dirs_use_the_npm_rule(self):
        for d in ('mobile', 'other'): (self.wt / d).mkdir(exist_ok=True); (self.wt / d / 'pubspec.yaml').write_text(PUBSPEC)
        self.assertEqual(self.m.npm_dirs(str(self.wt), ['cd mobile && flutter test'], ('pubspec.yaml',)), ['mobile'])
    def prepare(self, result_lock):
        (self.wt / 'mobile/pubspec.yaml').write_text(PUBSPEC)
        calls = []
        def fake_fetch(rw, cwd, argv, env=(), extra=(), path_prefix=''):  # pub get の代わりに、lockfile と .dart_tool を作る
            calls.append((cwd, argv, dict(env), list(extra), path_prefix))
            self.assertIn(sorted(os.listdir(cwd)), (['pubspec.yaml'], ['pubspec.lock', 'pubspec.yaml']))  # 作業ツリーからは pubspec.yaml と lockfile だけを写す
            (pathlib.Path(cwd) / 'pubspec.lock').write_text(result_lock); (pathlib.Path(cwd) / '.dart_tool').mkdir()
            (pathlib.Path(cwd) / '.dart_tool/package_config.json').write_text('{}')
            w = pathlib.Path(extra[-2]) / 'work'; w.mkdir(); w.chmod(0)  # overlayfs が残す作業ディレクトリ
        self.m.fetch = fake_fetch; store = self.r / 'store'; store.mkdir(exist_ok=True)
        return calls, self.m.prepare_flutter(str(self.wt), 'mobile', str(store), self.m.Notes(), '/opt/flutter')
    def test_prepare_flutter_fetches_without_the_worktree_and_overlays_the_sdk(self):
        calls, (binds, env, pre) = self.prepare(publock())
        cwd, argv, fenv, extra, prefix = calls[0]
        self.assertEqual(argv, ['flutter', 'pub', 'get']); self.assertEqual(prefix, '/opt/flutter/bin:')
        self.assertEqual(extra[:3], ['--overlay-src', '/opt/flutter', '--overlay']); self.assertEqual(extra[-1], '/opt/flutter')
        d = pathlib.Path(cwd).parent
        self.assertFalse((d / 'sdk-work').exists()); self.assertTrue((d / '.complete').exists())
        self.assertEqual(binds, ['--overlay-src', '/opt/flutter', '--overlay-src', str(d / 'sdk'), '--tmp-overlay', '/opt/flutter', '--ro-bind', str(d), str(d)])
        self.assertEqual(dict(env)['PUB_CACHE'], fenv['PUB_CACHE']); self.assertEqual(fenv['PUB_CACHE'], str(d / 'pub-cache'))
        # 各コマンドの前に lockfile と .dart_tool を作業ツリーへ写す
        subprocess.run(['bash', '-c', pre], check=True)
        self.assertTrue((self.wt / 'mobile/pubspec.lock').exists()); self.assertTrue((self.wt / 'mobile/.dart_tool/package_config.json').exists())
    def test_prepare_flutter_rejects_a_resolution_from_another_source(self):
        with self.assertRaises(self.m.PrepError):
            self.prepare(publock(x={'source': 'git', 'description': {'url': 'https://e.test/x.git'}}))
    def test_committed_pubspec_lock_is_checked_and_enforced(self):
        (self.wt / 'mobile/pubspec.lock').write_text(publock(x={'source': 'path', 'description': {'path': '..'}}))
        with self.assertRaises(self.m.PrepError): self.prepare(publock())
        (self.wt / 'mobile/pubspec.lock').write_text(publock())
        lock = self.wt / 'mobile/pubspec.lock'; os.utime(lock, (0, 0))
        calls, (_, _, pre) = self.prepare(publock() + '\n'); self.assertEqual(calls[0][1], ['flutter', 'pub', 'get', '--enforce-lockfile'])
        # コミットされた lockfile は中身を変えず、時刻だけ pubspec.yaml より新しくする
        subprocess.run(['bash', '-c', pre], check=True)
        self.assertEqual(lock.read_text(), publock()); self.assertGreater(lock.stat().st_mtime, (self.wt / 'mobile/pubspec.yaml').stat().st_mtime - 1)

if __name__ == '__main__': unittest.main()
