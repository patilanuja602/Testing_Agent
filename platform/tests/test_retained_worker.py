"""Real transport/filesystem tests and fault injection; no simulated native speed claims."""
import copy
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
from integration.retained_worker import send,recv,WorkerClient,WorkerUnavailable,verify_dependency_evidence,MAX_MESSAGE
from integration.progressive import materialize
from phase2.common import ContractError,file_sha,read_json,write_new
import test_progressive


class ProtocolTests(unittest.TestCase):
    def test_framed_roundtrip(self):
        a,b=socket.socketpair()
        with a,b:
            send(a,{'op':'inspect','row':3});self.assertEqual(recv(b),{'op':'inspect','row':3})
            send(b,{'status':'OK'});self.assertEqual(recv(a),{'status':'OK'})
    def test_oversized_frame(self):
        import struct
        a,b=socket.socketpair()
        with a,b:
            a.sendall(struct.pack('!I',MAX_MESSAGE+1))
            with self.assertRaises(ContractError):recv(b)
    def test_truncated_frame(self):
        a,b=socket.socketpair()
        with a,b:
            a.sendall(b'\0\0');a.shutdown(socket.SHUT_WR)
            with self.assertRaises(EOFError):recv(b)
    def test_peer_closed_is_transport_failure(self):
        a,b=socket.socketpair();b.close();p=Mock();p.poll.return_value=0
        client=WorkerClient(p,a)
        with self.assertRaises(WorkerUnavailable):client.call({'op':'inspect'},.1)
        self.assertIsNone(client.sock)
    def test_worker_error_is_not_replay_fallback(self):
        a,b=socket.socketpair();p=Mock();p.poll.return_value=0;client=WorkerClient(p,a)
        def peer():
            with b:
                recv(b);send(b,{'status':'ERROR','reason':'dependency changed'})
        thread=threading.Thread(target=peer);thread.start()
        try:
            with self.assertRaisesRegex(ValueError,'dependency changed'):client.call({'op':'inspect'},1)
            self.assertIsNone(client.sock)
        finally:thread.join(2);client.close()
    def test_reuse_after_close_is_unavailable(self):
        a,b=socket.socketpair();b.close();p=Mock();p.poll.return_value=0;client=WorkerClient(p,a);client.close()
        with self.assertRaises(WorkerUnavailable):client.call({})
    def test_dead_worker_terminated_if_unresponsive(self):
        import subprocess
        a,b=socket.socketpair();b.close();p=Mock();p.poll.return_value=None;p.wait.side_effect=[subprocess.TimeoutExpired('test',.5),0]
        client=WorkerClient(p,a);client.close();p.terminate.assert_called_once();p.poll.return_value=0


class RetainedCacheTests(unittest.TestCase):
    def setUp(self):
        self.fixture=test_progressive.ReplayTests('test_replay_caches_and_preserves_original');self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.dep=self.fixture.job/'external.h';self.dep.write_text('original')
        self.calls=0
    def builder(self,dest,*args,**kwargs):
        self.calls+=1; m=self.fixture.fake_analysis(dest,*args,**kwargs)
        evidence=[{'kind':'external','path':str(self.dep),'sha256':file_sha(self.dep)},
                  {'kind':'snapshot','path':'bounded_add.c','sha256':self.fixture.m['files']['bounded_add.c']}]
        write_new(dest/'retained_dependencies.json',evidence)
        m['retained_dependencies_sha256']=file_sha(dest/'retained_dependencies.json')
        (dest/'analysis_manifest.json').unlink();write_new(dest/'analysis_manifest.json',m);return m
    def test_worker_cache_is_consumed_by_unmodified_cli_path(self):
        f=self.fixture;p=materialize(f.job,f.target,_builder=self.builder)
        with patch('integration.analyze.analyze_job') as replay:
            self.assertEqual(materialize(f.job,f.target),p);replay.assert_not_called()
        self.assertEqual(self.calls,1)
    def test_changed_dependency_blocks_cache_not_replay(self):
        f=self.fixture;materialize(f.job,f.target,_builder=self.builder);self.dep.write_text('changed')
        with patch('integration.analyze.analyze_job') as replay:
            with self.assertRaisesRegex(ContractError,'dependency changed'):materialize(f.job,f.target)
            replay.assert_not_called()
    def test_dependency_evidence_tampering_detected(self):
        f=self.fixture;p=materialize(f.job,f.target,_builder=self.builder);(p.parent/'retained_dependencies.json').write_text('[]')
        with self.assertRaisesRegex(ContractError,'evidence changed'):materialize(f.job,f.target)
    def test_worker_builder_rejects_changed_ccn(self):
        f=self.fixture;f.full['functions'][0]['ccn']=999
        with self.assertRaisesRegex(ContractError,'analysis changed'):materialize(f.job,f.target,_builder=self.builder)
        self.assertFalse(list((f.job/'materializations').glob('*/phase1_export.json')))
    def test_preview_dependency_changed_blocks_new_replay(self):
        f=self.fixture;p=f.job/'retained_preview_dependencies.json'
        write_new(p,[{'kind':'external','path':str(self.dep),'sha256':file_sha(self.dep)}])
        f.m['retained_preview_dependencies_sha256']=file_sha(p)
        (f.job/'analysis_manifest.json').unlink();write_new(f.job/'analysis_manifest.json',f.m)
        self.dep.write_text('changed')
        with patch('integration.analyze.analyze_job') as replay:
            with self.assertRaisesRegex(ContractError,'dependency changed'):materialize(f.job,f.target)
            replay.assert_not_called()
    def test_busy_worker_does_not_start_native_analysis(self):
        import fcntl
        from integration.retained_worker import serve
        root=self.fixture.job.parent;runroot=root/'runs';runroot.mkdir();job=runroot/'abc';job.mkdir()
        a,b=socket.socketpair()
        with (runroot/'.retained-worker.lock').open('a+b') as lock,a,b:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            send(a,{'job':str(job)})
            with patch('integration.retained_worker.ROOT',root):serve(b)
            self.assertEqual(recv(a),{'status':'BUSY'})
        self.assertFalse((job/'analysis_manifest.json').exists())
    def test_parent_tampering_blocks_worker_before_builder(self):
        f=self.fixture;f.raw.write_text('changed')
        with self.assertRaises(ContractError):materialize(f.job,f.target,_builder=self.builder)
        self.assertEqual(self.calls,0)

if __name__=='__main__':unittest.main()
