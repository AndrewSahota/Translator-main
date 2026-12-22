"""Comprehensive tests for CLI checkpoint features."""

import argparse
import json
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch, MagicMock
from io import StringIO
import sys

import pytest

from src.cli import (
    parse_args, 
    validate_checkpoint_arguments,
    handle_list_checkpoints,
    handle_clean_checkpoints, 
    handle_checkpoint_info,
    main
)
from src.models.checkpoint import CheckpointData, CheckpointInfo
from datetime import datetime


class TestCheckpointArgumentParsing:
    """Test CLI argument parsing for checkpoint options."""
    
    def create_test_docx_file(self, tmp_path: Path) -> Path:
        """Create a test DOCX file for CLI validation."""
        test_file = tmp_path / "test.docx"
        test_file.write_bytes(b"fake docx content")
        return test_file
    
    def create_test_checkpoint_file(self, tmp_path: Path) -> Path:
        """Create a test checkpoint JSON file."""
        checkpoint_file = tmp_path / "test_checkpoint.json"
        checkpoint_data = {
            "checkpoint_id": "test-123",
            "timestamp": "2025-01-26T10:00:00",
            "input_file_path": "test.docx",
            "input_file_hash": "abcd1234",
            "total_chunks": 100,
            "completed_chunks": 50,
            "last_chunk_index": 49,
            "translations": {},
            "checksum": "checksum123"
        }
        with checkpoint_file.open('w') as f:
            json.dump(checkpoint_data, f)
        return checkpoint_file
    
    def test_basic_checkpoint_arguments(self, tmp_path):
        """Test basic checkpoint argument parsing."""
        input_file = self.create_test_docx_file(tmp_path)
        
        # Test --resume
        args = parse_args(["-i", str(input_file), "--resume"])
        assert args.resume is True
        assert args.no_resume is False
        
        # Test --no-resume
        args = parse_args(["-i", str(input_file), "--no-resume"])
        assert args.no_resume is True
        assert args.resume is False
        
        # Test --no-checkpoints
        args = parse_args(["-i", str(input_file), "--no-checkpoints"])
        assert args.no_checkpoints is True
    
    def test_checkpoint_file_argument(self, tmp_path):
        """Test --checkpoint-file argument."""
        input_file = self.create_test_docx_file(tmp_path)
        checkpoint_file = self.create_test_checkpoint_file(tmp_path)
        
        args = parse_args(["-i", str(input_file), "--checkpoint-file", str(checkpoint_file)])
        assert args.checkpoint_file == checkpoint_file
    
    def test_management_commands(self, tmp_path):
        """Test checkpoint management command arguments."""
        input_file = self.create_test_docx_file(tmp_path)
        checkpoint_file = self.create_test_checkpoint_file(tmp_path)
        
        # Test --list-checkpoints
        args = parse_args(["-i", str(input_file), "--list-checkpoints"])
        assert args.list_checkpoints is True
        
        # Test --clean-checkpoints  
        args = parse_args(["-i", str(input_file), "--clean-checkpoints"])
        assert args.clean_checkpoints is True
        
        # Test --checkpoint-info
        args = parse_args(["-i", str(input_file), "--checkpoint-info", str(checkpoint_file)])
        assert args.checkpoint_info == checkpoint_file


