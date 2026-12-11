"""Offline mechanism checks, not compiler or performance certification."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch, Mock
from test_progressive import backend
from integration.retained_experiment import RetainedUnits, ExistingInventory, MAX_UNITS
from phase2.common import ContractError


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.p = Path(self.t.name)/'f.c'; self.p.write_text('int f(void){return 0;}')
        self.unit = NS(main_file=str(self.p), includes=[], missing_includes=[], fatal=None, diagnostics=[])
        self.ctx = RetainedUnits()
    def test_capture_and_release(self):
        self.ctx.capture(self.unit, object()); self.assertEqual(len(self.ctx.units),1)
        self.ctx.verify_dependencies(); self.ctx.clear()
        self.assertEqual(self.ctx.units,[]); self.assertEqual(self.ctx.dependencies,{})
    def test_modified_dependency_fails(self):
        self.ctx.capture(self.unit,object()); self.p.write_text('changed')
        with self.assertRaisesRegex(ContractError,'dependency changed'): self.ctx.verify_dependencies()
    def test_missing_headers_fail(self):
        self.unit.missing_includes=['bad.h']
        with self.assertRaises(ContractError): self.ctx.capture(self.unit,object())
        self.assertFalse(self.ctx.units)
    def test_error_diagnostics_fail(self):
        self.unit.diagnostics=[NS(severity=3)]
        with self.assertRaises(ContractError): self.ctx.capture(self.unit,object())
    def test_max_units(self):
        for _ in range(MAX_UNITS): self.ctx.capture(self.unit,object())
        with self.assertRaisesRegex(ContractError,'TU limit'): self.ctx.capture(self.unit,object())
    def test_dependency_budget(self):
        with patch('integration.retained_experiment.MAX_DEPENDENCY_BYTES',1):
            with self.assertRaisesRegex(ContractError,'byte budget'):self.ctx.capture(self.unit,object())
    def test_rss_budget(self):
        with patch('integration.retained_experiment.MAX_RSS_KIB',0):
            with self.assertRaisesRegex(ContractError,'RSS budget'):self.ctx.capture(self.unit,object())
    def test_no_reparse_adapter(self):
        e=NS(name='engine',version='test',_ready=True,_selected={str(self.p):object()},_all_real=[str(self.p)],analyze_file=Mock(return_value='existing'))
        adapter=ExistingInventory(e);file=NS(disk_path=self.p)
        adapter.begin_project([file],[file],None)
        self.assertEqual(adapter.analyze_file(self.p,'f.c','C'),'existing')
        with self.assertRaises(ContractError):adapter.analyze_file(self.p.parent/'other.c','other.c','C')
        with self.assertRaises(ContractError):adapter.begin_project([],[],None)
        self.assertEqual(e.analyze_file.call_count,1)


class FakeCursor:
    def __init__(self,kind,children=(),offset=0,end=10):
        self.kind=kind;self.children=children;self.extent_reads=0;self.child_reads=0
        self.location=NS(offset=offset)
        self._extent=NS(start=NS(offset=offset),end=NS(offset=end))
    @property
    def extent(self):
        self.extent_reads+=1;return self._extent
    def get_children(self):
        self.child_reads+=1;return iter(self.children)


class TraversalTests(unittest.TestCase):
    def setup_fake(self):
        cb=backend(); names=('LAMBDA_EXPR','UNEXPOSED_EXPR','IF_STMT','DO_STMT','FOR_STMT','CXX_FOR_RANGE_STMT','WHILE_STMT','CXX_CATCH_STMT','CASE_STMT','CONDITIONAL_OPERATOR','BINARY_OPERATOR','VAR_DECL','INTEGER_LITERAL','COMPOUND_STMT')
        from enum import Enum
        K=Enum('K',names)
        a=object.__new__(cb.UnitAnalyzer);a.cpp=False
        a._count=Mock();a._loc_file=Mock(return_value='f.c')
        fd=Mock();fd.slice.return_value=[];a.fd=Mock(return_value=fd)
        return cb,K,a,fd
    def test_leaf_ranges_are_not_requested(self):
        cb,K,a,fd=self.setup_fake();leaf=FakeCursor(K.INTEGER_LITERAL);root=FakeCursor(K.COMPOUND_STMT,[leaf])
        with patch.object(cb,'ci',NS(CursorKind=K,conf=NS(lib=NS()))):a._walk([root],cb._Counter(),'f',fd)
        self.assertEqual(root.extent_reads+leaf.extent_reads,0)
        self.assertEqual(root.child_reads+leaf.child_reads,2)
    def test_initializer_children_are_not_reenumerated(self):
        cb,K,a,fd=self.setup_fake();child=FakeCursor(K.INTEGER_LITERAL,offset=3);var=FakeCursor(K.VAR_DECL,[child]);fd.slice.return_value=[NS(text='x',start=0),NS(text='=',start=2)]
        with patch.object(cb,'ci',NS(CursorKind=K,conf=NS(lib=NS()))):a._walk([var],cb._Counter(),'f',fd)
        self.assertEqual(var.child_reads,1);self.assertEqual(child.child_reads,1)
    def test_loop_decision_still_uses_exact_offset(self):
        cb,K,a,fd=self.setup_fake();n=FakeCursor(K.WHILE_STMT,offset=21,end=30);counter=cb._Counter()
        with patch.object(cb,'ci',NS(CursorKind=K,conf=NS(lib=NS()))):a._walk([n],counter,'f',fd)
        a._count.assert_called_once_with(counter,fd,n,('while',),21)
    def test_discovery_resolves_path_once(self):
        cb,K,a,fd=self.setup_fake();n=FakeCursor(K.INTEGER_LITERAL);a._walk=Mock()
        a._discover(n,'f');a._loc_file.assert_called_once_with(n)
    def test_observer_default_disabled(self):
        self.assertIsNone(backend()._retained_unit_sink.get())

if __name__=='__main__':unittest.main()
