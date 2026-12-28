"""切り替えが隠していた 3 つの抜けの検査 (2026-12-28)。

- 同じ AI が続けて使えないときに知らせる
- Codex 以外が実装したときも、検証の失敗を直させる
- Gemini のレビューに検証の結果を渡す
"""
import json, unittest

from test_agent_dispatch_fallback import DispatchFixture, MOCK
from test_agent_dispatch_gemini import GITLEAKS

NOTIFY = '''#!/usr/bin/python3
import json, os, pathlib, sys
with (pathlib.Path(os.environ['MOCK_STATE'])/'notify').open('a') as f: f.write(json.dumps(sys.argv[1:])+'\\n')
'''
# agy の代わり。--bind は実装 (書き込みあり)、--ro-bind の /work はレビュー
BWRAP = r'''#!/usr/bin/python3
import json, os, pathlib, sys
args=sys.argv[1:]; state=pathlib.Path(os.environ['MOCK_STATE']); scenario=os.environ['MOCK_SCENARIO']
prompt=args[args.index('-p')+1]; model=args[args.index('--model')+1]
if '--bind' in args:
 work=pathlib.Path(args[args.index('--bind')+1]); fix=(work/'.agent-verify.md').exists()
 with (state/'agy_impl').open('a') as f: f.write(json.dumps([model,prompt,(work/'.agent-verify.md').read_text() if fix else ''])+'\n')
 if scenario=='implg_redo_quota' and fix: print(json.dumps({'status':'ERROR','error':'RESOURCE_EXHAUSTED'})); sys.exit(3)
 if scenario=='implg_fix' and fix: (work/'fixed.txt').write_text('ok\n')
 (work/'feature.txt').write_text('implemented by gemini\n')
 (work/'.agent-impl-report.md').write_text('## 実装の報告\n- 検証: 未実施\n'); print(json.dumps({'status':'SUCCESS','response':'done'})); sys.exit(0)
snap=pathlib.Path(next(args[i+1] for i,a in enumerate(args) if a=='--ro-bind' and args[i+2]=='/work')); rep=snap/'.agent-verify.md'
(state/'review_seen.json').write_text(json.dumps([prompt, rep.read_text() if rep.exists() else None]))
print(json.dumps({'status':'SUCCESS','response':'## レビュー\n判定: 要修正'}))
'''


