from io import BytesIO
import json
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch
from werkzeug.datastructures import FileStorage
from backend.uploads import extract_upload, UploadError


class UploadIsolationTests(unittest.TestCase):
    def upload(self):
        """Build a small upload fixture with a filename that should stay out of the worker."""
        return FileStorage(stream=BytesIO(b'%PDF-example'), filename='private-name.pdf')

    def test_timeout_kills_and_reaps_worker_then_releases_capacity(self):
        """Verify a timed-out parser is reaped and releases its slot for another upload."""
        process = Mock()
        process.communicate.side_effect = [subprocess.TimeoutExpired('worker', 10), (b'', b'')]
        with patch('backend.uploads.subprocess.Popen', return_value=process):
            with self.assertRaisesRegex(UploadError, 'too long'):
                extract_upload(self.upload())
        process.kill.assert_called_once()
        self.assertEqual(process.communicate.call_count, 2)
        success = Mock(returncode=0)
        success.communicate.return_value = (b'"Text"', None)
        with patch('backend.uploads.subprocess.Popen', return_value=success):
            self.assertEqual(extract_upload(self.upload()), 'Text')

    def test_real_timeout_targets_the_running_interpreter(self):
        """Confirm timeout cleanup stops the actual interpreter process."""
        launch = subprocess.Popen
        workers = []

        def start_slow_worker(args, **options):
            """Launch a slow child and record its process ID for the timeout probe."""
            # Give a busy runner time to trigger the timeout while the child is still alive.
            probe = 'import os, time; print(os.getpid(), flush=True); time.sleep(30)'
            worker = launch([args[0], '-c', probe], **options)
            workers.append((worker, int(worker.stdout.readline())))
            return worker

        with patch('backend.uploads.subprocess.Popen', side_effect=start_slow_worker), \
             patch('backend.uploads.PARSE_TIMEOUT_SECONDS', 0.05):
            with self.assertRaisesRegex(UploadError, 'too long'):
                extract_upload(self.upload())
        worker, reported_pid = workers[0]
        self.assertEqual(worker.pid, reported_pid)
        self.assertIsNotNone(worker.returncode)

    def test_worker_has_no_app_credentials_or_original_filename(self):
        """Keep app credentials and the original filename outside the parser worker."""
        process = Mock(returncode=0)
        process.communicate.return_value = (json.dumps('Safe text').encode(), None)
        with patch('backend.uploads.subprocess.Popen', return_value=process) as launch:
            self.assertEqual(extract_upload(self.upload()), 'Safe text')
        args, options = launch.call_args
        self.assertEqual(args[0][-1], '.pdf')
        self.assertNotIn('private-name.pdf', args[0])
        expected_keys = {'PYTHONIOENCODING', 'LANG', 'PYTHONPATH'}
        if sys.platform == 'win32':
            expected_keys.update(('SystemRoot', 'SystemDrive'))
        if sys.platform == 'win32' and sys.prefix != sys.base_prefix:
            expected_keys.add('__PYVENV_LAUNCHER__')
            self.assertEqual(options['env']['__PYVENV_LAUNCHER__'], sys.executable)
        self.assertEqual(set(options['env']), expected_keys)
        self.assertEqual(process.communicate.call_args.kwargs['timeout'], 10)

    def test_worker_crash_bad_output_and_unavailable_worker_are_recoverable(self):
        """Handle a crashed parser, invalid output, and a failed launch without locking up uploads."""
        for code, output in [(1, b''), (0, b'not json'), (0, b'{}'), (0, b'x'*160001)]:
            process = Mock(returncode=code)
            process.communicate.return_value = (output, None)
            with patch('backend.uploads.subprocess.Popen', return_value=process):
                self.assertIsNone(extract_upload(self.upload()))
        with patch('backend.uploads.subprocess.Popen', side_effect=OSError('no process')):
            with self.assertRaises(UploadError) as raised:
                extract_upload(self.upload())
            self.assertEqual(raised.exception.status, 503)

    def test_busy_worker_pool_rejects_without_spawning(self):
        """Reject new parsing work without starting a child when all slots are occupied."""
        with patch('backend.uploads._PARSER_SLOTS') as slots, patch('backend.uploads.subprocess.Popen') as launch:
            slots.acquire.return_value = False
            with self.assertRaises(UploadError) as raised:
                extract_upload(self.upload())
            self.assertEqual(raised.exception.status, 503)
            launch.assert_not_called()
            slots.release.assert_not_called()

    @unittest.skipIf(sys.platform == "win32", "POSIX resource limits")
    def test_platform_limits_apply_cpu_and_linux_memory_cap(self):
        """Apply processor limits on supported platforms and the memory cap on Linux."""
        import resource
        from backend.upload_parser import apply_limits
        for platform in ('linux', 'darwin'):
            with patch('backend.upload_parser.sys.platform', platform), patch('resource.getrlimit', return_value=(resource.RLIM_INFINITY, resource.RLIM_INFINITY)), patch('resource.setrlimit') as setter:
                apply_limits()
                setter.assert_any_call(resource.RLIMIT_CPU, (5, 5))
                if platform == 'linux':
                    setter.assert_any_call(resource.RLIMIT_AS, (512*1024*1024, 512*1024*1024))
                else:
                    self.assertEqual(setter.call_count, 1)

    @unittest.skipUnless(sys.platform == "win32", "Windows job object limits")
    def test_windows_worker_has_cpu_and_memory_limits(self):
        """Check the Windows processor and memory limits on the parser worker."""
        probe = """
import json
import win32job
from backend.upload_parser import apply_limits
apply_limits()
limits = win32job.QueryInformationJobObject(None, win32job.JobObjectExtendedLimitInformation)
basic = limits['BasicLimitInformation']
print(json.dumps([basic['PerProcessUserTimeLimit'], limits['ProcessMemoryLimit']]))
"""
        output = subprocess.check_output([sys.executable, "-c", probe], timeout=30)
        self.assertEqual(json.loads(output), [5 * 10_000_000, 512 * 1024 * 1024])
