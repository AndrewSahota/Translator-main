"""Command-line interface for the translator pipeline."""
from __future__ import annotations

import argparse
import io
import json
import logging
import sys
from pathlib import Path
from typing import Iterable, Mapping, Optional

# ── Windows UTF-8 fix ──────────────────────────────────────────────────────────
# The default Windows console codepage (cp1252) cannot encode emoji characters
# used throughout the pipeline's progress output. Reconfigure stdout/stderr to
# use UTF-8 so those print() calls never raise a UnicodeEncodeError.
if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
if sys.stderr.encoding and sys.stderr.encoding.lower() not in ("utf-8", "utf8"):
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
# ──────────────────────────────────────────────────────────────────────────────

from src.config import build_translation_pipeline
from src.pipeline import TranslationPipeline
from src.utils.logging import get_logger


LOG_LEVEL_NAMES = {
    name: value for name, value in logging._nameToLevel.items() if isinstance(value, int)
}


def _log_level_value(value: str) -> str:
    level_name = value.upper()
    if level_name not in LOG_LEVEL_NAMES:
        valid = ", ".join(sorted(LOG_LEVEL_NAMES))
        raise argparse.ArgumentTypeError(f"Invalid log level '{value}'. Choose from: {valid}")
    return level_name


def _validate_docx_file(value: str) -> Path:
    """Validate that the input file exists and has .docx extension."""
    path = Path(value)
    
    # Check if file exists
    if not path.exists():
        raise argparse.ArgumentTypeError(f"Input file '{value}' does not exist.")
    
    # Check if it's a file (not a directory)
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"Input path '{value}' is not a file.")
    
    # Check file extension
    if path.suffix.lower() != '.docx':
        raise argparse.ArgumentTypeError(f"Input file '{value}' must have .docx extension.")
    
    return path


def _validate_json_file(value: str) -> Path:
    """Validate that the glossary file exists and has .json extension."""
    path = Path(value)
    
    # Check if file exists
    if not path.exists():
        raise argparse.ArgumentTypeError(f"Glossary file '{value}' does not exist.")
    
    # Check if it's a file (not a directory)
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"Glossary path '{value}' is not a file.")
    
    # Check file extension
    if path.suffix.lower() != '.json':
        raise argparse.ArgumentTypeError(f"Glossary file '{value}' must have .json extension.")
    
    return path


def _validate_checkpoint_file(value: str) -> Path:
    """Validate that the checkpoint file exists and has .json extension."""
    path = Path(value)
    
    # Check if file exists
    if not path.exists():
        raise argparse.ArgumentTypeError(f"Checkpoint file '{value}' does not exist.")
    
    # Check if it's a file (not a directory)
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"Checkpoint path '{value}' is not a file.")
    
    # Check file extension
    if path.suffix.lower() != '.json':
        raise argparse.ArgumentTypeError(f"Checkpoint file '{value}' must have .json extension.")
    
    return path


