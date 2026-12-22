"""Unit tests for checkpoint settings integration."""

import pytest
from pathlib import Path
from unittest.mock import patch

from src.config.settings import TranslationSettings


class TestCheckpointSettings:
    """Test cases for checkpoint-related settings."""
    
    def test_default_checkpoint_settings(self):
        """Test default values for checkpoint settings."""
        settings = TranslationSettings()
        
        assert settings.enable_checkpoints is True
        assert settings.checkpoint_interval == 25
        assert settings.checkpoint_max_files == 10
        assert settings.checkpoint_directory == ".checkpoints"
    
    def test_custom_checkpoint_settings(self):
        """Test custom values for checkpoint settings."""
        settings = TranslationSettings(
            enable_checkpoints=False,
            checkpoint_interval=50,
            checkpoint_max_files=5,
            checkpoint_directory="custom_checkpoints"
        )
        
        assert settings.enable_checkpoints is False
        assert settings.checkpoint_interval == 50
        assert settings.checkpoint_max_files == 5
        assert settings.checkpoint_directory == "custom_checkpoints"
    
    def test_settings_with_environment_variables(self):
        """Test checkpoint settings from environment variables."""
        env_vars = {
            "ENABLE_CHECKPOINTS": "false",
            "CHECKPOINT_INTERVAL": "100",
            "CHECKPOINT_MAX_FILES": "20",
            "CHECKPOINT_DIRECTORY": "env_checkpoints"
        }
        
        with patch.dict('os.environ', env_vars):
            settings = TranslationSettings()
            
            # Now that env parameters are added, these should read from environment
            assert settings.enable_checkpoints is False  # From env
            assert settings.checkpoint_interval == 100   # From env
            assert settings.checkpoint_max_files == 20   # From env
            assert settings.checkpoint_directory == "env_checkpoints"  # From env
    
    def test_checkpoint_settings_validation(self):
        """Test validation of checkpoint settings."""
        # Test valid values
        settings = TranslationSettings(
            checkpoint_interval=1,
            checkpoint_max_files=1
        )
        assert settings.checkpoint_interval == 1
        assert settings.checkpoint_max_files == 1
        
        # Test that negative values can be set (validation would be in manager)
        settings = TranslationSettings(
            checkpoint_interval=-1,
            checkpoint_max_files=-1
        )
        assert settings.checkpoint_interval == -1
        assert settings.checkpoint_max_files == -1
    
    def test_checkpoint_settings_types(self):
        """Test that checkpoint settings have correct types."""
        settings = TranslationSettings()
        
        assert isinstance(settings.enable_checkpoints, bool)
        assert isinstance(settings.checkpoint_interval, int)
        assert isinstance(settings.checkpoint_max_files, int)
        assert isinstance(settings.checkpoint_directory, str)
    
    def test_checkpoint_settings_immutable_after_creation(self):
        """Test that settings can be modified after creation."""
        settings = TranslationSettings()
        
        # Settings should be mutable (this is standard Pydantic behavior)
        original_interval = settings.checkpoint_interval
        settings.checkpoint_interval = 99
        assert settings.checkpoint_interval == 99
        assert settings.checkpoint_interval != original_interval
    
    def test_settings_serialization_includes_checkpoint_fields(self):
        """Test that checkpoint settings are included in serialization."""
        settings = TranslationSettings(
            enable_checkpoints=False,
            checkpoint_interval=77,
            checkpoint_max_files=3,
            checkpoint_directory="test_dir"
        )
        
        # Convert to dict
        settings_dict = settings.model_dump()
        
        assert "enable_checkpoints" in settings_dict
        assert "checkpoint_interval" in settings_dict
        assert "checkpoint_max_files" in settings_dict
        assert "checkpoint_directory" in settings_dict
        
        assert settings_dict["enable_checkpoints"] is False
        assert settings_dict["checkpoint_interval"] == 77
        assert settings_dict["checkpoint_max_files"] == 3
        assert settings_dict["checkpoint_directory"] == "test_dir"
    
    def test_settings_fields_have_descriptions(self):
        """Test that checkpoint fields have proper descriptions."""
        settings = TranslationSettings()
        
        # Get field info
        fields = settings.model_fields
        
        assert "enable_checkpoints" in fields
        assert "checkpoint_interval" in fields
        assert "checkpoint_max_files" in fields
        assert "checkpoint_directory" in fields
        
        # Check that descriptions exist
        enable_field = fields["enable_checkpoints"]
        assert enable_field.description is not None
        assert "checkpoint" in enable_field.description.lower()
        
        interval_field = fields["checkpoint_interval"]
        assert interval_field.description is not None
        assert "chunks" in interval_field.description.lower()
        
        max_files_field = fields["checkpoint_max_files"]
        assert max_files_field.description is not None
        assert "maximum" in max_files_field.description.lower()
        
        directory_field = fields["checkpoint_directory"]
        assert directory_field.description is not None
        assert "directory" in directory_field.description.lower()
    
    def test_backward_compatibility(self):
        """Test that existing settings still work with new checkpoint fields."""
        # Create settings without specifying checkpoint fields
        settings = TranslationSettings(
            openai_api_key="test-key",
            gpt5_model="gpt-4.1",
            translation_temperature=0.5
        )
        
        # Existing fields should work
        assert settings.openai_api_key == "test-key"
        assert settings.gpt5_model == "gpt-4.1"
        assert settings.translation_temperature == 0.5
        
        # New checkpoint fields should have defaults
        assert settings.enable_checkpoints is True
        assert settings.checkpoint_interval == 25
        assert settings.checkpoint_max_files == 10
        assert settings.checkpoint_directory == ".checkpoints"