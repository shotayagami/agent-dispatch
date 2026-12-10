import json, pathlib, sys, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_agent_dispatch_fallback import DispatchFixture, MOCK
from test_agent_dispatch_gemini import GITLEAKS

# agent:impl-claude と agent:impl-gemini: 最初に使う AI をラベルで選び、利用できなければ agent:impl と同じ順に切り替える
IMPL_BWRAP = r'''#!/usr/bin/python3
import json, os, pathlib, sys
args=sys.argv[1:]; state=pathlib.Path(os.environ['MOCK_STATE']); scenario=os.environ['MOCK_SCENARIO']
model=args[args.index('--model')+1]
with (state/'agy_models').open('a') as f: f.write(model+'\n')
if scenario=='implg_quota':
 print(json.dumps({'status':'ERROR','error':'RESOURCE_EXHAUSTED'})); sys.exit(3)
work=pathlib.Path(args[args.index('--bind')+1])
(work/'feature.txt').write_text('implemented by gemini\n')
(work/'.agent-impl-report.md').write_text('## 実装の報告\n- 変更したファイル: feature.txt\n- 検証: 未実施\n- 次の担当: claude\n')
print(json.dumps({'status':'SUCCESS','response':'done'}))
'''

class ImplChoiceTest(DispatchFixture):
 def setUp(self):
  super().setUp()
  old="label='agent:review' if scenario.startswith('review')"; assert MOCK.count(old)==1
  tea=MOCK.replace(old,"label='agent:impl-claude' if scenario.startswith('implc') else 'agent:impl-gemini' if scenario.startswith('implg') else 'agent:review' if scenario.startswith('review')")
  cl=" if scenario=='spec_fable' and model=='fable':"; assert MOCK.count(cl)==1
  claude=MOCK.replace(cl,
   " if review and scenario in ('implc_quota','implg_ok','implg_quota'):\n"
   "  pathlib.Path('.agent-review.md').write_text('## レビュー\\n判定: 問題なし\\n'); print(json.dumps({'type':'result','is_error':False,'result':'ok'})); sys.exit(0)\n"
   " if scenario=='implc_quota':\n"
   "  print(json.dumps({'type':'result','is_error':True,'result':\"You've hit your limit\"})); sys.exit(1)\n"+cl)
  for name, body in (('tea', tea), ('claude', claude), ('bwrap', IMPL_BWRAP), ('gitleaks', GITLEAKS)):
   p=self.bin/name; p.write_text(body); p.chmod(0o755)
  agy=self.home/'.local/bin/agy'; agy.parent.mkdir(parents=True); agy.write_text('#!/bin/sh\nexit 99\n'); agy.chmod(0o755)
  token=self.home/'.gemini/antigravity-cli/antigravity-oauth-token'; token.parent.mkdir(parents=True); token.write_text(json.dumps({'token':{'access_token':'ya29.this-is-the-access-token-value','token_type':'Bearer'}}))
 def impl_codex_models(self): return [a[a.index('-m')+1] for a in (self.codex_args() if (self.state/'codex_args.jsonl').exists() else []) if '--ignore-user-config' not in a]
 def claude_models(self): return [a[a.index('--model')+1] for a in self.claude_args() if not any('.agent-diff.patch' in x for x in a)]
 def agy_models(self): return (self.state/'agy_models').read_text().splitlines()

 def test_impl_claude_starts_with_sonnet(self):
  r=self.run_dispatch('implc_ok'); self.assertEqual(r.returncode,0,r.stderr)
  self.assertEqual(self.claude_models(),['claude-sonnet-5-5']); self.assertEqual(self.impl_codex_models(),[])
  c=self.comments(); self.assertIn('着手: claude (impl)',c); self.assertIn('完了: claude (impl)',c)
  self.assertTrue((self.state/'pr_create.json').exists())

 def test_impl_claude_ignores_codex_only(self):
  (self.state/'agent-dispatch').mkdir(exist_ok=True); (self.state/'agent-dispatch/impl-codex-only').touch()
  r=self.run_dispatch('implc_ok'); self.assertEqual(r.returncode,0,r.stderr)
  self.assertEqual(self.claude_models(),['claude-sonnet-5-5'])

 def test_impl_claude_falls_back_to_codex_after_opus_and_fable(self):
  r=self.run_dispatch('implc_quota'); self.assertEqual(r.returncode,0,r.stderr)
  self.assertEqual(self.claude_models(),['claude-sonnet-5-5','claude-opus-5-5','fable'])
  self.assertEqual(self.impl_codex_models(),['gpt-6-luna'])
  self.assertIn('完了: codex (impl)',self.comments())

 def test_impl_gemini_starts_with_neon_medium(self):
  r=self.run_dispatch('implg_ok'); self.assertEqual(r.returncode,0,r.stderr)
  self.assertEqual(self.agy_models(),['gemini-4-neon-medium']); self.assertEqual(self.impl_codex_models(),[])
  c=self.comments(); self.assertIn('着手: gemini (impl)',c); self.assertIn('完了: gemini (impl)',c)
  self.assertIn('feature.txt',json.loads((self.state/'pr_create.json').read_text())['body'])

 def test_impl_gemini_steps_up_then_falls_back_to_codex(self):
  r=self.run_dispatch('implg_quota'); self.assertEqual(r.returncode,0,r.stderr)
  self.assertEqual(self.agy_models(),['gemini-4-neon-medium','gemini-4-neon-high','gemini-4-carbon-high','gemini-4-hydrogen-high'])
  self.assertEqual(self.impl_codex_models(),['gpt-6-luna'])
  self.assertIn('完了: codex (impl)',self.comments())

if __name__=='__main__': unittest.main()