def parse_args(argv: Optional[Iterable[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the DOCX translation pipeline end-to-end.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    
    # Core arguments
    parser.add_argument(
        "--input",
        "-i",
        required=True,
        type=_validate_docx_file,
        help="Path to the input DOCX document that should be translated.",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        help="Optional path where the translated DOCX should be saved.",
    )
    parser.add_argument(
        "--glossary",
        "-g",
        type=_validate_json_file,
        help="Optional JSON file mapping source phrases to preferred translations.",
    )
    parser.add_argument(
        "--log-level",
        "-l",
        type=_log_level_value,
        default="INFO",
        help="Console log verbosity (default: INFO).",
    )
    
    # Checkpoint control arguments
    checkpoint_group = parser.add_argument_group('Checkpoint Options',
        'Control checkpoint behavior and resume functionality')
    
    checkpoint_group.add_argument(
        "--resume",
        action="store_true",
        help="Force resume from available checkpoints (skip user prompt)",
    )
    checkpoint_group.add_argument(
        "--no-resume",
        action="store_true",
        help="Force start fresh, ignore any existing checkpoints",
    )
    checkpoint_group.add_argument(
        "--no-checkpoints",
        action="store_true",
        help="Disable checkpoint creation entirely",
    )
    checkpoint_group.add_argument(
        "--checkpoint-file",
        type=_validate_checkpoint_file,
        help="Resume from specific checkpoint file",
    )
    
    # Checkpoint management commands
    mgmt_group = parser.add_argument_group('Checkpoint Management',
        'Commands to manage existing checkpoints')
    
    mgmt_group.add_argument(
        "--list-checkpoints",
        action="store_true",
        help="List available checkpoints for input file and exit",
    )
    mgmt_group.add_argument(
        "--clean-checkpoints",
        action="store_true",
        help="Clean old checkpoints for input file and exit",
    )
    mgmt_group.add_argument(
        "--checkpoint-info",
        type=_validate_checkpoint_file,
        help="Show detailed info about specific checkpoint file and exit",
    )
    
    return parser.parse_args(argv)


def configure_logging(level_name: str) -> int:
    level = LOG_LEVEL_NAMES[level_name]
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        logging.basicConfig(level=level)
    root_logger.setLevel(level)
    for handler in root_logger.handlers:
        handler.setLevel(level)

    # Ensure project loggers honour the configured level.
    primary_logger = get_logger()
    primary_logger.setLevel(level)
    for handler in primary_logger.handlers:
        handler.setLevel(level)

    for logger_obj in logging.root.manager.loggerDict.values():
        if isinstance(logger_obj, logging.Logger):
            logger_obj.setLevel(level)
            for handler in logger_obj.handlers:
                handler.setLevel(level)

    return level


def validate_checkpoint_arguments(args: argparse.Namespace) -> None:
    """Validate that checkpoint arguments are compatible with each other."""
    errors = []
    
    # Mutually exclusive checkpoint control flags
    control_flags = [
        ('--resume', args.resume),
        ('--no-resume', args.no_resume),
        ('--no-checkpoints', args.no_checkpoints)
    ]
    active_control_flags = [name for name, active in control_flags if active]
    
    if len(active_control_flags) > 1:
        errors.append(f"Cannot use multiple checkpoint control flags together: {', '.join(active_control_flags)}")
    
    # --checkpoint-file requires resume-compatible mode
    if args.checkpoint_file:
        if args.no_resume:
            errors.append("Cannot use --checkpoint-file with --no-resume (file resume requires resume mode)")
        if args.no_checkpoints:
            errors.append("Cannot use --checkpoint-file with --no-checkpoints (file resume requires checkpoints enabled)")
    
    # Management commands validation
    mgmt_commands = [
        ('--list-checkpoints', args.list_checkpoints),
        ('--clean-checkpoints', args.clean_checkpoints),
        ('--checkpoint-info', bool(args.checkpoint_info))
    ]
    active_mgmt_commands = [name for name, active in mgmt_commands if active]
    
    if len(active_mgmt_commands) > 1:
        errors.append(f"Cannot use multiple checkpoint management commands together: {', '.join(active_mgmt_commands)}")
    
    # Management commands should not be used with translation arguments
    if any(active_mgmt_commands):
        conflicting_args = []
        if args.output:
            conflicting_args.append("--output")
        if args.glossary:
            conflicting_args.append("--glossary")
        if args.resume:
            conflicting_args.append("--resume")
        if args.no_resume:
            conflicting_args.append("--no-resume")
        if args.no_checkpoints:
            conflicting_args.append("--no-checkpoints")
        if args.checkpoint_file:
            conflicting_args.append("--checkpoint-file")
        
        if conflicting_args:
            errors.append(
                f"Checkpoint management commands ({', '.join(active_mgmt_commands)}) "
                f"cannot be used with translation arguments: {', '.join(conflicting_args)}"
            )
    
    # Logical validation: ensure necessary files exist for operations
    if args.checkpoint_file and not args.checkpoint_file.exists():
        errors.append(f"Specified checkpoint file does not exist: {args.checkpoint_file}")
    
    if errors:
        error_msg = "Checkpoint argument validation failed:\n" + "\n".join(f"  • {error}" for error in errors)
        raise argparse.ArgumentTypeError(error_msg)


def handle_list_checkpoints(input_file: Path) -> int:
    """List all available checkpoints for a file."""
    try:
        from src.config.settings import TranslationSettings
        from src.pipeline.checkpoint_manager import CheckpointManager
        from src.pipeline.checkpoint_detector import CheckpointDetector
        
        settings = TranslationSettings()
        checkpoint_manager = CheckpointManager(settings)
        detector = CheckpointDetector(checkpoint_manager, settings)
        
        print(f"\n📋 Checkpoints for {input_file.name}:")
        print("=" * 60)
        
        checkpoints = detector.find_checkpoints(str(input_file))
        
        if not checkpoints:
            print("❌ No checkpoints found")
            return 0
        
        for i, checkpoint in enumerate(checkpoints, 1):
            status_icon = "✅" if checkpoint.is_compatible and checkpoint.file_hash_match else "⚠️"
            print(f"\n{i}. {status_icon} {checkpoint.checkpoint_id}")
            print(f"   📅 Created: {checkpoint.format_timestamp_display()}")
            print(f"   📊 Progress: {checkpoint.format_progress_display()}")
            print(f"   📁 File: {checkpoint.checkpoint_file.name}")
            
            if checkpoint.time_estimate_saved:
                print(f"   ⏱️  Time Saved: ~{checkpoint.time_estimate_saved}")
            
            if not checkpoint.file_hash_match:
                print(f"   ⚠️  Warning: File may have been modified since checkpoint")
        
        return 0
        
    except Exception as e:
        print(f"❌ Error listing checkpoints: {e}")
        return 1


def handle_clean_checkpoints(input_file: Path) -> int:
    """Clean old checkpoints for a file."""
    try:
        from src.config.settings import TranslationSettings
        from src.pipeline.checkpoint_manager import CheckpointManager
        
        settings = TranslationSettings()
        checkpoint_manager = CheckpointManager(settings)
        
        checkpoints = checkpoint_manager.list_checkpoints(str(input_file))
        
        if not checkpoints:
            print(f"❌ No checkpoints found for {input_file.name}")
            return 0
        
        print(f"\n🧹 Cleaning checkpoints for {input_file.name}:")
        print("=" * 50)
        
        removed_count = 0
        for checkpoint_file in checkpoints:
            try:
                checkpoint_file.unlink()
                print(f"✅ Removed: {checkpoint_file.name}")
                removed_count += 1
            except Exception as e:
                print(f"❌ Failed to remove {checkpoint_file.name}: {e}")
        
        if removed_count > 0:
            print(f"\n🎉 Successfully removed {removed_count} checkpoint(s)")
        
        return 0
        
    except Exception as e:
        print(f"❌ Error cleaning checkpoints: {e}")
        return 1


def handle_checkpoint_info(checkpoint_file: Path) -> int:
    """Show detailed information about a checkpoint."""
    try:
        from src.config.settings import TranslationSettings
        from src.pipeline.checkpoint_manager import CheckpointManager
        
        settings = TranslationSettings()
        checkpoint_manager = CheckpointManager(settings)
        
        checkpoint_data = checkpoint_manager.load_checkpoint(checkpoint_file)
        
        print(f"\n📄 Checkpoint Information: {checkpoint_file.name}")
        print("=" * 70)
        
        print(f"🆔 Checkpoint ID: {checkpoint_data.checkpoint_id}")
        print(f"📅 Created: {checkpoint_data.timestamp.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"📁 Input File: {checkpoint_data.input_file_path}")
        print(f"🔐 File Hash: {checkpoint_data.input_file_hash[:16]}...")
        
        print(f"\n📊 Progress Information:")
        print(f"   Total Chunks: {checkpoint_data.total_chunks:,}")
        print(f"   Completed Chunks: {checkpoint_data.completed_chunks:,}")
        print(f"   Remaining Chunks: {checkpoint_data.get_remaining_chunks():,}")
        print(f"   Progress: {checkpoint_data.get_progress_percentage():.1f}%")
        print(f"   Last Chunk Index: {checkpoint_data.last_chunk_index}")
        
        print(f"\n💾 Cache Information:")
        print(f"   Cached Translations: {len(checkpoint_data.translations):,}")
        
        if checkpoint_data.glossary_path:
            print(f"   Glossary: {checkpoint_data.glossary_path}")
        else:
            print(f"   Glossary: None")
        
        print(f"\n🔧 Technical Information:")
        print(f"   Checksum: {checkpoint_data.checksum[:16]}...")
        print(f"   Integrity: {'✅ Valid' if checkpoint_data.verify_integrity() else '❌ Invalid'}")
        print(f"   Complete: {'✅ Yes' if checkpoint_data.is_complete() else '❌ No'}")
        
        # Estimate time and cost saved
        if checkpoint_data.completed_chunks > 0:
            time_seconds = checkpoint_data.completed_chunks * 3  # ~3 seconds per chunk
            if time_seconds >= 3600:
                time_display = f"{time_seconds // 3600}h {(time_seconds % 3600) // 60}m"
            elif time_seconds >= 60:
                time_display = f"{time_seconds // 60}m {time_seconds % 60}s"
            else:
                time_display = f"{time_seconds}s"
            
            cost_saved = checkpoint_data.completed_chunks * 0.003  # ~$0.003 per chunk estimate
            
            print(f"\n💰 Estimated Savings:")
            print(f"   Time Saved: ~{time_display}")
            print(f"   Cost Saved: ~${cost_saved:.2f}")
        
        return 0
        
    except Exception as e:
        print(f"❌ Error reading checkpoint: {e}")
        return 1


def load_glossary(glossary_path: Path) -> Mapping[str, str]:
    try:
        with glossary_path.open("r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Glossary file {glossary_path} is not valid JSON") from exc

    if not isinstance(raw, dict):
        raise ValueError(f"Glossary file {glossary_path} must contain a JSON object")

    glossary: dict[str, str] = {}
    for key, value in raw.items():
        glossary[str(key)] = str(value)
    return glossary


def build_pipeline() -> TranslationPipeline:
    """Factory indirection for easier testing/mocking."""
    return build_translation_pipeline()


def main(argv: Optional[Iterable[str]] = None) -> Path:
    args = parse_args(argv)
    
    # Validate argument combinations
    try:
        validate_checkpoint_arguments(args)
    except argparse.ArgumentTypeError as e:
        print(f"❌ Argument validation error: {e}", file=sys.stderr)
        sys.exit(1)
    
    configure_logging(args.log_level)
    
    # Handle checkpoint management commands first (these exit early)
    if args.list_checkpoints:
        sys.exit(handle_list_checkpoints(args.input))
    
    if args.clean_checkpoints:
        sys.exit(handle_clean_checkpoints(args.input))
    
    if args.checkpoint_info:
        sys.exit(handle_checkpoint_info(args.checkpoint_info))
    
    # Regular translation pipeline execution
    glossary: Optional[Mapping[str, str]] = None
    if args.glossary:
        glossary = load_glossary(args.glossary)

    # If output is a directory, auto-derive a filename from the input stem
    output: Optional[Path] = args.output
    if output is not None and output.is_dir():
        derived_name = args.input.stem + "_translated.docx"
        output = output / derived_name
        print(f"  📁 Output directory detected — saving as: {output}")

    # Build pipeline with checkpoint behavior configuration
    pipeline = build_pipeline()

    # Configure checkpoint behavior based on CLI args
    checkpoint_config = {
        'force_resume': args.resume,
        'force_no_resume': args.no_resume,
        'disable_checkpoints': args.no_checkpoints,
        'specific_checkpoint_file': args.checkpoint_file
    }

    # Pass checkpoint configuration to pipeline if available
    if hasattr(pipeline, 'set_checkpoint_behavior'):
        pipeline.set_checkpoint_behavior(**checkpoint_config)

    output_path = pipeline.run(args.input, output, glossary, checkpoint_config=checkpoint_config)

    print(output_path)
    return output_path


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as exc:  # pragma: no cover - top-level CLI safeguard
        logging.getLogger("translator.cli").error("Translation failed: %s", exc)
        raise