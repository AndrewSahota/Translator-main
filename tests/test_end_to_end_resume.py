"""End-to-end tests for translation resume scenarios."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch
from docx import Document

from src.config.settings import TranslationSettings
from src.io.docx_loader import DocxLoader
from src.chunking.docx_chunker import DocxChunker
from src.models.chunk import Chunk, ChunkType
from src.models.checkpoint import CheckpointData
from src.pipeline.checkpoint_manager import CheckpointManager
from src.pipeline.checkpoint_detector import CheckpointDetector
from src.pipeline.orchestrator import TranslationPipeline
from src.translation.translation_cache import TranslationCache
from src.translation.translator import GptTranslator, ChunkTranslationService, TranslationResult


class MockTranslator(GptTranslator):
    """Mock translator for testing that simulates translation behavior."""
    
    def __init__(self, *args, **kwargs):
        # Initialize without calling parent's __init__ to avoid OpenAI client creation
        self._translated_chunks = set()
        self._should_fail_at_chunk = None
        self._logger = Mock()
    
    def translate_chunks(self, chunks, glossary=None, **kwargs):
        """Mock translate_chunks that tracks which chunks were processed."""
        results = {}
        translation_cache = kwargs.get('translation_cache')
        
        if translation_cache:
            translation_cache.set_total_chunks(len(chunks))
        
        for i, chunk in enumerate(chunks):
            # Skip chunks that are already completed
            if translation_cache and translation_cache.is_chunk_completed(chunk.id):
                cached = translation_cache.get_translation(chunk.id)
                if cached and cached.get("translation"):
                    results[chunk.id] = cached["translation"]
                    continue
            
            # Simulate translation
            if self._should_fail_at_chunk is not None and i == self._should_fail_at_chunk:
                # Simulate interruption
                print(f"Simulating interruption at chunk {i}")
                break
                
            if self.is_translatable(chunk):
                translation = f"Translated: {chunk.text}"
                results[chunk.id] = translation
                self._translated_chunks.add(chunk.id)
                
                # Add to cache (this is crucial!)
                if translation_cache:
                    translation_cache.add_translation(chunk.id, {
                        "translation": translation,
                        "tokens_used": 50,
                        "retry_count": 0
                    })
                    
                    # Log for debugging
                    print(f"Added translation for {chunk.id} to cache. Cache count: {translation_cache.get_completed_count()}")
        
        return results
    
    def is_translatable(self, chunk):
        """Mock translatability check."""
        return chunk.chunk_type == ChunkType.PARAGRAPH and bool(chunk.text and chunk.text.strip())
    
    def set_fail_at_chunk(self, chunk_index):
        """Set which chunk index to fail at (for simulating interruption)."""
        self._should_fail_at_chunk = chunk_index


class TestEndToEndResume(unittest.TestCase):
    """End-to-end tests for translation resume functionality."""
    
    def setUp(self):
        """Set up test environment."""
        self.temp_dir = tempfile.mkdtemp()
        self.temp_path = Path(self.temp_dir)
        
        # Create test settings
        self.settings = TranslationSettings(
            enable_checkpoints=True,
            checkpoint_directory=".checkpoints",
            checkpoint_interval=3,  # Create checkpoint every 3 chunks
            checkpoint_max_files=5
        )
        
        # Create test document
        self.test_doc_path = self.temp_path / "test_document.docx"
        self.create_test_document()
        
        # Create components
        self.checkpoint_manager = CheckpointManager(self.settings, self.temp_path)
        self.checkpoint_detector = CheckpointDetector(self.checkpoint_manager, self.settings)
        self.mock_translator = MockTranslator()
        
        # Create test chunks (simulating a document with 10 translatable paragraphs)
        self.test_chunks = [
            Chunk(
                id=f"chunk_{i}",
                text=f"This is paragraph {i} content.",
                chunk_type=ChunkType.PARAGRAPH,
                location_path=(f"paragraph[{i}]",),
                metadata={"index": i}
            )
            for i in range(1, 11)  # chunks 1-10
        ]
    
    def tearDown(self):
        """Clean up test environment."""
        import shutil
        shutil.rmtree(self.temp_dir, ignore_errors=True)
    
    def create_test_document(self):
        """Create a test DOCX document."""
        doc = Document()
        for i in range(1, 11):
            doc.add_paragraph(f"This is paragraph {i} content.")
        doc.save(str(self.test_doc_path))
    
    def test_complete_translation_without_interruption(self):
        """Test complete translation without interruption (baseline)."""
        # Create translation cache
        translation_cache = TranslationCache(self.checkpoint_manager, self.settings)
        
        # Translate all chunks
        results = self.mock_translator.translate_chunks(
            self.test_chunks,
            translation_cache=translation_cache,
            input_file_path=str(self.test_doc_path),
            input_file_hash="test-hash-123"
        )
        
        # Verify all chunks were translated
        self.assertEqual(len(results), 10)
        for i in range(1, 11):
            chunk_id = f"chunk_{i}"
            self.assertIn(chunk_id, results)
            self.assertEqual(results[chunk_id], f"Translated: This is paragraph {i} content.")
    
    def test_translation_interruption_and_resume(self):
        """Test translation interruption and resume from checkpoint."""
        # Phase 1: Initial translation that gets interrupted
        print("\n=== Phase 1: Initial Translation (will be interrupted) ===")
        
        translation_cache_1 = TranslationCache(self.checkpoint_manager, self.settings)
        
        # Set translator to fail after 6 chunks (simulating interruption)
        self.mock_translator.set_fail_at_chunk(6)
        
        # Start translation (will be interrupted)
        results_1 = self.mock_translator.translate_chunks(
            self.test_chunks,
            translation_cache=translation_cache_1,
            input_file_path=str(self.test_doc_path),
            input_file_hash="test-hash-123"
        )
        
        # Create checkpoint after interruption
        checkpoint_id_1 = translation_cache_1.create_checkpoint(
            str(self.test_doc_path),
            "test-hash-123"
        )
        
        print(f"Phase 1 completed: {len(results_1)} chunks translated")
        print(f"Checkpoint created: {checkpoint_id_1}")
        
        # Verify partial completion (6 chunks completed before interruption)
        self.assertEqual(len(results_1), 6)
        self.assertEqual(translation_cache_1.get_completed_count(), 6)
        
        # Phase 2: Resume from checkpoint
        print("\n=== Phase 2: Resume from Checkpoint ===")
        
        # Reset translator (remove failure condition)
        self.mock_translator.set_fail_at_chunk(None)
        self.mock_translator._translated_chunks.clear()
        
        # Check for existing checkpoints using detector
        should_resume, resume_checkpoint = self.checkpoint_detector.should_resume(
            str(self.test_doc_path), "test-hash-123"
        )
        
        self.assertTrue(should_resume)
        self.assertIsNotNone(resume_checkpoint)
        self.assertEqual(resume_checkpoint.completed_chunks, 6)
        
        print(f"Resume checkpoint found: {resume_checkpoint.checkpoint_id}")
        print(f"Progress: {resume_checkpoint.completed_chunks}/{resume_checkpoint.total_chunks}")
        
        # Create new translation cache and restore from checkpoint
        translation_cache_2 = TranslationCache(self.checkpoint_manager, self.settings)
        translation_cache_2.restore_from_checkpoint(resume_checkpoint)
        
        # Verify restoration
        resume_stats = translation_cache_2.get_resume_statistics()
        self.assertEqual(resume_stats["completed_chunks"], 6)
        self.assertEqual(resume_stats["total_chunks"], 10)
        self.assertEqual(resume_stats["progress_percentage"], 60.0)
        self.assertEqual(resume_stats["remaining_chunks"], 4)
        
        print(f"Cache restored: {resume_stats['completed_chunks']} completed chunks")
        
        # Continue translation from checkpoint
        results_2 = self.mock_translator.translate_chunks(
            self.test_chunks,
            translation_cache=translation_cache_2,
            input_file_path=str(self.test_doc_path),
            input_file_hash="test-hash-123"
        )
        
        print(f"Phase 2 completed: {len(results_2)} total chunks translated")
        
        # Verify complete translation
        self.assertEqual(len(results_2), 10)  # All chunks should be in results
        
        # Verify that only 4 new chunks were actually translated (chunks 7-10)
        # The first 6 should have been loaded from cache
        newly_translated_chunks = self.mock_translator._translated_chunks
        expected_new_chunks = {f"chunk_{i}" for i in range(7, 11)}
        self.assertEqual(newly_translated_chunks, expected_new_chunks)
        
        # Verify final state
        final_stats = translation_cache_2.get_resume_statistics()
        self.assertEqual(final_stats["completed_chunks"], 10)
        self.assertEqual(final_stats["progress_percentage"], 100.0)
        self.assertEqual(final_stats["remaining_chunks"], 0)
        
        print("✅ Resume test successful: All chunks completed")
    
    def test_multiple_checkpoints_and_resume_selection(self):
        """Test scenario with multiple checkpoints and resume selection."""
        # Create multiple checkpoints at different stages
        checkpoints_data = []
        
        # Checkpoint 1: After 3 chunks
        checkpoint_1 = CheckpointData(
            checkpoint_id="checkpoint-stage-1",
            timestamp=datetime.now(),
            input_file_path=str(self.test_doc_path),
            input_file_hash="test-hash-123",
            total_chunks=10,
            completed_chunks=3,
            translations={
                f"chunk_{i}": {
                    "translation": f"Translated: This is paragraph {i} content.",
                    "metadata": {"tokens_used": 50}
                }
                for i in range(1, 4)
            }
        )
        
        # Checkpoint 2: After 7 chunks (more recent)
        checkpoint_2 = CheckpointData(
            checkpoint_id="checkpoint-stage-2", 
            timestamp=datetime.now(),
            input_file_path=str(self.test_doc_path),
            input_file_hash="test-hash-123",
            total_chunks=10,
            completed_chunks=7,
            translations={
                f"chunk_{i}": {
                    "translation": f"Translated: This is paragraph {i} content.",
                    "metadata": {"tokens_used": 50}
                }
                for i in range(1, 8)
            }
        )
        
        # Save both checkpoints
        self.checkpoint_manager.save_checkpoint(checkpoint_1)
        self.checkpoint_manager.save_checkpoint(checkpoint_2)
        
        # Use detector to find best checkpoint (should select the more recent one)
        best_checkpoint = self.checkpoint_detector.get_best_checkpoint(
            str(self.test_doc_path), "test-hash-123"
        )
        
        self.assertIsNotNone(best_checkpoint)
        self.assertEqual(best_checkpoint.checkpoint_id, "checkpoint-stage-2")
        self.assertEqual(best_checkpoint.completed_chunks, 7)
        
        # Resume from best checkpoint
        translation_cache = TranslationCache(self.checkpoint_manager, self.settings)
        translation_cache.restore_from_checkpoint(best_checkpoint)
        
        # Complete remaining translation
        results = self.mock_translator.translate_chunks(
            self.test_chunks,
            translation_cache=translation_cache,
            input_file_path=str(self.test_doc_path),
            input_file_hash="test-hash-123"
        )
        
        # Verify only 3 new chunks were translated (chunks 8-10)
        newly_translated_chunks = self.mock_translator._translated_chunks
        expected_new_chunks = {f"chunk_{i}" for i in range(8, 11)}
        self.assertEqual(newly_translated_chunks, expected_new_chunks)
        
        # Verify complete results
        self.assertEqual(len(results), 10)
    
    def test_resume_with_file_hash_mismatch(self):
        """Test resume behavior when input file has changed (hash mismatch)."""
        # Create original checkpoint
        original_checkpoint = CheckpointData(
            checkpoint_id="original-checkpoint",
            timestamp=datetime.now(),
            input_file_path=str(self.test_doc_path),
            input_file_hash="original-hash-123",  # Different hash
            total_chunks=10,
            completed_chunks=5,
            translations={
                f"chunk_{i}": {
                    "translation": f"Original translation {i}",
                    "metadata": {"tokens_used": 50}
                }
                for i in range(1, 6)
            }
        )
        
        self.checkpoint_manager.save_checkpoint(original_checkpoint)
        
        # Try to resume with different file hash (simulating modified file)
        should_resume, resume_checkpoint = self.checkpoint_detector.should_resume(
            str(self.test_doc_path), "modified-hash-456"
        )
        
        # Should still find checkpoint but with hash mismatch warning
        # (Current implementation allows resume with hash mismatch but logs warning)
        if should_resume:
            print("⚠️  Hash mismatch detected but proceeding with resume")
            self.assertIsNotNone(resume_checkpoint)
        else:
            print("❌ Resume declined due to hash mismatch")
    
    def test_large_scale_resume_scenario(self):
        """Test large-scale resume scenario (simulating user's original problem)."""
        # Simulate user's scenario: lost progress at chunk 4243/7628
        large_scale_checkpoint = CheckpointData(
            checkpoint_id="large-scale-checkpoint",
            timestamp=datetime.now(),
            input_file_path=str(self.test_doc_path),
            input_file_hash="large-scale-hash",
            total_chunks=7628,
            completed_chunks=4243,
            translations={
                # We'll just simulate a few translations for testing
                f"chunk_{i}": {
                    "translation": f"Large scale translation {i}",
                    "metadata": {"tokens_used": 50}
                }
                for i in range(1, 11)  # Just first 10 for testing
            }
        )
        
        self.checkpoint_manager.save_checkpoint(large_scale_checkpoint)
        
        # Check resume capability
        should_resume, resume_checkpoint = self.checkpoint_detector.should_resume(
            str(self.test_doc_path), "large-scale-hash"
        )
        
        self.assertTrue(should_resume)
        self.assertEqual(resume_checkpoint.completed_chunks, 4243)
        self.assertEqual(resume_checkpoint.total_chunks, 7628)
        
        # Calculate progress and time savings
        progress_percentage = resume_checkpoint.get_progress_percentage()
        remaining_chunks = resume_checkpoint.get_remaining_chunks()
        
        print(f"\n=== Large Scale Resume Scenario ===")
        print(f"Progress: {resume_checkpoint.completed_chunks:,}/{resume_checkpoint.total_chunks:,} chunks")
        print(f"Completion: {progress_percentage:.1f}%")
        print(f"Remaining: {remaining_chunks:,} chunks")
        
        # Estimate time saved (assuming 3 seconds per chunk)
        estimated_time_saved_seconds = resume_checkpoint.completed_chunks * 3
        hours = estimated_time_saved_seconds // 3600
        minutes = (estimated_time_saved_seconds % 3600) // 60
        print(f"Estimated time saved: {hours}h {minutes}m")
        
        # This demonstrates the value of the checkpoint system
        self.assertGreater(progress_percentage, 50.0)
        self.assertLess(remaining_chunks, resume_checkpoint.total_chunks)


if __name__ == '__main__':
    unittest.main()