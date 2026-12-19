"""Disposable Linux verification of human override. No model calls or production state."""
from contextlib import ExitStack
import os
from pathlib import Path
import pwd
import subprocess
import sys
import tempfile
import time
import uuid

from gateguard.contracts.install import fnv1a32
from gateguard.linuxlab import cgroup_id
from gateguard.platform.resident import Resident,group_path
from gateguard.platform.power_policy import task_candidate,selected_candidate,catalog
from gateguard.platform.accounts import bootstrap_admin
from gateguard.platform.app import create_app
from gateguard.platform.runner import Runner,RunnerClient

PROBE = """
import os,pwd,sys
from pathlib import Path
cg,path=sys.argv[1:]
(Path(cg)/'cgroup.procs').write_text(str(os.getpid()))
u=pwd.getpwnam('nobody')
os.setgroups([]);os.setgid(u.pw_gid);os.setuid(u.pw_uid)
for _ in sys.stdin:
 try:
  print(Path(path).read_text(),flush=True)
 except PermissionError:
  print('denied',flush=True)
"""


def actual_read():
    import importlib.util
    script=Path(__file__).with_name('power_acceptance.py')
    spec=importlib.util.spec_from_file_location('manual_acceptance',script)
    lab=importlib.util.module_from_spec(spec);spec.loader.exec_module(lab)
    with ExitStack() as stack:
        root=Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='gg-manual-')))
        root.chmod(0o755)
        files={r['resource_id']:root/r['resource_id']/r['relative_path'] for r in catalog()}
        for p in files.values():
            p.parent.mkdir(exist_ok=True);p.write_text('fixture');p.chmod(0o644)
        folder=root/'policies';folder.mkdir()
        token=uuid.uuid4().hex;cg=group_path(token,'collector');cg.mkdir();stack.callback(cg.rmdir)
        channel=Resident();stack.callback(channel.close)
        cid=cgroup_id(cg)
        def install(action):
            (folder/'collector').write_text("\n".join(lab.policy_lines('collector',root,files,cid,{'logs':action}))+"\n")
            channel.update(folder,['collector'])
        install(1)
        stack.callback(channel.clear)
        proc=stack.enter_context(subprocess.Popen([sys.executable,'-I','-c',PROBE,str(cg),str(files['logs'])],
                    text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE))
        stack.callback(proc.kill)
        def read():
            print('read',file=proc.stdin,flush=True);return proc.stdout.readline().strip()
        assert read()=='denied'
        channel.audit()
        base=next(r for r in task_candidate('synthetic','collect')['rules'] if r['resource_id']=='logs')
        chosen=selected_candidate('synthetic','collect',[dict(base,action='read')])['rules'][0]
        install(int(chosen['action']=='write'))
        assert read()=='fixture'
        events=channel.audit()
        assert any(not e['denied'] and e['action']==0 for e in events)
        print('PASS human override log write -> read, same process actual kernel read allowed',flush=True)
        proc.stdin.close();assert proc.wait(timeout=3)==0


def business_failure():
    nobody=pwd.getpwnam('nobody')
    with tempfile.TemporaryDirectory(prefix='gg-manual-job-') as folder:
        os.chmod(folder,0o711)
        state=Path(folder);runner=Runner(state,nobody.pw_uid,nobody.pw_gid)
        class Local(RunnerClient):
            def _call(self,**req):return runner.dispatch(req)
        password='temporary-manual-verification-A1'
        bootstrap_admin(state/'platform.sqlite3','chief',password)
        app=create_app(state,runner=Local(''));app.testing=True
        def login(name):
            c=app.test_client();r=c.post('/api/login',json=dict(username=name,password=password))
            c.environ_base['HTTP_X_CSRF_TOKEN']=r.json['csrf'];return c
        admin=login('chief')
        assert admin.post('/api/users',json=dict(username='operator',password=password,role='rooter',services=['collector'])).status_code==201
        owner=login('operator')
        def post(c,path,body):
            r=c.post(path,json=body);assert r.status_code in (200,201),r.json;return r.json
        try:
            r=post(owner,'/api/runs',dict(service='power',dataset='synthetic',task='collect'))['run']
            url='/api/runs/'+r['id']
            def wait(phase):
                for _ in range(300):
                    r=admin.get(url).json['run']
                    if r['phase']==phase:return r
                    assert r['phase'] not in ('failed','interrupted'),r
                    time.sleep(.1)
                raise RuntimeError(r)
            r=wait('awaiting_submit')
            # No startup config read. This must still be approvable and attempted by the real worker.
            selected=[x['rule_id'] for x in r['options'] if x['required'] and x['stage']!='init']
            body=dict(candidate_sha256=r['candidate_sha256'],selected=selected,reason='人工确认缺少配置读取的实际失败测试')
            r=post(owner,url+'/submit',body)['run'];body['candidate_sha256']=r['candidate_sha256']
            r=post(admin,url+'/approve',body)['run']
            post(admin,url+'/publish',dict(candidate_sha256=r['candidate_sha256']))
            deadline=time.monotonic()+35
            while time.monotonic()<deadline:
                r=admin.get(url).json['run']
                if r['phase']=='failed':break
                assert r['phase']!='completed'
                time.sleep(.2)
            assert r['phase']=='failed' and '人工批准权限' in r['message'],r
            assert 'unconsumed' not in r['message'] and 'config/device.json' in r['message'],r
            print('PASS missing necessary permission approved/published, real business failed: '+r['message'],flush=True)
        finally:
            if runner.child:
                runner.child.stdin.close();runner.child.wait(timeout=20);runner.reap()
            runner.release()


if __name__=='__main__':
    actual_read()
    business_failure()
