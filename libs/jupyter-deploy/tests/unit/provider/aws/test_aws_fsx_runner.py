import json
import unittest
from datetime import UTC, datetime
from unittest.mock import Mock, patch

from jupyter_deploy.engine.supervised_execution import NullDisplay
from jupyter_deploy.exceptions import InstructionNotFoundError
from jupyter_deploy.provider.aws.aws_fsx_runner import AwsFsxInstruction, AwsFsxRunner
from jupyter_deploy.provider.resolved_argdefs import ResolvedInstructionArgument, StrResolvedInstructionArgument

_API = "jupyter_deploy.api.aws.fsx.fsx_file_system"


def _args(**values: str) -> dict[str, ResolvedInstructionArgument]:
    return {k: StrResolvedInstructionArgument(argument_name=k, value=v) for k, v in values.items()}


class TestDescribeFileSystems(unittest.TestCase):
    @patch("boto3.client")
    def test_emits_provider_neutral_fields_with_the_subnet_zone(self, mock_boto: Mock) -> None:
        mock_boto.return_value.describe_subnets.return_value = {
            "Subnets": [{"SubnetId": "subnet-1", "AvailabilityZone": "us-west-2a"}]
        }
        runner = AwsFsxRunner(NullDisplay(), region_name="us-west-2")
        fs = {
            "FileSystemId": "fs-1",
            "Lifecycle": "AVAILABLE",
            "StorageCapacity": 1200,
            "SubnetIds": ["subnet-1"],
            "KmsKeyId": "arn:aws:kms:key",
            "LustreConfiguration": {"DeploymentType": "PERSISTENT_2"},
        }
        with patch(f"{_API}.describe_file_systems", Mock(return_value=[fs])):
            results = runner.execute_instruction(AwsFsxInstruction.DESCRIBE_FILE_SYSTEMS, _args(file_system_ids="fs-1"))

        payload = json.loads(results["FileSystems"].value)
        self.assertEqual(
            payload,
            [
                {
                    "volume_id": "fs-1",
                    "zone": "us-west-2a",
                    "volume_type": "PERSISTENT_2",
                    "state": "available",
                    "encrypted": True,
                    "capacity": "1200Gi",
                }
            ],
        )

    @patch("boto3.client")
    def test_no_file_system_makes_no_subnet_call(self, mock_boto: Mock) -> None:
        runner = AwsFsxRunner(NullDisplay(), region_name="us-west-2")
        with patch(f"{_API}.describe_file_systems", Mock(return_value=[])):
            results = runner.execute_instruction(AwsFsxInstruction.DESCRIBE_FILE_SYSTEMS, _args(file_system_ids=""))

        self.assertEqual(json.loads(results["FileSystems"].value), [])
        mock_boto.return_value.describe_subnets.assert_not_called()


class TestBackups(unittest.TestCase):
    @patch("boto3.client")
    def test_create_backup_tags_it_with_the_template_tags_and_its_identity(self, mock_boto: Mock) -> None:
        runner = AwsFsxRunner(NullDisplay(), region_name="us-west-2")
        create: Mock = Mock(return_value={"BackupId": "backup-1", "Lifecycle": "CREATING"})
        with patch(f"{_API}.create_backup", create):
            results = runner.execute_instruction(
                AwsFsxInstruction.CREATE_BACKUP,
                _args(file_system_id="fs-1", volume_name="fsx", tag_DeploymentId="abc", tag_Empty=""),
            )

        create.assert_called_once_with(
            runner.client, file_system_id="fs-1", tags={"DeploymentId": "abc", "VolumeName": "fsx"}
        )
        self.assertEqual(results["BackupId"].value, "backup-1")
        self.assertEqual(results["State"].value, "pending")

    @patch("boto3.client")
    def test_wait_reports_an_available_backup_as_completed(self, mock_boto: Mock) -> None:
        runner = AwsFsxRunner(NullDisplay(), region_name="us-west-2")
        with patch(
            f"{_API}.wait_backup_available", Mock(return_value={"BackupId": "backup-1", "Lifecycle": "AVAILABLE"})
        ):
            results = runner.execute_instruction(AwsFsxInstruction.WAIT_BACKUP_AVAILABLE, _args(backup_id="backup-1"))

        self.assertEqual(results["State"].value, "completed")

    @patch("boto3.client")
    def test_describe_backups_translates_to_core_names(self, mock_boto: Mock) -> None:
        runner = AwsFsxRunner(NullDisplay(), region_name="us-west-2")
        backup = {
            "BackupId": "backup-1",
            "Lifecycle": "FAILED",
            "CreationTime": datetime(2026, 12, 18, 10, tzinfo=UTC),
            "FileSystem": {"FileSystemId": "fs-1"},
            "Tags": [{"Key": "VolumeName", "Value": "fsx"}],
        }
        describe: Mock = Mock(return_value=[backup])
        with patch(f"{_API}.describe_backups_by_tags", describe):
            results = runner.execute_instruction(AwsFsxInstruction.DESCRIBE_BACKUPS, _args(filter_DeploymentId="abc"))

        describe.assert_called_once_with(runner.client, tag_filters={"DeploymentId": "abc"})
        self.assertEqual(
            json.loads(results["Backups"].value),
            [
                {
                    "backup_id": "backup-1",
                    "volume_id": "fs-1",
                    "state": "error",
                    "created_at": "2026-12-18T10:00:00+00:00",
                    "volume_name": "fsx",
                }
            ],
        )

    @patch("boto3.client")
    def test_delete_backup(self, mock_boto: Mock) -> None:
        runner = AwsFsxRunner(NullDisplay(), region_name="us-west-2")
        delete: Mock = Mock()
        with patch(f"{_API}.delete_backup", delete):
            results = runner.execute_instruction(AwsFsxInstruction.DELETE_BACKUP, _args(backup_id="backup-1"))

        delete.assert_called_once_with(runner.client, backup_id="backup-1")
        self.assertEqual(results["BackupId"].value, "backup-1")

    @patch("boto3.client")
    def test_unknown_instruction_raises(self, mock_boto: Mock) -> None:
        runner = AwsFsxRunner(NullDisplay(), region_name="us-west-2")
        with self.assertRaises(InstructionNotFoundError):
            runner.execute_instruction("nope", {})
