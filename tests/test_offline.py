"""Checks for the one-command online phase and the disconnected phase."""
from argparse import Namespace
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from size_validation import collect, demo, handoff
from size_validation.__main__ import run
from size_validation.scan import read


class Offline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.log = io.StringIO()

    def command(self, mode):
        with redirect_stdout(self.log):
            return run(Namespace(work_dir=self.home, mode=mode, previous=None, checks=None))

    @staticmethod
    def fixture(folder):
        demo.create(folder)
        for name in ('bindings', 'axes', 'axis_defs'):
            collect.save(folder, name, {'data':[]})

    def capture(self, error=None):
        env = {'TRINO_HOST':'invalid.test', 'TRINO_USER':'test'}
        with patch.dict(os.environ, env, clear=True), \
                patch.object(collect,'collect',self.fixture), \
                patch.object(collect,'evidence',side_effect=error) as lookup:
            folder = self.command('capture')
            self.assertTrue(lookup.called)
            return folder

    def test_report_without_network_or_credentials(self):
        folder = self.capture()
        self.assertIn('Можно переключить VPN', self.log.getvalue())
        self.assertEqual(handoff.latest(self.home),folder)
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(handoff, 'settings', side_effect=AssertionError('no config')), \
                patch.object(collect,'connection',side_effect=AssertionError('no Trino')), \
                patch('socket.socket',side_effect=AssertionError('no network')):
            output = self.command('offline')
            for file in handoff.REPORTS:
                self.assertEqual((folder/file).read_bytes(),(output/file).read_bytes(),file)
            self.assertEqual(handoff.latest(self.home),folder)

    def test_failed_author_lookup_never_falls_back(self):
        first = self.capture()
        self.log = io.StringIO()
        with self.assertRaises(TimeoutError):
            self.capture(TimeoutError())
        self.assertNotIn('Можно переключить VPN', self.log.getvalue())
        with self.assertRaises(ValueError):
            self.command('offline')
        self.assertEqual(read(first,'state')['status'],'complete')

    def test_not_ready_if_incomplete(self):
        def incomplete(folder, keys):
            (folder/'charts.json').unlink()
        with self.assertRaises(FileNotFoundError):
            self.capture(incomplete)
        self.assertNotIn('Можно переключить VPN', self.log.getvalue())
        self.assertEqual(read(self.home,'last_capture')['status'],'failed')

    def test_integrity_and_demo_isolation(self):
        with self.assertRaises(ValueError):
            self.command('offline')
        folder = self.capture()
        self.command('demo')
        self.assertEqual(handoff.latest(self.home),folder)
        (folder/'origins.json').write_text('[]')
        with self.assertRaises(ValueError):
            self.command('offline')

    def test_running_and_tampered_manifest(self):
        folder = self.capture()
        (folder/'manifest.json').write_text('{}')
        with self.assertRaises(ValueError):
            self.command('offline')
        collect.save(self.home,'last_capture',dict(status='running',folder=folder.name))
        with self.assertRaises(ValueError):
            self.command('offline')

    def test_older_rules_need_new_capture(self):
        folder = self.capture()
        state = read(folder,'state')
        state['ruleset'] = 'previous'
        collect.save(folder,'state',state)
        with self.assertRaisesRegex(ValueError,'capture'):
            self.command('offline')

    def test_private_settings(self):
        with patch('builtins.input',side_effect=['localhost','analyst','http','8080','none']):
            self.command('setup')
        with patch.dict(os.environ,{},clear=True):
            handoff.settings(self.home)
            self.assertEqual(os.environ['TRINO_HOST'],'localhost')
            self.assertNotIn('TRINO_PASSWORD',read(self.home,'connection'))

    def test_secret_never_saved(self):
        with patch('builtins.input',side_effect=['db.invalid','test','https','443','basic']):
            self.command('setup')
        with patch.dict(os.environ,{},clear=True), patch('sys.stdin.isatty',return_value=True), \
                patch.object(handoff,'getpass',return_value='dummy'):
            handoff.settings(self.home)
            self.assertEqual(os.environ['TRINO_PASSWORD'],'dummy')
        self.assertNotIn('dummy',(self.home/'connection.json').read_text())
