import unittest
from unittest.mock import Mock

from jupyter_deploy.api.aws.s3files.s3files_file_system import describe_file_systems


class TestDescribeFileSystems(unittest.TestCase):
    def test_skips_a_file_system_that_no_longer_exists(self) -> None:
        client = Mock()
        not_found = type("ResourceNotFoundException", (Exception,), {})
        client.exceptions.ResourceNotFoundException = not_found
        client.get_file_system.side_effect = [not_found(), {"fileSystemId": "fs-2", "status": "available"}]

        result = describe_file_systems(client, file_system_ids=["fs-gone", "fs-2", ""])

        self.assertEqual([fs["fileSystemId"] for fs in result], ["fs-2"])
        self.assertEqual(
            [c.kwargs["fileSystemId"] for c in client.get_file_system.call_args_list],
            ["fs-gone", "fs-2"],
        )
