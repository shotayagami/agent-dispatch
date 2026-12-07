import json, os, pathlib, subprocess, tempfile, unittest

SOURCE = pathlib.Path(os.environ.get('AGENT_DISPATCH_TEST_SOURCE', pathlib.Path(__file__).resolve().parents[1] / 'bin' / 'agent-dispatch')).read_text()
MOCK = r'''#!/usr/bin/python3
import json, os, pathlib, sys
name=pathlib.Path(sys.argv[0]).name
args=sys.argv[1:]
scenario=os.environ['MOCK_SCENARIO']
state=pathlib.Path(os.environ['MOCK_STATE'])
with (state/'calls').open('a') as f: f.write(name+' '+('readonly' if '--ignore-user-config' in args else 'primary')+'\n')
if name=='gh':
 print('[]'); sys.exit(0)
if name=='agent-notify': sys.exit(0)
if name=='tea':
 if 'comment' in args:
  with (state/'comments').open('a') as f: f.write(args[-1]+'\n\x1e\n')
  sys.exit(0)
 if 'edit' in args: sys.exit(0)
 url=next((a for a in args if a.startswith('/repos/') or a=='/user'),'')
 label='agent:review' if scenario.startswith('review') else ('agent:spec' if scenario.startswith('spec') else 'agent:impl')
 if url.startswith('/repos/issues/search'):
  match=('labels='+label) in url
  print(json.dumps([{'repository':{'full_name':'gitea/proj'},'number':1,'title':'Test task','labels':[{'name':label}]}] if match else [])); sys.exit(0)
 if url=='/user': print('{"login":"tester"}'); sys.exit(0)
 if url.endswith('/issues/1/comments'):
  claim={'user':{'login':'tester'},'body':'着手: codex / ブランチ feat/issue-1 / worktree w','created_at':'t'}
  closed={'claim_closed':{'user':{'login':'tester'},'body':'完了: codex (impl)。PR: x','created_at':'t'},
          'claim_reviewed':{'user':{'login':'tester'},'body':'## レビュー\n判定: 問題なし\n\n---\nレビュー: claude (対象コミット abc。これより後の push は見ていません)。','created_at':'t'}}
  print(json.dumps([claim,closed[scenario]] if scenario in closed else [claim] if scenario=='claim_open' else [])); sys.exit(0)
 if url.endswith('/issues/1'): print(json.dumps({'state':'open','labels':[{'name':label}],'user':{'login':'tester'},'title':'Test task','body':'## 仕様\nImplement the issue.'})); sys.exit(0)
 if url.endswith('/pulls/1'): print('{"user":{"login":"tester"},"base":{"ref":"main"}}'); sys.exit(0)
 if url.endswith('/pulls'): (state/'pr_create.json').write_text(sys.stdin.read()); print('{"number":45}'); sys.exit(0)
 sys.exit(2)
if name=='claude':
 with (state/'claude_args.jsonl').open('a') as f: f.write(json.dumps(args)+'\n')
 with (state/'claude_env').open('a') as f: f.write(os.environ.get('CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD','')+' '+os.getcwd()+'\n')
 if '--append-system-prompt-file' in args: (state/'claude_user_instructions').write_text(pathlib.Path(args[args.index('--append-system-prompt-file')+1]).read_text())
 model=args[args.index('--model')+1] if '--model' in args else ''
 review=any('.agent-diff.patch' in a for a in args)
 if scenario=='spec_fable' and model=='fable':
  pathlib.Path('.agent-spec-comment.md').write_text('## 仕様\n- 決定: テスト\n')
  print('{"type":"result","is_error":false,"result":"done"}'); sys.exit(0)
 if scenario=='impl_claude_chain' and model!='fable':
  print(json.dumps({'type':'result','is_error':True,'result':"You've hit your limit"})); sys.exit(1)
 if review and scenario in ('impl_fallback','impl_claude_chain'):
  pathlib.Path('.agent-review.md').write_text('## レビュー\n判定: 問題なし\n')
  print('{"type":"result","is_error":false,"result":"done"}'); sys.exit(0)
 if scenario.startswith('spec') or scenario.startswith('review') or scenario=='impl_primary':
  if scenario=='spec_primary':
   pathlib.Path('.agent-spec-comment.md').write_text('## 仕様\n- 決定: テスト\n')
   print('{"type":"result","is_error":false,"result":"done"}'); sys.exit(0)
  if scenario=='spec_decision':
   pathlib.Path('.agent-spec-comment.md').write_text('## 仕様\n- 決定: テスト\n- 次の担当: 人\n\n## 判断待ち\n- 操作: 選ぶ\n')
   print('{"type":"result","is_error":false,"result":"done"}'); sys.exit(0)
  if scenario=='spec_denied':
   print(json.dumps({'type':'result','is_error':True,'result':'approval rejected'})); sys.exit(1)
  if scenario=='spec_partial': pathlib.Path('.agent-spec-comment.md').write_text('partial\n')
  if scenario=='spec_dirty': pathlib.Path('partial.txt').write_text('changed\n')
  if scenario=='review_success':
   pathlib.Path('.agent-review.md').write_text('## レビュー\n判定: 問題なし\n')
   print('{"type":"result","is_error":false,"result":"done"}'); sys.exit(0)
  if scenario=='review_partial': pathlib.Path('.agent-review.md').write_text('partial\n')
  if scenario=='review_zero_quota':
   print(json.dumps({'type':'result','is_error':False,'result':"You've hit your limit"})); sys.exit(0)
  if scenario=='review_5h_zero_quota':
   print(json.dumps({'type':'result','is_error':False,'result':"You've hit your 5-hour limit · resets 6:10pm (Asia/Tokyo)"})); sys.exit(0)
  if scenario=='review_api_error_quota':
   print(json.dumps({'type':'result','is_error':True,'api_error':'usage_limit_reached','api_error_type':'rate_limit_error','result':'a wording this script has never seen'})); sys.exit(1)
  if scenario=='review_weekly_quota':
   print(json.dumps({'type':'result','subtype':'success','is_error':True,'result':"You've hit your weekly limit · resets 8am (Asia/Tokyo)"})); sys.exit(1)
  print(json.dumps({'type':'result','is_error':True,'result':"You've hit your limit"})); sys.exit(1)
 pathlib.Path('feature.txt').write_text('implemented by claude\n')
 pathlib.Path('.agent-impl-report.md').write_text('## 実装の報告\n- 検証: 未実行\n')
 print('{"type":"result","is_error":false,"result":"done"}'); sys.exit(0)
if name=='codex':
 readonly='--ignore-user-config' in args
 with (state/'codex_args.jsonl').open('a') as f: f.write(json.dumps(args)+'\n')
 if readonly and scenario in ('spec_first_unavailable','spec_both_fail') and '-m' in args and args[args.index('-m')+1]=='gpt-6.1-terra':
  print(json.dumps({'type':'turn.failed','error':{'message':'usage_limit_reached'}})); sys.exit(1)
 if readonly and scenario=='spec_second_denied' and '-m' in args:
  msg='usage_limit_reached' if args[args.index('-m')+1]=='gpt-6.1-terra' else 'approval rejected'
  print(json.dumps({'type':'turn.failed','error':{'message':msg}})); sys.exit(1)
 if readonly and scenario=='spec_denied':
  print(json.dumps({'type':'turn.failed','error':{'message':'approval rejected'}})); sys.exit(1)
 if readonly and scenario=='spec_partial':
  pathlib.Path('.agent-spec-comment.md').write_text('partial\n'); print(json.dumps({'type':'turn.failed','error':{'message':'usage_limit_reached'}})); sys.exit(1)
 if readonly and scenario=='spec_dirty':
  pathlib.Path('partial.txt').write_text('changed\n'); print(json.dumps({'type':'turn.failed','error':{'message':'usage_limit_reached'}})); sys.exit(1)
 if readonly and scenario=='spec_both_fail':
  print(json.dumps({'type':'turn.failed','error':{'message':'usage_limit_reached'}})); sys.exit(1)
 if not readonly and scenario in ('impl_fallback','impl_claude_chain','impl_dirty','impl_ignored','impl_denied','impl_timeout','impl_unknown'):
  if scenario=='impl_dirty': pathlib.Path('partial.txt').write_text('keep me\n')
  if scenario=='impl_ignored':
   pathlib.Path('scratch').mkdir(exist_ok=True); pathlib.Path('scratch/output').write_text('keep me\n')
  message={'impl_denied':'approval rejected','impl_unknown':'unexpected failure'}.get(scenario,'usage_limit_reached')
  print(json.dumps({'type':'turn.failed','error':{'message':message}})); sys.exit(124 if scenario=='impl_timeout' else 1)
 if not readonly and scenario in ('impl_codex_chain','impl_codex_chain_fail') and (scenario=='impl_codex_chain_fail' or args[args.index('-m')+1]!='gpt-6.2-astra'):
  print(json.dumps({'type':'turn.failed','error':{'message':'usage_limit_reached'}})); sys.exit(1)
 if readonly and scenario in ('impl_fallback','impl_claude_chain'):
  print(json.dumps({'type':'turn.failed','error':{'message':'usage_limit_reached'}})); sys.exit(1)
 if '-o' in args:
  out=pathlib.Path(args[args.index('-o')+1])
  out.write_text('## レビュー\n判定: 問題なし\n' if scenario.startswith('review') else '## 仕様\n- 決定: テスト\n')
 if not readonly and scenario=='impl_decision':
  pathlib.Path('.yomiyasu/runs').mkdir(parents=True); pathlib.Path('.yomiyasu/.gitignore').write_text('*\n')
  pathlib.Path('.agent-impl-report.md').write_text('## 判断待ち\n- 操作: 仕様を決める\n')
  print('{"type":"turn.completed"}'); sys.exit(0)
 if not readonly:
  pathlib.Path('feature.txt').write_text('implemented by codex\n')
  pathlib.Path('.agent-impl-report.md').write_text('## 実装の報告\n- 検証: 完了\n')
 print('{"type":"turn.completed"}'); sys.exit(0)
'''

