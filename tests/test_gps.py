"""USB discovery and NMEA handling without opening a real serial port."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from flightscope.sources import gps


class TestGps(unittest.TestCase):
    def test_find_usb_by_identity_and_ignore_unrelated_adapter(self):
        ports = [
            SimpleNamespace(device="/dev/ttyUSB0", vid=0x1a86, description="USB Serial"),
            SimpleNamespace(device="/dev/ttyACM2", vid=0x1546, description=None),
        ]
        with patch.object(gps, "comports", return_value=ports), patch.object(gps, "Path") as path:
            self.assertEqual(gps._detect_port(), "/dev/ttyACM2")
            path.assert_not_called()
            ports[1].vid = 0x1234
            ports[1].description = "GT-U7 GPS"
            self.assertEqual(gps._detect_port(), "/dev/ttyACM2")
            ports.pop()
            path.return_value.exists.return_value = False
            self.assertIsNone(gps._detect_port())

    def test_uart_only_when_free(self):
        with patch.object(gps, "comports", return_value=[]), patch.object(gps, "Path") as path:
            uart = path.return_value
            uart.__str__.return_value = "/dev/serial0"
            uart.resolve.return_value.name = "ttyS0"
            uart.read_text.return_value = "ttyS0 tty1"
            self.assertIsNone(gps._detect_port())
            uart.read_text.return_value = "tty1"
            self.assertEqual(gps._detect_port(), "/dev/serial0")

    def test_connect_fix_disconnect(self):
        with patch.object(gps.threading, "Thread"), patch.object(gps, "serial") as serial:
            receiver = gps.GpsSource(None)
            stream = serial.Serial.return_value.__enter__.return_value
            good = b"$GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6A\r\n"

            observations = []
            def read():
                yield good.replace(b"*6A", b"*FF")
                observations.append(receiver.talking)
                yield good
                observations.append(receiver.here())
                receiver.stop()
                raise OSError("USB unplugged")

            stream.readline.side_effect = read()
            receiver._set_clock = Mock()
            with patch.object(gps, "_detect_port", side_effect=[None, "/dev/ttyACM1"]), \
                 patch.object(receiver._stop, "wait", side_effect=[None, None]):
                receiver._run()
            self.assertFalse(observations[0])
            self.assertAlmostEqual(observations[1][0], 48.1173)
            serial.Serial.assert_called_once_with("/dev/ttyACM1", 9600, timeout=2)
            self.assertFalse(receiver.present)
            self.assertIsNone(receiver.here())
            self.assertEqual((receiver.sentences, receiver.bad), (1, 1))
