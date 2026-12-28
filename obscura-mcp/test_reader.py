import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("reader", Path(__file__).with_name("server.py"))
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


class Reader(unittest.TestCase):
    def test_private(self):
        for url in ("http://example.org", "file:///etc/passwd", "data:text/plain,hello",
                    "https://user@example.org", "https://localhost", "https://x.local",
                    "https://127.1", "https://[::1]", "https://example.org:8080",
                    "https://example.org\\@localhost/"):
            with self.assertRaises(ValueError, msg=url):
                r.target(url)

    def test_mixed_dns(self):
        for addr in ["127.0.0.1", "10.1.1.1", "169.254.169.254", "192.168.1.1", "224.0.0.1"]:
            with patch.object(r.socket, "getaddrinfo", return_value=[
                    (0, 0, 0, "", ("1.1.1.1", 443)), (0, 0, 0, "", (addr, 443))]):
                with self.assertRaises(ValueError):
                    r.target("https://example.org")

    def test_allowlist(self):
        self.assertEqual([t["name"] for t in r.dispatch({"method": "tools/list"})["tools"]], ["leer"])
        with patch.object(r, "fetch") as fetch:
            for name in ("browser_evaluate", "browser_navigate", "browser_click", "browser_fill", "leer"):
                result = r.dispatch({"method": "tools/call", "params": {
                    "name": name, "arguments": {"url": "https://example.org", "script": "x"}}})
                self.assertTrue(result["isError"])
            fetch.assert_not_called()

    def test_redirect(self):
        with patch.object(r.socket, "create_connection") as conn, patch.object(r.ssl.SSLContext, "wrap_socket"), \
                patch.object(r.http.client.HTTPSConnection, "getresponse") as response, \
                patch.object(r.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("1.1.1.1", 443))]):
            response.return_value.status = 302
            response.return_value.getheader.return_value = "https://127.0.0.1/"
            with self.assertRaises(ValueError):
                r.fetch("https://example.org")
            conn.assert_called_once()

    def test_offline(self):
        self.assertIn("SALIDA-17", r.markdown(b"<html><body><p>SALIDA-17</p></body></html>"))


if __name__ == "__main__":
    unittest.main()