def swap(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


class BlindSpotTest(DispatchFixture):
    def setUp(self):
        super().setUp()
        label = "label='agent:review' if scenario.startswith('review')"
        mock = swap(MOCK, label, "label='agent:impl-claude' if scenario.startswith('implc') else 'agent:impl-gemini' if scenario.startswith('implg') else 'agent:review' if scenario.startswith('review')")
        mock = swap(mock, "'body':'## 仕様\\nImplement the issue.'", "'body':'## 仕様\\n```verify\\ntest -f fixed.txt\\n```\\n'")
        # レビュー (差分のパッチを渡される呼び出し) は通し、直させる回だけ fixed.txt を作るか、上限に当てる
        mock = swap(mock, " if scenario=='spec_fable' and model=='fable':",
            " if scenario.startswith('impl') and review:\n"
            "  pathlib.Path('.agent-review.md').write_text('## レビュー\\n判定: 問題なし\\n'); print(json.dumps({'type':'result','is_error':False,'result':'ok'})); sys.exit(0)\n"
            " if scenario.startswith('implc') and '前回の実装は' in args[args.index('-p')+1]:\n"
            "  if scenario=='implc_redo_quota': pathlib.Path('half.txt').write_text('half\\n'); print(json.dumps({'type':'result','is_error':True,'result':\"You've hit your 5-hour limit\"})); sys.exit(1)\n"
            "  if scenario=='implc_fix': pathlib.Path('fixed.txt').write_text('ok\\n')\n"
            " if scenario=='spec_fable' and model=='fable':")
        for name in ('gh', 'tea', 'claude', 'codex'):
            (self.bin / name).write_text(mock)
        for name, body in (('agent-notify', NOTIFY), ('bwrap', BWRAP), ('gitleaks', GITLEAKS)):
            p = self.bin / name; p.write_text(body); p.chmod(0o755)
        agy = self.home / '.local/bin/agy'; agy.parent.mkdir(parents=True); agy.write_text('#!/bin/sh\nexit 99\n'); agy.chmod(0o755)
        token = self.home / '.gemini/antigravity-cli/antigravity-oauth-token'; token.parent.mkdir(parents=True)
        token.write_text(json.dumps({'token': {'access_token': 'ya29.this-is-the-access-token-value'}}))
        # 検証は本物の helper でなく、同じ約束 (引数 3 つ、失敗は 1) の代わりで動かす。本物は bwrap を使い、ここでは bwrap を差し替えている
        h = self.home / 'bin' / 'agent-dispatch-verify'; h.parent.mkdir()
        h.write_text('#!/bin/sh\ncd "$1" || exit 9\nif [ -f fixed.txt ]; then echo VERIFY-OK > "$3"; else echo VERIFY-NG-OUTPUT > "$3"; exit 1; fi\n'); h.chmod(0o755)
        self.dstate = self.state / 'agent-dispatch'; self.dstate.mkdir(exist_ok=True)

    def ok(self, scenario):
        r = self.run_dispatch(scenario); self.assertEqual(r.returncode, 0, r.stderr); return r
    def lines(self, name):
        p = self.state / name; return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    def down_notes(self): return [n for n in self.lines('notify') if '続けて使えません' in n[0]]
    def impl_claude(self): return [a for a in self.claude_args() if not any('.agent-diff.patch' in x for x in a)]
    def claude_args(self): return self.lines('claude_args.jsonl')

    # --- 同じ切り替えが続いたら知らせる
    def test_third_unavailable_job_notifies_once_a_day(self):
        for _ in range(2): self.ok('review_weekly_quota')
        self.assertEqual(self.down_notes(), [])
        self.ok('review_weekly_quota')
        (title, body, _url), = self.down_notes()
        self.assertIn('claude が 3 件続けて', title); self.assertIn('weekly limit', body)
        self.ok('review_weekly_quota'); self.assertEqual(len(self.down_notes()), 1)
        (self.dstate / 'down-claude.notified').write_text('2000-01-01\n')
        self.ok('review_weekly_quota'); self.assertIn('claude が 5 件続けて', self.down_notes()[1][0])
        self.assertFalse((self.dstate / 'down-codex').exists())

    def test_one_success_resets_the_streak(self):
        for _ in range(2): self.ok('review_weekly_quota')
        self.ok('review_success'); self.ok('review_weekly_quota')
        self.assertEqual(self.down_notes(), []); self.assertEqual(len((self.dstate / 'down-claude').read_text().splitlines()), 1)

    def test_all_models_of_one_job_count_as_one(self):
        self.ok('impl_fallback')  # Codex の 4 モデルがすべて上限
        self.assertEqual(len((self.dstate / 'down-codex').read_text().splitlines()), 1)

    # --- Codex 以外にも直させる
    def test_claude_fixes_failed_verification(self):
        self.ok('implc_fix'); calls = self.impl_claude()
        self.assertEqual(len(calls), 2); self.assertIn('検証: 成功 (再実装 1 回)', self.comments())
        p = calls[1][calls[1].index('-p') + 1]
        self.assertIn('VERIFY-NG-OUTPUT', p); self.assertIn('検証を通すために検査を弱めない', p)
        # 直させる回も、道具の制限とモデルは 1 回目と同じ
        for a in ('--restricted', '--strict-mcp-config', 'dontAsk'): self.assertIn(a, calls[1])
        for opt in ('--tools', '--model', '--max-budget-usd'): self.assertEqual(*[c[c.index(opt) + 1] for c in calls])

    def test_claude_gives_up_after_two_retries(self):
        self.ok('implc_never'); self.assertEqual(len(self.impl_claude()), 3); self.assertIn('検証: 失敗 (再実装 2 回でも解消せず', self.comments())

    def test_retry_that_hits_a_limit_is_reported_and_not_handed_over(self):
        self.ok('implc_redo_quota'); self.assertEqual(len(self.impl_claude()), 2)
        self.assertIn('再実装 1 回目が途中で止まった', self.comments()); self.assertNotIn('codex primary', self.calls())  # レビューは Codex (readonly) が行う

        # 途中の変更も push されるので、検証は止まった後の内容で行う
        self.assertIn('検証の経緯 (2 回実行)', json.loads((self.state / 'pr_create.json').read_text())['body'])

    def test_no_retry_when_the_time_limit_is_near(self):
        self.script.write_text(self.script.read_text().replace('REDO_UNTIL:-1500', 'REDO_UNTIL:-0'))
        self.ok('implc_fix'); self.assertEqual(len(self.impl_claude()), 1); self.assertIn('時間の上限が近いので打ち切った', self.comments())
        self.assertTrue((self.state / 'pr_create.json').exists())

    def test_gemini_fixes_failed_verification(self):
        self.ok('implg_fix'); calls = self.lines('agy_impl')
        self.assertEqual(len(calls), 2); self.assertEqual(calls[0][0], calls[1][0]); self.assertEqual(calls[0][2], '')
        self.assertIn('VERIFY-NG-OUTPUT', calls[1][2]); self.assertNotIn('VERIFY-NG-OUTPUT', calls[1][1])  # 出力は検査を通るファイルで渡す
        self.assertIn('検証: 成功 (再実装 1 回)', self.comments())
        self.assertNotIn('.agent-verify.md', self.git('ls-tree', '-r', '--name-only', 'feat/issue-1', cwd=self.origin))
        self.assertIn('fixed.txt', self.git('ls-tree', '-r', '--name-only', 'feat/issue-1', cwd=self.origin))

    def test_gemini_retry_that_hits_a_limit_keeps_the_pr(self):
        self.ok('implg_redo_quota'); self.assertIn('再実装 1 回目が途中で止まった', self.comments()); self.assertTrue((self.state / 'pr_create.json').exists())

    # --- Gemini のレビューに検証の結果を渡す
    def test_gemini_review_after_impl_sees_verification_result(self):
        (self.dstate / 'gemini-spec-review').touch()
        self.ok('implc_never'); prompt, report = json.loads((self.state / 'review_seen.json').read_text())
        self.assertIn('検証: 失敗 (再実装 2 回', report); self.assertIn('VERIFY-NG-OUTPUT', report); self.assertIn('.agent-verify.md', prompt)

    def test_secret_in_verify_output_drops_the_output_not_the_review(self):
        (self.dstate / 'gemini-spec-review').touch()
        g = self.bin / 'gitleaks'; g.write_text(swap(GITLEAKS, "'gemini_leak_diff':['.agent-diff.patch']", "'implc_never':['.agent-verify.md']"))
        self.ok('implc_never'); _, report = json.loads((self.state / 'review_seen.json').read_text())
        self.assertIn('検証: 失敗 (再実装 2 回', report); self.assertNotIn('VERIFY-NG-OUTPUT', report); self.assertIn('レビュー: gemini', self.comments())

    def test_gemini_review_by_label_has_no_report(self):
        (self.dstate / 'gemini-spec-review').touch()
        self.ok('review_success'); prompt, report = json.loads((self.state / 'review_seen.json').read_text())
        self.assertIsNone(report); self.assertNotIn('.agent-verify.md', prompt)


if __name__ == '__main__': unittest.main()