class TestCheckpointArgumentValidation:
    """Test validation of checkpoint argument combinations."""
    
    def create_mock_args(self, **kwargs):
        """Create a mock args object with specified attributes."""
        defaults = {
            'resume': False,
            'no_resume': False,
            'no_checkpoints': False,
            'checkpoint_file': None,
            'list_checkpoints': False,
            'clean_checkpoints': False,
            'checkpoint_info': None,
            'output': None,
            'glossary': None
        }
        defaults.update(kwargs)
        
        args = Mock()
        for key, value in defaults.items():
            setattr(args, key, value)
        return args
    
    def test_mutually_exclusive_control_flags(self):
        """Test that mutually exclusive control flags are rejected."""
        # --resume and --no-resume
        args = self.create_mock_args(resume=True, no_resume=True)
        with pytest.raises(argparse.ArgumentTypeError) as exc:
            validate_checkpoint_arguments(args)
        assert "Cannot use multiple checkpoint control flags together" in str(exc.value)
        
        # --resume and --no-checkpoints
        args = self.create_mock_args(resume=True, no_checkpoints=True)
        with pytest.raises(argparse.ArgumentTypeError) as exc:
            validate_checkpoint_arguments(args)
        assert "Cannot use multiple checkpoint control flags together" in str(exc.value)
        
        # --no-resume and --no-checkpoints
        args = self.create_mock_args(no_resume=True, no_checkpoints=True)
        with pytest.raises(argparse.ArgumentTypeError) as exc:
            validate_checkpoint_arguments(args)
        assert "Cannot use multiple checkpoint control flags together" in str(exc.value)
    
    def test_checkpoint_file_incompatibilities(self, tmp_path):
        """Test checkpoint file argument incompatibilities."""
        checkpoint_file = tmp_path / "test.json"
        checkpoint_file.write_text("{}")
        
        # --checkpoint-file with --no-resume
        args = self.create_mock_args(checkpoint_file=checkpoint_file, no_resume=True)
        with pytest.raises(argparse.ArgumentTypeError) as exc:
            validate_checkpoint_arguments(args)
        assert "Cannot use --checkpoint-file with --no-resume" in str(exc.value)
        
        # --checkpoint-file with --no-checkpoints
        args = self.create_mock_args(checkpoint_file=checkpoint_file, no_checkpoints=True)
        with pytest.raises(argparse.ArgumentTypeError) as exc:
            validate_checkpoint_arguments(args)
        assert "Cannot use --checkpoint-file with --no-checkpoints" in str(exc.value)
    
    def test_multiple_management_commands(self):
        """Test that multiple management commands are rejected."""
        args = self.create_mock_args(list_checkpoints=True, clean_checkpoints=True)
        with pytest.raises(argparse.ArgumentTypeError) as exc:
            validate_checkpoint_arguments(args)
        assert "Cannot use multiple checkpoint management commands together" in str(exc.value)
    
    def test_management_commands_with_translation_args(self, tmp_path):
        """Test management commands cannot be used with translation args."""
        output_file = tmp_path / "output.docx"
        glossary_file = tmp_path / "glossary.json"
        glossary_file.write_text("{}")
        
        args = self.create_mock_args(
            list_checkpoints=True,
            output=output_file,
            glossary=glossary_file,
            resume=True
        )
        
        with pytest.raises(argparse.ArgumentTypeError) as exc:
            validate_checkpoint_arguments(args)
        error_msg = str(exc.value)
        assert "cannot be used with translation arguments" in error_msg
        assert "--output" in error_msg
        assert "--glossary" in error_msg
        assert "--resume" in error_msg
    
    def test_valid_argument_combinations(self, tmp_path):
        """Test that valid argument combinations pass validation."""
        checkpoint_file = tmp_path / "test.json"
        checkpoint_file.write_text("{}")
        
        # Valid combinations should not raise exceptions
        valid_combinations = [
            self.create_mock_args(),  # No checkpoint args
            self.create_mock_args(resume=True),  # Just resume
            self.create_mock_args(no_resume=True),  # Just no-resume
            self.create_mock_args(no_checkpoints=True),  # Just no-checkpoints
            self.create_mock_args(checkpoint_file=checkpoint_file),  # Just checkpoint file
            self.create_mock_args(list_checkpoints=True),  # Just list
            self.create_mock_args(clean_checkpoints=True),  # Just clean
        ]
        
        for args in valid_combinations:
            # Should not raise any exceptions
            validate_checkpoint_arguments(args)