class DispatchFixture(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.root=pathlib.Path(self.tmp.name); self.home=self.root/'home'; self.home.mkdir(); self.bin=self.root/'mockbin'; self.bin.mkdir(); self.state=self.root/'state'; self.state.mkdir()
  for name in ('gh','tea','agent-notify','claude','codex'):
   p=self.bin/name; p.write_text(MOCK); p.chmod(0o755)
  agents=self.home/'.claude/agents'; agents.mkdir(parents=True)
  for name in ('spec','impl'): (agents/(name+'.md')).write_text('---\nname: test\n---\nrole\n')
  self.origin=self.root/'forge'/'gitea'/'proj.git'; self.origin.parent.mkdir(parents=True)
  self.git('init','--bare','-q','--initial-branch=main',str(self.origin),cwd=self.root)
  src=self.root/'source'; src.mkdir(); self.git('init','-q','-b','main',cwd=src); self.git('config','user.name','Test',cwd=src); self.git('config','user.email','test@example.test',cwd=src)
  (src/'README.md').write_text('base\n'); (src/'.gitignore').write_text('scratch/\n'); self.git('add','README.md','.gitignore',cwd=src); self.git('commit','-qm','base',cwd=src)
  self.git('remote','add','origin',str(self.origin),cwd=src); self.git('push','-q','origin','main',cwd=src)
  (src/'README.md').write_text('changed\n'); self.git('add','README.md',cwd=src); self.git('commit','-qm','pr',cwd=src); sha=self.git('rev-parse','HEAD',cwd=src).strip(); self.head=sha; self.git('push','-q','origin',sha+':refs/pull/1/head',cwd=src)
  self.script=self.root/'dispatch'; self.script.write_text(SOURCE); self.script.chmod(0o755)
 def tearDown(self): self.tmp.cleanup()
 def git(self,*args,cwd): return subprocess.run(['git',*args],cwd=cwd,text=True,capture_output=True,check=True).stdout
 def run_dispatch(self,scenario):
  env={'AGENT_GH_OWNER':'tester','AGENT_GITEA_WEB':'https://gitea.example.test','AGENT_GITEA_GIT':f'file://{self.root}/forge','HOME':str(self.home),'XDG_STATE_HOME':str(self.state),'PATH':str(self.bin)+':/usr/bin:/bin','MOCK_SCENARIO':scenario,'MOCK_STATE':str(self.state),'PR_HEAD':self.head,'GIT_AUTHOR_NAME':'Test','GIT_AUTHOR_EMAIL':'test@example.test','GIT_COMMITTER_NAME':'Test','GIT_COMMITTER_EMAIL':'test@example.test','GIT_CONFIG_NOSYSTEM':'1'}
  return subprocess.run([str(self.script)],cwd=self.home,env=env,text=True,capture_output=True,timeout=100)
 def calls(self): return (self.state/'calls').read_text()
 def comments(self): return (self.state/'comments').read_text()
 def codex_args(self): return [json.loads(line) for line in (self.state/'codex_args.jsonl').read_text().splitlines()]
 def claude_args(self): return [json.loads(line) for line in (self.state/'claude_args.jsonl').read_text().splitlines()]

class DispatchTest(DispatchFixture):
 def test_spec_uses_claude_opus_first(self):
  r=self.run_dispatch('spec_primary'); self.assertEqual(r.returncode,0,r.stderr); self.assertIn('着手: claude (spec)',self.comments()); self.assertIn('完了: claude (spec)',self.comments()); self.assertNotIn('codex',self.calls())
  args=self.claude_args()[0]; self.assertEqual(args[args.index('--model')+1],'claude-opus-5-5'); self.assertIn('--restricted',args); self.assertEqual(args[args.index('--tools')+1],'Read,Grep,Glob,Write,Skill')
  prompt=args[args.index('-p')+1]; self.assertIn('Bash は使えない',prompt); self.assertNotIn('Bash で実行できるのは',prompt)
  self.assertIn('Skill ツールで yomiyasu を呼び',prompt); self.assertIn('本文だけを返す指定',prompt); self.assertIn('```verify の囲みの中身',prompt)
 def test_spec_posts_decision_as_separate_comment(self):
  r=self.run_dispatch('spec_decision'); self.assertEqual(r.returncode,0,r.stderr)
  posted=[x for x in self.comments().split('\n\x1e\n') if x.strip()]
  spec=next(x for x in posted if x.startswith('## 仕様')); decision=next(x for x in posted if x.startswith('## 判断待ち'))
  self.assertLess(posted.index(spec),posted.index(decision)); self.assertNotIn('判断待ち\n',spec.split('---')[0]); self.assertIn('付けないでください',spec); self.assertNotIn('実装に進めるときは',spec); self.assertIn('- 操作: 選ぶ',decision)
 def plugin_dirs_with(self,ponytail_on):
  c=self.home/'.claude'; pony=c/'plugins/cache/ponytail/ponytail/1'; other=c/'plugins/cache/m/on/1'; synced=c/'plugins/synced/b/sp'
  for d in (pony,other,synced,c/'skills/yomiyasu',c/'skills/packaged'): (d/'.claude-plugin').mkdir(parents=True); (d/'.claude-plugin/plugin.json').write_text('{}')
  (c/'settings.json').write_text(json.dumps({'enabledPlugins':{'ponytail@ponytail':ponytail_on,'on@m':True}}))
  (c/'plugins/installed_plugins.json').write_text(json.dumps({'plugins':{'ponytail@ponytail':[{'installPath':str(pony)}],'on@m':[{'installPath':str(other)}]}}))
  (c/'skills/solo').mkdir(parents=True); (c/'skills/solo/SKILL.md').write_text('---\nname: x\n---\n')
  r=self.run_dispatch('spec_primary'); self.assertEqual(r.returncode,0,r.stderr)
  args=self.claude_args()[0]; self.assertIn('--restricted',args); self.assertIn('--strict-mcp-config',args)
  return sorted(args[i+1] for i,a in enumerate(args) if a=='--plugin-dir'), pony, c
 def test_claude_gets_only_the_listed_plugins_and_skills(self):
  dirs,pony,c=self.plugin_dirs_with(True)
  self.assertEqual(dirs,sorted([str(pony),str(c/'skills/yomiyasu')]))
 def test_claude_skips_a_listed_plugin_disabled_in_settings(self):
  dirs,_,c=self.plugin_dirs_with(False)
  self.assertEqual(dirs,[str(c/'skills/yomiyasu')])
 def graph_args_with(self,builds):
  g=self.bin/'graphify'; g.write_text('#!/usr/bin/python3\nimport os,sys,pathlib\n'+('o=pathlib.Path(os.environ["GRAPHIFY_OUT"]); o.mkdir(parents=True,exist_ok=True); (o/"graph.json").write_text("{}")\n' if builds else 'sys.exit(1)\n')); g.chmod(0o755)
  r=self.run_dispatch('spec_primary'); self.assertEqual(r.returncode,0,r.stderr)
  return self.claude_args()[0]
 def test_claude_gets_graphify_tools_when_the_graph_builds(self):
  args=self.graph_args_with(True)
  self.assertIn('--mcp-config',args); self.assertTrue(args[args.index('--mcp-config')+1].endswith('/graphify-mcp.json'))
  allowed=' '.join(args[i+1] for i,a in enumerate(args) if a=='--allowedTools'); self.assertIn('mcp__graphify__query_graph',allowed); self.assertNotIn('list_prs',allowed)
  self.assertIn('mcp__graphify__list_prs',args[args.index('--disallowedTools')+1])
  self.assertIn('query_graph で関係するノードを探し',args[args.index('-p')+1])
 def test_claude_reads_the_repository_claude_md(self):
  r=self.run_dispatch('spec_primary'); self.assertEqual(r.returncode,0,r.stderr)
  args=self.claude_args()[0]; flag,cwd=(self.state/'claude_env').read_text().split('\n')[0].split(' ',1)
  self.assertEqual(flag,'1'); self.assertIn('--restricted',args); self.assertEqual(args[args.index('--add-dir')+1],cwd)
 def test_claude_gets_the_user_instructions_and_read_only_knowledge(self):
  c=self.home/'.claude'; (c/'rules').mkdir(parents=True); real=self.root/'knowledge'; real.mkdir(); (c/'knowledge').symlink_to(real)
  (c/'CLAUDE.md').write_text('USER-RULE-1\n'); (c/'rules/a.md').write_text('RULE-A\n'); (c/'rules/b.md').write_text('RULE-B\n')
  r=self.run_dispatch('spec_primary'); self.assertEqual(r.returncode,0,r.stderr)
  args=self.claude_args()[0]; text=(self.state/'claude_user_instructions').read_text()
  self.assertLess(text.index('USER-RULE-1'),text.index('RULE-A')); self.assertLess(text.index('RULE-A'),text.index('RULE-B'))
  self.assertIn(f'Contents of {c}/rules/a.md',text); self.assertIn('--append-system-prompt-file',args); self.assertEqual(args[args.index('--append-system-prompt')+1],'role')
  dirs=[args[i+1] for i,a in enumerate(args) if a=='--add-dir']; self.assertEqual(dirs[1:],[str(c/'knowledge')])
  denied=' '.join(args[i+1] for i,a in enumerate(args) if a=='--disallowedTools')
  for p in (c/'knowledge',real): self.assertIn(f'Write(/{p}/**)',denied); self.assertIn(f'Edit(/{p}/**)',denied)
 def test_claude_logs_when_graphify_is_not_on_path(self):
  r=self.run_dispatch('spec_primary'); self.assertEqual(r.returncode,0,r.stderr)
  self.assertNotIn('--mcp-config',self.claude_args()[0])
  self.assertIn('graphify が PATH に無い',''.join(p.read_text() for p in (self.state/'agent-dispatch').glob('*.log')))
 def test_claude_runs_without_user_instructions_when_there_are_none(self):
  r=self.run_dispatch('spec_primary'); self.assertEqual(r.returncode,0,r.stderr)
  args=self.claude_args()[0]; self.assertNotIn('--append-system-prompt-file',args); self.assertEqual(sum(a=='--add-dir' for a in args),1)
 def test_claude_runs_without_graphify_when_the_build_fails(self):
  args=self.graph_args_with(False)
  self.assertNotIn('--mcp-config',args); self.assertNotIn('mcp__graphify__',args[args.index('-p')+1])
 def test_base_branch_state_sets_start_point_and_pr_base(self):
  src=self.root/'source'; self.git('push','-q','origin','main:dev',cwd=src)
  (self.state/'agent-dispatch').mkdir(exist_ok=True); (self.state/'agent-dispatch/base-branch').write_text('gitea:other/repo main\ngitea:gitea/proj dev\n')
  r=self.run_dispatch('impl_primary'); self.assertEqual(r.returncode,0,r.stderr)
  self.assertEqual(json.loads((self.state/'pr_create.json').read_text())['base'],'dev')
 def test_base_branch_missing_on_origin_stops(self):
  (self.state/'agent-dispatch').mkdir(exist_ok=True); (self.state/'agent-dispatch/base-branch').write_text('gitea:gitea/proj no-such-branch\n')
  r=self.run_dispatch('impl_primary'); self.assertNotEqual(r.returncode,0); self.assertIn('base-branch に書いたブランチ no-such-branch が origin にありません',self.comments())
 def test_spec_falls_back_to_codex_terra_first(self):
  r=self.run_dispatch('spec_claude_unavailable'); self.assertEqual(r.returncode,0,r.stderr); self.assertEqual([a[a.index('--model')+1] for a in self.claude_args()],['claude-opus-5-5','fable']); self.assertEqual([a[a.index('-m')+1] for a in self.codex_args() if '-m' in a],['gpt-6.1-terra']); self.assertIn('完了: codex (spec)',self.comments())
  profile=' '.join(self.codex_args()[0]); self.assertIn('/usr/bin/git',profile); self.assertIn('/usr/lib/git-core',profile); self.assertIn('shell_environment_policy.set.PATH',profile); self.assertIn('Bash で実行できるのは',profile)
 def test_readonly_codex_can_read_skills_and_shared_instructions(self):
  for d in ('.codex/skills/ponytail','.agents/skills/k8s','.claude/rules','.ssh'): (self.home/d).mkdir(parents=True)
  (self.home/'.claude/CLAUDE.md').write_text('x\n')
  r=self.run_dispatch('spec_claude_unavailable'); self.assertEqual(r.returncode,0,r.stderr)
  perm=next(a for a in self.codex_args()[0] if a.startswith('permissions.dispatch_read.filesystem='))
  for d in ('.codex/skills','.agents/skills','.claude/CLAUDE.md','.claude/rules'): self.assertIn(json.dumps(str(self.home/d))+'="read"',perm)
  self.assertNotIn('.claude/knowledge',perm); self.assertNotIn('.ssh',perm)
 def test_codex_spec_prompt_reads_yomiyasu_skill_file(self):
  r=self.run_dispatch('spec_claude_unavailable'); self.assertEqual(r.returncode,0,r.stderr)
  prompt=self.codex_args()[0][-1]
  self.assertIn(str(self.home/'.codex/skills/yomiyasu/skills/yomiyasu/SKILL.md'),prompt); self.assertIn('run --stdin --no-record',prompt); self.assertIn('本文だけを返す指定',prompt); self.assertIn('```verify の囲みの中身',prompt); self.assertNotIn('Skill ツール',prompt)
 def test_spec_falls_back_to_next_codex_model(self):
  r=self.run_dispatch('spec_first_unavailable'); self.assertEqual(r.returncode,0,r.stderr); self.assertEqual([a[a.index('--model')+1] for a in self.claude_args()],['claude-opus-5-5','fable']); self.assertEqual([a[a.index('-m')+1] for a in self.codex_args() if '-m' in a],['gpt-6.1-terra','gpt-6.2-sol']); self.assertIn('完了: codex (spec)',self.comments())
 def test_spec_codex_denial_stops_before_next_model(self):
  r=self.run_dispatch('spec_second_denied'); self.assertNotEqual(r.returncode,0)
  self.assertEqual([a[a.index('-m')+1] for a in self.codex_args() if '-m' in a],['gpt-6.1-terra','gpt-6.2-sol']); self.assertIn('Codex gpt-6.2-sol も仕様を書けませんでした',self.comments())
 def test_spec_denial_does_not_trigger_fallback(self):
  r=self.run_dispatch('spec_denied'); self.assertNotEqual(r.returncode,0); self.assertNotIn('codex',self.calls()); self.assertIn('中断: claude (spec)',self.comments())
 def test_spec_partial_output_does_not_trigger_fallback(self):
  r=self.run_dispatch('spec_partial'); self.assertNotEqual(r.returncode,0); self.assertNotIn('codex',self.calls())
 def test_spec_with_other_changes_does_not_trigger_fallback(self):
  r=self.run_dispatch('spec_dirty'); self.assertNotEqual(r.returncode,0); self.assertNotIn('codex',self.calls())
 def test_all_providers_unavailable_stops(self):
  r=self.run_dispatch('spec_both_fail'); self.assertNotEqual(r.returncode,0); self.assertEqual([a[a.index('-m')+1] for a in self.codex_args() if '-m' in a],['gpt-6.1-terra','gpt-6.2-sol','gpt-6.2-astra']); self.assertIn('中断: codex (spec)',self.comments())
 def test_standalone_review_falls_back(self):
  r=self.run_dispatch('review_fallback'); self.assertEqual(r.returncode,0,r.stderr); self.assertIn('codex readonly',self.calls()); self.assertIn('レビュー: codex',self.comments()); self.assertNotIn('-m',self.codex_args()[0])
 def test_open_claim_keeps_label_and_waits_once(self):
  r=self.run_dispatch('claim_open'); self.assertEqual(r.returncode,0,r.stderr); self.assertIn('閉じていない着手',r.stdout)
  self.assertNotIn('codex',self.calls()); self.assertNotIn('着手: codex (impl)',self.comments()); self.assertEqual(self.comments().count('## 判断待ち'),1)
  r=self.run_dispatch('claim_open'); self.assertEqual(r.returncode,0,r.stderr); self.assertEqual(self.comments().count('## 判断待ち'),1)
 def test_closed_claim_is_picked_up(self):
  r=self.run_dispatch('claim_closed'); self.assertEqual(r.returncode,0,r.stderr); self.assertIn('着手: codex (impl)',self.comments()); self.assertNotIn('## 判断待ち',self.comments())
 def test_claim_closed_by_review_result_is_picked_up(self):
  r=self.run_dispatch('claim_reviewed'); self.assertEqual(r.returncode,0,r.stderr); self.assertIn('着手: codex (impl)',self.comments()); self.assertNotIn('## 判断待ち',self.comments())
 def test_standalone_review_closes_claim(self):
  r=self.run_dispatch('review_success'); self.assertEqual(r.returncode,0,r.stderr); self.assertIn('完了: claude (review)。判定: 問題なし',self.comments())
 def test_review_prompt_matches_allowed_tools(self):
  r=self.run_dispatch('review_fallback'); self.assertEqual(r.returncode,0,r.stderr); args=self.claude_args()[0]; allowed=args[args.index('--allowedTools')+1]; prompt=args[args.index('-p')+1]
  self.assertIn('Bash(git status:*)',allowed); self.assertNotIn('Bash(cat',allowed); self.assertIn('git status /',prompt); self.assertNotIn('/ cat',prompt); self.assertIn('/ cat',self.codex_args()[0][-1])
 def test_review_exit_zero_quota_falls_back(self):
  r=self.run_dispatch('review_zero_quota'); self.assertEqual(r.returncode,0,r.stderr); self.assertIn('codex readonly',self.calls()); self.assertIn('レビュー: codex',self.comments())
 def test_review_weekly_limit_falls_back(self):
  r=self.run_dispatch('review_weekly_quota'); self.assertEqual(r.returncode,0,r.stderr); self.assertIn('codex readonly',self.calls()); self.assertIn('レビュー: codex',self.comments())
 def test_review_5_hour_limit_with_exit_zero_falls_back(self):
  r=self.run_dispatch('review_5h_zero_quota'); self.assertEqual(r.returncode,0,r.stderr); self.assertIn('レビュー: codex',self.comments())
 def test_review_api_error_field_falls_back_whatever_the_wording(self):
  r=self.run_dispatch('review_api_error_quota'); self.assertEqual(r.returncode,0,r.stderr); self.assertIn('レビュー: codex',self.comments())
 def test_partial_review_is_not_retried(self):
  r=self.run_dispatch('review_partial'); self.assertNotEqual(r.returncode,0); self.assertNotIn('codex readonly',self.calls())
 def test_successful_review_does_not_fallback(self):
  r=self.run_dispatch('review_success'); self.assertEqual(r.returncode,0,r.stderr); self.assertNotIn('codex readonly',self.calls()); self.assertIn('レビュー: claude',self.comments())
 def test_impl_codex_review_falls_back_to_codex_with_note(self):
  r=self.run_dispatch('impl_primary'); self.assertEqual(r.returncode,0,r.stderr); self.assertEqual([a[a.index('--model')+1] for a in self.claude_args()],['claude-opus-5-5','fable']); self.assertIn('codex readonly',self.calls()); self.assertIn('レビュー: codex',self.comments()); self.assertIn('注意: 実装と同じ AI (codex)',self.comments()); self.assertEqual(self.codex_args()[0][self.codex_args()[0].index('-m')+1],'gpt-6-luna')
 def test_impl_falls_back_to_claude_after_all_codex_models(self):
  r=self.run_dispatch('impl_fallback'); self.assertEqual(r.returncode,0,r.stderr)
  self.assertEqual([a[a.index('-m')+1] for a in self.codex_args() if '-m' in a and '--ignore-user-config' not in a],['gpt-6-luna','gpt-6.1-terra','gpt-6.2-sol','gpt-6.2-astra'])
  self.assertEqual([a[a.index('--model')+1] for a in self.claude_args()],['claude-sonnet-5-5','claude-opus-5-5']); self.assertIn('codex readonly',self.calls()); self.assertIn('完了: claude (impl)',self.comments())
  self.assertIn('レビュー: claude',self.comments()); self.assertIn('注意: 実装と同じ AI (claude)',self.comments())
 def test_impl_claude_chain_sonnet_opus_fable(self):
  r=self.run_dispatch('impl_claude_chain'); self.assertEqual(r.returncode,0,r.stderr)
  self.assertEqual([a[a.index('--model')+1] for a in self.claude_args()][:3],['claude-sonnet-5-5','claude-opus-5-5','fable']); self.assertIn('完了: claude (impl)',self.comments())
  self.assertIn('最終稿を .agent-impl-report.md に直接書き',self.claude_args()[0][self.claude_args()[0].index('-p')+1])
  self.assertIn('検証を通すために検査を弱めない',self.claude_args()[0][self.claude_args()[0].index('-p')+1])
 def test_claude_review_keeps_the_yomiyasu_draft_in_the_review_file(self):
  r=self.run_dispatch('impl_fallback'); self.assertEqual(r.returncode,0,r.stderr)
  review=next(a for a in self.claude_args() if any('.agent-diff.patch' in x for x in a))
  self.assertIn('最終稿は .agent-review.md だけに書き',review[review.index('-p')+1])
 def test_spec_falls_back_to_claude_fable(self):
  r=self.run_dispatch('spec_fable'); self.assertEqual(r.returncode,0,r.stderr); self.assertEqual([a[a.index('--model')+1] for a in self.claude_args()],['claude-opus-5-5','fable']); self.assertNotIn('codex',self.calls()); self.assertIn('完了: claude (spec)',self.comments())
 def test_impl_codex_only_tries_four_models_in_order(self):
  (self.state/'agent-dispatch').mkdir(parents=True,exist_ok=True); (self.state/'agent-dispatch'/'impl-codex-only').touch()
  r=self.run_dispatch('impl_codex_chain'); self.assertEqual(r.returncode,0,r.stderr); self.assertNotIn('claude-sonnet-5-5',json.dumps(self.claude_args())); self.assertIn('完了: codex',self.comments())
  self.assertEqual([a[a.index('-m')+1] for a in self.codex_args() if '-m' in a and '--ignore-user-config' not in a],['gpt-6-luna','gpt-6.1-terra','gpt-6.2-sol','gpt-6.2-astra'])
 def test_impl_codex_only_all_four_unavailable_fails(self):
  (self.state/'agent-dispatch').mkdir(parents=True,exist_ok=True); (self.state/'agent-dispatch'/'impl-codex-only').touch()
  r=self.run_dispatch('impl_codex_chain_fail'); self.assertNotEqual(r.returncode,0); self.assertNotIn('claude primary',self.calls())
  self.assertEqual([a[a.index('-m')+1] for a in self.codex_args() if '-m' in a and '--ignore-user-config' not in a],['gpt-6-luna','gpt-6.1-terra','gpt-6.2-sol','gpt-6.2-astra'])
 def test_partial_implementation_never_retried(self):
  r=self.run_dispatch('impl_dirty'); self.assertNotEqual(r.returncode,0); self.assertNotIn('claude primary',self.calls()); self.assertEqual((self.home/'.worktrees/proj-issue-1/partial.txt').read_text(),'keep me\n')
 def test_denial_never_retried(self):
  r=self.run_dispatch('impl_denied'); self.assertNotEqual(r.returncode,0); self.assertNotIn('claude primary',self.calls()); self.assertTrue((self.home/'.worktrees/proj-issue-1').is_dir())
 def test_ignored_output_is_not_discarded(self):
  r=self.run_dispatch('impl_ignored'); self.assertNotEqual(r.returncode,0); self.assertNotIn('claude primary',self.calls()); self.assertEqual((self.home/'.worktrees/proj-issue-1/scratch/output').read_text(),'keep me\n')
 def test_timeout_does_not_trigger_fallback(self):
  r=self.run_dispatch('impl_timeout'); self.assertNotEqual(r.returncode,0); self.assertNotIn('claude primary',self.calls())
 def test_unknown_error_does_not_trigger_fallback(self):
  r=self.run_dispatch('impl_unknown'); self.assertNotEqual(r.returncode,0); self.assertNotIn('claude primary',self.calls())

if __name__=='__main__': unittest.main()
