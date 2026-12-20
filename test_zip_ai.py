import io
import unittest

try:
    import pyzipper
except ImportError:
    pyzipper = None

import zip_ai


class ZipAITests(unittest.TestCase):
    def test_filename_is_safe_and_zip_extension_is_added(self):
        self.assertEqual(zip_ai.safe_filename(" Forest / Green: Pro "), "Forest Green Pro.zip")
        self.assertTrue(zip_ai.safe_filename(" ").endswith(".zip"))

    @unittest.skipIf(pyzipper is None, "pyzipper runtime dependency not installed in test container")
    def test_archive_context_reads_member_names_without_extracting(self):
        buf = io.BytesIO()
        with pyzipper.AESZipFile(buf, "w", compression=pyzipper.ZIP_DEFLATED,
                                 encryption=pyzipper.WZ_AES) as zf:
            zf.setpassword(b"secret")
            zf.writestr("presets/Forest Green.xmp", b"<xmp>preset</xmp>")
            zf.writestr("previews/forest.jpg", b"not-a-real-jpeg")
        names, images = zip_ai._archive_context(buf.getvalue(), "secret")
        self.assertIn("Forest Green.xmp", names)
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0][0], "image/jpeg")

    @unittest.skipIf(pyzipper is None, "pyzipper runtime dependency not installed in test container")
    def test_wrong_password_fails_closed(self):
        buf = io.BytesIO()
        with pyzipper.AESZipFile(buf, "w", encryption=pyzipper.WZ_AES) as zf:
            zf.setpassword(b"secret")
            zf.writestr("preset.xmp", b"preset")
        with self.assertRaises(Exception):
            zip_ai._archive_context(buf.getvalue(), "wrong")


if __name__ == "__main__":
    unittest.main()