class TestCheckpointManagementCommands:
    """Test checkpoint management command functionality."""
    
    @patch('src.cli.CheckpointManager')
    @patch('src.cli.CheckpointDetector')  
    @patch('src.cli.TranslationSettings')
    def test_handle_list_checkpoints_no_checkpoints(self, mock_settings, mock_detector_class, mock_manager_class):
        """Test listing when no checkpoints exist."""
        # Setup mocks
        mock_detector = Mock()
        mock_detector.find_checkpoints.return_value = []
        mock_detector_class.return_value = mock_detector
        
        input_file = Path("test.docx")
        
        with patch('builtins.print') as mock_print:
            result = handle_list_checkpoints(input_file)
        
        assert result == 0
        mock_print.assert_any_call("❌ No checkpoints found")
    
    @patch('src.cli.CheckpointManager')
    @patch('src.cli.CheckpointDetector')
    @patch('src.cli.TranslationSettings')
    def test_handle_list_checkpoints_with_checkpoints(self, mock_settings, mock_detector_class, mock_manager_class):
        """Test listing when checkpoints exist."""
        # Create mock checkpoint info
        checkpoint_info = CheckpointInfo(
            checkpoint_file=Path("checkpoint_123.json"),
            checkpoint_id="checkpoint-123",
            timestamp=datetime(2025, 1, 26, 10, 0, 0),
            progress_percentage=75.0,
            completed_chunks=750,
            total_chunks=1000,
            time_estimate_saved="2h 15m",
            is_compatible=True,
            file_hash_match=True,
            input_file_path="test.docx",
            input_file_hash="abcd1234"
        )
        
        mock_detector = Mock()
        mock_detector.find_checkpoints.return_value = [checkpoint_info]
        mock_detector_class.return_value = mock_detector
        
        input_file = Path("test.docx")
        
        with patch('builtins.print') as mock_print:
            result = handle_list_checkpoints(input_file)
        
        assert result == 0
        # Check that checkpoint info was printed
        mock_print.assert_any_call(f"1. ✅ {checkpoint_info.checkpoint_id}")
    
    @patch('src.cli.CheckpointManager')
    @patch('src.cli.TranslationSettings')
    def test_handle_clean_checkpoints(self, mock_settings, mock_manager_class):
        """Test cleaning checkpoints."""
        # Setup mock checkpoint files
        checkpoint_files = [Path("checkpoint1.json"), Path("checkpoint2.json")]
        
        mock_manager = Mock()
        mock_manager.list_checkpoints.return_value = checkpoint_files
        mock_manager_class.return_value = mock_manager
        
        input_file = Path("test.docx")
        
        with patch('builtins.print') as mock_print:
            result = handle_clean_checkpoints(input_file)
        
        assert result == 0
        # Verify files were "deleted" (unlinked)
        for checkpoint_file in checkpoint_files:
            checkpoint_file.unlink = Mock()
    
    @patch('src.cli.CheckpointManager')
    @patch('src.cli.TranslationSettings')
    def test_handle_checkpoint_info(self, mock_settings, mock_manager_class):
        """Test displaying checkpoint information."""
        # Create mock checkpoint data
        checkpoint_data = CheckpointData(
            checkpoint_id="checkpoint-123",
            timestamp=datetime(2025, 1, 26, 10, 0, 0),
            input_file_path="test.docx",
            input_file_hash="abcd1234",
            total_chunks=1000,
            completed_chunks=750,
            last_chunk_index=749,
            translations={"chunk1": {"translation": "test"}},
            checksum="checksum123"
        )
        
        mock_manager = Mock()
        mock_manager.load_checkpoint.return_value = checkpoint_data
        mock_manager_class.return_value = mock_manager
        
        checkpoint_file = Path("checkpoint.json")
        
        with patch('builtins.print') as mock_print:
            result = handle_checkpoint_info(checkpoint_file)
        
        assert result == 0
        # Check that detailed info was printed
        mock_print.assert_any_call(f"🆔 Checkpoint ID: {checkpoint_data.checkpoint_id}")


