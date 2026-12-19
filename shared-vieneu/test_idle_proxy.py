import unittest
from unittest.mock import Mock, patch

from idle_proxy import Model


class LeaseTests(unittest.TestCase):
    def test_lease_holds_worker_until_release(self):
        model = Model("WhisperX", 28767, {}, idle=300)
        child = Mock()
        child.poll.return_value = None
        with patch("idle_proxy.time.monotonic", return_value=1000) as clock, patch.object(model, "start"):
            model.process = child
            model.lease("one")
            clock.return_value = 1040
            model.lease("one")
            clock.return_value = 1080
            model.reap()
            child.terminate.assert_not_called()
            model.lease("one", release=True)
            model.reap()
            child.terminate.assert_called_once()

    def test_abandoned_lease_expires(self):
        model = Model("WhisperX", 28767, {}, idle=300)
        child = Mock()
        child.poll.return_value = None
        with patch("idle_proxy.time.monotonic", return_value=1000) as clock, patch.object(model, "start"):
            model.process = child
            model.lease("one")
            clock.return_value = 1400
            model.reap()
            child.terminate.assert_called_once()


if __name__ == "__main__":
    unittest.main()
