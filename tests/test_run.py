import socket
import unittest

from run import find_available_port


class RunTests(unittest.TestCase):
    def test_uses_another_port_when_preferred_port_is_in_use(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
            blocker.bind(("127.0.0.1", 0))
            host, preferred_port = blocker.getsockname()
            if preferred_port > 65515:
                self.skipTest("No room to test consecutive ports")

            port = find_available_port(host, preferred_port)
            self.assertNotEqual(port, preferred_port)

            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as available:
                available.bind((host, port))