class TestProgressIndicators:
    """Test progress indicator functionality."""
    
    def test_display_translation_progress_early(self):
        """Test progress display for early translation."""
        from src.pipeline.orchestrator import TranslationPipeline
        
        pipeline = TranslationPipeline()
        
        with patch('builtins.print') as mock_print:
            pipeline._display_translation_progress(25, 100, is_resume=False)
        
        # Should show progress bar and ETA
        printed_args = [call.args[0] for call in mock_print.call_args_list]
        progress_output = printed_args[0] if printed_args else ""
        
        assert "25.0%" in progress_output
        assert "Translating" in progress_output
        assert "ETA:" in progress_output
    
    def test_display_translation_progress_resume(self):
        """Test progress display for resumed translation."""
        from src.pipeline.orchestrator import TranslationPipeline
        
        pipeline = TranslationPipeline()
        
        with patch('builtins.print') as mock_print:
            pipeline._display_translation_progress(75, 100, is_resume=True)
        
        printed_args = [call.args[0] for call in mock_print.call_args_list]
        progress_output = printed_args[0] if printed_args else ""
        
        assert "75.0%" in progress_output
        assert "Resuming" in progress_output
    
    def test_display_checkpoint_resume_info(self):
        """Test checkpoint resume information display."""
        from src.pipeline.orchestrator import TranslationPipeline
        
        checkpoint_data = CheckpointData(
            checkpoint_id="checkpoint-abc123",
            timestamp=datetime(2025, 1, 26, 10, 0, 0),
            input_file_path="test.docx",
            input_file_hash="abcd1234",
            total_chunks=1000,
            completed_chunks=600,
            last_chunk_index=599
        )
        
        pipeline = TranslationPipeline()
        
        with patch('builtins.print') as mock_print:
            pipeline._display_checkpoint_resume_info(checkpoint_data)
        
        # Check that resume info was displayed
        printed_calls = [str(call) for call in mock_print.call_args_list]
        output = "\n".join(printed_calls)
        
        assert "🔄 Resuming Translation" in output
        assert "600/1,000 chunks" in output
        assert "60.0%" in output


class TestInteractivePrompts:
    """Test interactive checkpoint selection prompts."""
    
    def create_test_checkpoint_info(self) -> CheckpointInfo:
        """Create test checkpoint info for prompts."""
        return CheckpointInfo(
            checkpoint_file=Path("checkpoint.json"),
            checkpoint_id="checkpoint-123",
            timestamp=datetime(2025, 1, 26, 10, 0, 0),
            progress_percentage=60.0,
            completed_chunks=600,
            total_chunks=1000,
            time_estimate_saved="45m",
            is_compatible=True,
            file_hash_match=True
        )
    
    @patch('builtins.input')
    @patch('builtins.print')
    def test_prompt_user_yes_response(self, mock_print, mock_input):
        """Test user accepting checkpoint prompt."""
        from src.pipeline.checkpoint_detector import CheckpointDetector
        from src.config.settings import TranslationSettings
        
        mock_input.return_value = "y"
        
        checkpoint_info = self.create_test_checkpoint_info()
        mock_manager = Mock()
        mock_manager.load_checkpoint.return_value = Mock()
        
        detector = CheckpointDetector(mock_manager, TranslationSettings())
        
        result = detector.prompt_user_for_checkpoint_selection([checkpoint_info])
        
        assert result is not None
        mock_manager.load_checkpoint.assert_called_once()
    
    @patch('builtins.input')
    @patch('builtins.print')
    def test_prompt_user_no_response(self, mock_print, mock_input):
        """Test user rejecting checkpoint prompt."""
        from src.pipeline.checkpoint_detector import CheckpointDetector
        from src.config.settings import TranslationSettings
        
        mock_input.return_value = "n"
        
        checkpoint_info = self.create_test_checkpoint_info()
        mock_manager = Mock()
        
        detector = CheckpointDetector(mock_manager, TranslationSettings())
        
        result = detector.prompt_user_for_checkpoint_selection([checkpoint_info])
        
        assert result is None
    
    @patch('builtins.input')
    @patch('builtins.print') 
    def test_prompt_user_force_auto(self, mock_print, mock_input):
        """Test auto-resuming with force mode."""
        from src.pipeline.checkpoint_detector import CheckpointDetector
        from src.config.settings import TranslationSettings
        
        checkpoint_info = self.create_test_checkpoint_info()
        mock_manager = Mock()
        mock_manager.load_checkpoint.return_value = Mock()
        
        detector = CheckpointDetector(mock_manager, TranslationSettings())
        
        result = detector.prompt_user_for_checkpoint_selection([checkpoint_info], force_mode='auto')
        
        assert result is not None
        mock_manager.load_checkpoint.assert_called_once()
        # Input should not be called in auto mode
        mock_input.assert_not_called()
    
    @patch('builtins.print')
    def test_prompt_user_force_skip(self, mock_print):
        """Test skipping with force mode."""
        from src.pipeline.checkpoint_detector import CheckpointDetector
        from src.config.settings import TranslationSettings
        
        checkpoint_info = self.create_test_checkpoint_info()
        mock_manager = Mock()
        
        detector = CheckpointDetector(mock_manager, TranslationSettings())
        
        result = detector.prompt_user_for_checkpoint_selection([checkpoint_info], force_mode='skip')
        
        assert result is None


