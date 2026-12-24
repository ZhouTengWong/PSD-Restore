"""No live AE session, user preferences or actual recycling required."""
from __future__ import annotations

import ctypes as C
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from psd_ae_parity import panel_windows as win


class TestProcess(unittest.TestCase):
    def test_only_a_real_ancestor_is_accepted(self):
        rows = {1: (0, 'AfterFX.exe'), 2: (3, 'pythonw.exe'), 3: (4, 'cmd.exe'),
                4: (5, 'CEPHtmlEngine.exe'), 5: (6, 'AFTERFX.EXE')}
        with mock.patch.object(win, '_processes', return_value=rows), mock.patch('os.getpid', return_value=2):
            self.assertEqual(win.ae_pid(), 5)
            rows[4] = (3, 'CEPHtmlEngine.exe')
            self.assertIsNone(win.ae_pid())  # cycle; not the unrelated PID 1
            del rows[4]
            self.assertIsNone(win.ae_pid())

    def test_no_process_lookup_is_not_success(self):
        with mock.patch.object(win, '_processes', side_effect=PermissionError):
            self.assertIsNone(win.ae_pid())
        for pid in (0, None, -1, 2**32, True):
            self.assertFalse(win.wait_for_exit(pid))

    def test_exit_handle_and_status(self):
        def query(handle, flags, buf, size):
            buf.value = name
            return True

        def status(handle, output):
            output._obj.value = exitcode
            return True

        functions = dict(QueryFullProcessImageNameW=query, GetCurrentProcess=lambda: 10,
                         WaitForSingleObject=lambda h, ms: result, GetExitCodeProcess=status)
        with mock.patch.object(win, '_fn', side_effect=lambda k, n, *_: functions[n]), \
             mock.patch.object(win, '_created', side_effect=lambda k, h: h):
            result, exitcode, name = 0, 0, r'C:\Host\AfterFX.exe'
            self.assertTrue(win._wait(None, 5))
            self.assertFalse(win._wait(None, 11))  # PID reused
            exitcode = 0xC0000005
            self.assertFalse(win._wait(None, 5))
            result, exitcode = 0xffffffff, 0
            self.assertFalse(win._wait(None, 5))
            result, name = 0, 'CEPHtmlEngine.exe'
            self.assertFalse(win._wait(None, 5))


class TestMRU(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        env = mock.patch.dict(os.environ, {'APPDATA': scratch.name})
        env.start()
        self.addCleanup(env.stop)
        self.prefs = Path(scratch.name) / 'Adobe' / 'After Effects' / '27.0' / 'Adobe After Effects 27.0 设置.txt'

    def test_folded_chinese_paths_and_multiple_versions(self):
        self.prefs.parent.mkdir(parents=True)
        self.prefs.write_bytes((
            '["Most Recently Used (MRU) Search v2"]\r\n'
            '\t"MRU Project Path ID # 0, File Path" = "D:\\Art\\"E4B8\\\r\n'
            '\t\tADE69687"\\test."\\\r\n'
            '\t\t"aep"\r\n'
            '\t"MRU Project Path ID # 0, Last Opened" = "ignored"\r\n'
            '\t"MRU Project Path ID # 1, File Path" = "D:\\普通 文件.aep"\r\n'
        ).encode('utf-8-sig'))
        other = self.prefs.parents[1] / '26.0' / 'Adobe After Effects 26.0 Prefs.txt'
        other.parent.mkdir()
        other.write_bytes(r'"MRU Project Path ID # 0, File Path" = "C:\Draft.aep"'.encode('utf-16'))
        self.assertEqual(win.recent_projects(), {Path(r'D:\Art\中文\test.aep'), Path(r'D:\普通 文件.aep'),
                                                  Path(r'C:\Draft.aep')})

    def test_unavailable_corrupt_and_empty_are_distinct(self):
        self.assertIsNone(win.recent_projects())
        self.prefs.parent.mkdir(parents=True)
        for contents in (b'', b'\xff', b'"MRU Project Path ID # 1, File Path" = "C:\\unfinished',
                         b'"MRU Project Path ID # 1, File Path" = "relative.aep"'):
            self.prefs.write_bytes(contents)
            self.assertIsNone(win.recent_projects())
        self.prefs.write_bytes(b'"Number of Project Menu Entries" = 0')
        self.assertEqual(win.recent_projects(), set())
        with mock.patch.object(Path, 'read_bytes', side_effect=PermissionError):
            self.assertIsNone(win.recent_projects())


class TestRecycle(unittest.TestCase):
    def test_rejects_unsafe_input_before_shell_call(self):
        with mock.patch.object(win, '_shell_recycle') as call:
            for invalid in (Path('relative'), Path.cwd().parent.anchor, Path(__file__)):
                with self.assertRaises(OSError):
                    win.recycle(Path(invalid))
            call.assert_not_called()

    @unittest.skipUnless(os.name == 'nt', 'Windows drive check')
    def test_cancel_or_noop_never_falls_back_to_removal(self):
        with TemporaryDirectory() as scratch:
            path = Path(scratch)
            sentinel = path / 'keep.txt'
            sentinel.write_text('keep')
            for error in (PermissionError, None):
                with mock.patch.object(win, '_shell_recycle', side_effect=error) as call:
                    with self.assertRaises(OSError):
                        win.recycle(path)
                    call.assert_called_once_with(path)
                self.assertEqual(sentinel.read_text(), 'keep')


if __name__ == '__main__':
    unittest.main()
