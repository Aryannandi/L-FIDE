"""Tests for rotating file logging and processor-status logging."""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import unittest
from logging.handlers import RotatingFileHandler
from pathlib import Path

import src.logging_config as logging_config
from src import engine


class _LoggingResetMixin(unittest.TestCase):
    """Snapshot root logger state and restore it after each test."""

    def setUp(self) -> None:
        root = logging.getLogger()
        self._saved_handlers = list(root.handlers)
        self._saved_level = root.level
        self._saved_configured = logging_config._CONFIGURED
        self._saved_log_dir_env = os.environ.get("LFDIE_LOG_DIR")

    def tearDown(self) -> None:
        root = logging.getLogger()
        for handler in list(root.handlers):
            root.removeHandler(handler)
            try:
                handler.close()
            except Exception:  # noqa: BLE001
                pass
        for handler in self._saved_handlers:
            root.addHandler(handler)
        root.setLevel(self._saved_level)
        logging_config._CONFIGURED = self._saved_configured
        if self._saved_log_dir_env is None:
            os.environ.pop("LFDIE_LOG_DIR", None)
        else:
            os.environ["LFDIE_LOG_DIR"] = self._saved_log_dir_env

    def _clear_root_handlers(self) -> None:
        root = logging.getLogger()
        for handler in list(root.handlers):
            root.removeHandler(handler)
            try:
                handler.close()
            except Exception:  # noqa: BLE001
                pass


class TestRotatingFileLogging(_LoggingResetMixin):
    def test_configure_logging_adds_rotating_file_handler_alongside_console(self) -> None:
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        saved_cwd = os.getcwd()
        os.chdir(tmp)
        self.addCleanup(os.chdir, saved_cwd)
        os.environ.pop("LFDIE_LOG_DIR", None)

        self._clear_root_handlers()
        logging_config._CONFIGURED = False

        try:
            logging_config.configure_logging()
            root = logging.getLogger()

            # Rotating file handler: logs/lfdie.log, maxBytes=2_000_000, backupCount=3
            file_handlers = [
                h for h in root.handlers if isinstance(h, RotatingFileHandler)
            ]
            self.assertEqual(len(file_handlers), 1)
            file_handler = file_handlers[0]
            self.assertEqual(file_handler.maxBytes, 2_000_000)
            self.assertEqual(file_handler.backupCount, 3)

            log_path = Path(file_handler.baseFilename)
            self.assertEqual(log_path.name, "lfdie.log")
            self.assertEqual(log_path.parent.name, "logs")
            self.assertEqual(log_path.parent, Path(tmp) / "logs")
            # logs/ directory created automatically
            self.assertTrue(log_path.parent.is_dir())
            # default log path is logs/lfdie.log relative to CWD
            self.assertEqual(log_path, Path(tmp) / "logs" / "lfdie.log")

            # console logging still present alongside the file handler
            console_handlers = [
                h
                for h in root.handlers
                if isinstance(h, logging.StreamHandler)
                and not isinstance(h, RotatingFileHandler)
            ]
            self.assertTrue(console_handlers)

            # emitted records land in the file
            logger = logging.getLogger("lfdie.test.logging")
            logger.info("rotating file logging smoke test message")
            for handler in root.handlers:
                handler.flush()
            self.assertTrue(log_path.exists())
            content = log_path.read_text(encoding="utf-8")
            self.assertIn("rotating file logging smoke test message", content)
            self.assertIn("INFO", content)
            self.assertIn("lfdie.test.logging", content)
        finally:
            self._clear_root_handlers()

    def test_configure_logging_only_once(self) -> None:
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        os.environ["LFDIE_LOG_DIR"] = tmp
        self._clear_root_handlers()
        logging_config._CONFIGURED = False

        logging_config.configure_logging()
        handler_count = len(logging.getLogger().handlers)
        logging_config.configure_logging()
        self.assertEqual(len(logging.getLogger().handlers), handler_count)

    def test_log_dir_created_automatically(self) -> None:
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        nested = os.path.join(tmp, "a", "b", "logs_out")
        os.environ["LFDIE_LOG_DIR"] = nested
        self._clear_root_handlers()
        logging_config._CONFIGURED = False

        try:
            logging_config.configure_logging()
            self.assertTrue(os.path.isdir(nested))
            self.assertTrue(
                any(
                    isinstance(h, RotatingFileHandler)
                    for h in logging.getLogger().handlers
                )
            )
        finally:
            self._clear_root_handlers()


class TestProcessorStatusLogging(unittest.TestCase):
    def test_succeeded_logged_at_info_with_duration(self) -> None:
        status: dict = {}
        with self.assertLogs("src.engine", level="INFO") as captured:
            engine._run_processor(status, "metadata", lambda: {"ok": True})
        self.assertEqual(status["metadata"]["status"], "succeeded")
        self.assertIsInstance(status["metadata"]["duration_ms"], float)
        self.assertTrue(
            any(
                "metadata" in msg
                and "succeeded" in msg
                and "ms" in msg
                and msg.startswith("INFO")
                for msg in captured.output
            ),
            captured.output,
        )

    def test_failed_logged_at_warning_with_duration(self) -> None:
        status: dict = {}

        def boom():
            raise RuntimeError("nope")

        with self.assertLogs("src.engine", level="WARNING") as captured:
            result = engine._run_processor(status, "ela", boom)
        self.assertIsNone(result)
        self.assertEqual(status["ela"]["status"], "failed")
        self.assertTrue(
            any(
                "ela" in msg
                and "failed" in msg
                and "ms" in msg
                and msg.startswith("WARNING")
                for msg in captured.output
            ),
            captured.output,
        )

    def test_skipped_logged_at_info_with_duration(self) -> None:
        status: dict = {}
        with self.assertLogs("src.engine", level="INFO") as captured:
            engine._mark_skipped(status, "pdf")
        self.assertEqual(status["pdf"]["status"], "skipped")
        self.assertEqual(status["pdf"]["duration_ms"], 0.0)
        self.assertTrue(
            any(
                "pdf" in msg
                and "skipped" in msg
                and "ms" in msg
                and msg.startswith("INFO")
                for msg in captured.output
            ),
            captured.output,
        )


if __name__ == "__main__":
    unittest.main()