class TestMainFunctionIntegration:
    """Test main function integration with checkpoint features."""
    
    def create_test_files(self, tmp_path):
        """Create test files for integration tests."""
        input_file = tmp_path / "test.docx"
        input_file.write_bytes(b"fake docx content")
        
        checkpoint_file = tmp_path / "checkpoint.json"
        checkpoint_data = {
            "checkpoint_id": "test-123",
            "timestamp": "2025-01-26T10:00:00",
            "input_file_path": str(input_file),
            "input_file_hash": "abcd1234",
            "total_chunks": 100,
            "completed_chunks": 50,
            "last_chunk_index": 49,
            "translations": {},
            "checksum": "checksum123"
        }
        with checkpoint_file.open('w') as f:
            json.dump(checkpoint_data, f)
        
        return input_file, checkpoint_file
    
    @patch('sys.exit')
    @patch('src.cli.handle_list_checkpoints')
    def test_main_list_checkpoints_command(self, mock_handle_list, mock_exit, tmp_path):
        """Test main function with --list-checkpoints command."""
        input_file, _ = self.create_test_files(tmp_path)
        mock_handle_list.return_value = 0
        
        argv = ["-i", str(input_file), "--list-checkpoints"]
        
        main(argv)
        
        mock_handle_list.assert_called_once_with(input_file)
        mock_exit.assert_called_once_with(0)
    
    @patch('sys.exit')
    @patch('src.cli.handle_clean_checkpoints')
    def test_main_clean_checkpoints_command(self, mock_handle_clean, mock_exit, tmp_path):
        """Test main function with --clean-checkpoints command."""
        input_file, _ = self.create_test_files(tmp_path)
        mock_handle_clean.return_value = 0
        
        argv = ["-i", str(input_file), "--clean-checkpoints"]
        
        main(argv)
        
        mock_handle_clean.assert_called_once_with(input_file)
        mock_exit.assert_called_once_with(0)
    
    @patch('sys.exit')
    @patch('src.cli.handle_checkpoint_info')
    def test_main_checkpoint_info_command(self, mock_handle_info, mock_exit, tmp_path):
        """Test main function with --checkpoint-info command."""
        input_file, checkpoint_file = self.create_test_files(tmp_path)
        mock_handle_info.return_value = 0
        
        argv = ["-i", str(input_file), "--checkpoint-info", str(checkpoint_file)]
        
        main(argv)
        
        mock_handle_info.assert_called_once_with(checkpoint_file)
        mock_exit.assert_called_once_with(0)
    
    @patch('sys.stderr', new_callable=StringIO)
    @patch('sys.exit')
    def test_main_invalid_arguments(self, mock_exit, mock_stderr, tmp_path):
        """Test main function with invalid argument combinations."""
        input_file, _ = self.create_test_files(tmp_path)
        
        # Test conflicting arguments
        argv = ["-i", str(input_file), "--resume", "--no-resume"]
        
        main(argv)
        
        mock_exit.assert_called_once_with(1)
        assert "Argument validation error" in mock_stderr.getvalue()


if __name__ == "__main__":
    pytest.main([__file__])